"""Single-process scheduler. The server lease and SQLite transaction own each firing."""
import asyncio
import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from agent_cook.server import workflows
from agent_cook.server.sessions import Name
from agent_cook.server.extensions import Choice, snapshot
from agent_cook.server.store import Job, _now

log = logging.getLogger(__name__)


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Name
    task: str = Field(min_length=1, max_length=30000)
    project_id: str | None = None
    frequency: Literal["once", "daily", "weekdays", "weekly"]
    timezone: str = Field(min_length=1, max_length=128)
    clock: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    day: date | None = None
    weekday: int = Field(default=0, ge=0, le=6)
    enabled: bool = True
    budget: int = Field(default=40, ge=1, le=300)
    extensions: Choice | None = None
    workflow: workflows.Binding | None = None


def next_time(rule: Schedule, after: datetime):
    tz = ZoneInfo(rule.timezone)
    start = after.astimezone(tz).date()
    at = time.fromisoformat(rule.clock)
    if rule.frequency == "once" and not rule.day:
        raise ValueError("Select a date.")
    for i in range(9):
        d = start + timedelta(days=i)
        if rule.frequency == "once":
            d = rule.day
        if rule.frequency == "weekdays" and d.weekday() >= 5:
            continue
        if rule.frequency == "weekly" and d.weekday() != rule.weekday:
            continue
        # Pick the first occurrence on fall-back. Skip missing local times on spring-forward.
        local = datetime.combine(d, at, tzinfo=tz)
        candidate = local.astimezone(UTC)
        if candidate > after and candidate.astimezone(tz).time() == at:
            return candidate.isoformat()
        if rule.frequency == "once":
            return None
    raise ValueError("No valid time for schedule.")


def notify(db, key, title, message, *, session_id=None, kind="task"):
    db.execute(
        "INSERT OR IGNORE INTO inbox(id,title,message,session_id,kind,created_at) VALUES (?,?,?,?,?,?)",
        (key, title, message[:1200], session_id, kind, _now()),
    )


class Scheduler:
    def __init__(self, store, queue, model, image):
        self.store, self.queue, self.model, self.image = store, queue, model, image
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY, config TEXT NOT NULL, due TEXT
                );
                CREATE TABLE IF NOT EXISTS firings (
                    rule_id TEXT, slot TEXT, run_id TEXT UNIQUE, name TEXT, budget INTEGER,
                    notified INTEGER DEFAULT 0, PRIMARY KEY(rule_id,slot)
                );
                CREATE TABLE IF NOT EXISTS inbox (
                    id TEXT PRIMARY KEY, title TEXT, message TEXT, session_id TEXT, kind TEXT,
                    created_at TEXT, seen INTEGER DEFAULT 0
                );
            """)

    def save(self, rule, key=None):
        if rule.workflow and rule.extensions is not None:
            raise HTTPException(422, "工作流仅使用已保存版本的扩展授权。")
        if rule.extensions is not None:
            values = snapshot(getattr(self.store, "extension_manager", None), rule.extensions)
            rule = rule.model_copy(update={"extensions": Choice(**values)})
        try:
            due = next_time(rule, datetime.now(UTC)) if rule.enabled else None
        except (ValueError, ZoneInfoNotFoundError, OverflowError):
            raise HTTPException(422, "检查时区、日期和时间设置。") from None
        if rule.enabled and not due:
            raise HTTPException(422, "请设置将来的有效时间。")
        with self.store.connection(write=True) as db:
            if rule.workflow:
                try:
                    template, steps = workflows.resolve(db, rule.workflow, rule.timezone, preview=True)
                except ValueError as error:
                    raise HTTPException(409, str(error)) from None
                rule = rule.model_copy(update={"project_id": template.project_id,
                                               "task": "\n\n".join(s["task"] for s in steps)})
            if rule.project_id is not None and not db.execute(
                "SELECT 1 FROM projects WHERE id=? AND archived=0", (rule.project_id,),
            ).fetchone():
                raise HTTPException(404, "项目不存在或已归档。")
            if key:
                if not db.execute("UPDATE schedules SET config=?,due=? WHERE id=?",
                                  (rule.model_dump_json(), due, key)).rowcount:
                    raise HTTPException(404)
            else:
                key = uuid4().hex
                db.execute("INSERT INTO schedules VALUES (?,?,?)", (key, rule.model_dump_json(), due))
        return {"id": key, "due": due}

    def fire(self, db, key, rule, slot):
        if db.execute(
            "SELECT 1 FROM firings f JOIN runs r ON f.run_id=r.id WHERE rule_id=? AND status IN ('queued','running')",
            (key,),
        ).fetchone():
            return None
        if rule.workflow:
            _, run_id = workflows.start(db, self.store, rule.workflow, rule.timezone, rule.budget,
                                        self.image, scheduled=True)
            db.execute("INSERT INTO firings(rule_id,slot,run_id,name,budget) VALUES (?,?,?,?,?)",
                       (key, slot, run_id, rule.name, rule.budget))
            return run_id
        session_id, run_id = uuid4().hex, uuid4().hex
        if rule.project_id and not db.execute(
            "SELECT 1 FROM projects WHERE id=? AND archived=0", (rule.project_id,),
        ).fetchone():
            raise ValueError("Project unavailable")
        db.execute("INSERT INTO sessions(id,project_id,name,updated_at) VALUES (?,?,?,?)",
                   (session_id, rule.project_id, rule.name, _now()))
        chosen = rule.extensions.model_dump(exclude_none=True) if rule.extensions else None
        self.store.enqueue_in(db, Job(run_id, rule.task, (), self.model, self.image, session_id, chosen), None)
        db.execute("INSERT INTO firings(rule_id,slot,run_id,name,budget) VALUES (?,?,?,?,?)",
                   (key, slot, run_id, rule.name, rule.budget))
        return run_id

    def tick(self, now):
        with self.store.connection(write=True) as db:
            for row in db.execute(
                "SELECT f.name,r.id,r.status,r.text,r.error,json_extract(r.request,'$.session_id') AS session_id "
                "FROM firings f JOIN runs r ON r.id=f.run_id WHERE notified=0 AND status NOT IN ('running','queued')"
            ).fetchall():
                ok = row["status"] == "succeeded"
                notify(db, row["id"], row["name"] + (" · 已完成" if ok else " · 需要关注"),
                       row["text"] or row["error"] or row["status"], session_id=row["session_id"])
                db.execute("UPDATE firings SET notified=1 WHERE run_id=?", (row["id"],))
            for key, cfg, slot in db.execute("SELECT * FROM schedules WHERE due<=?", (now.isoformat(),)).fetchall():
                rule = Schedule.model_validate_json(cfg)
                try:
                    if not self.fire(db, key, rule, slot):
                        continue
                    due = None if rule.frequency == "once" else next_time(rule, now)
                except (ValueError, ZoneInfoNotFoundError):
                    notify(db, key + slot, rule.name, "计划已暂停，请检查项目、工作流版本和时区。")
                    due = None
                rule.enabled = due is not None
                db.execute("UPDATE schedules SET due=?,config=? WHERE id=?", (due, rule.model_dump_json(), key))
                self.queue.ready.set()

    async def serve(self, on_tick):
        while True:
            try:
                now = datetime.now(UTC)
                self.tick(now)
                on_tick(now)
            except Exception:
                log.exception("Could not process scheduled jobs")
            await asyncio.sleep(5)

    def mount(self, app):
        @app.get("/v1/schedules")
        async def schedules():
            with self.store.connection() as db:
                return [{"id": key, **Schedule.model_validate_json(cfg).model_dump(), "due": due,
                         "history": [dict(r) for r in db.execute(
                             "SELECT r.id,status,created_at,json_extract(request,'$.session_id') AS session_id "
                             "FROM runs r JOIN firings f ON r.id=f.run_id WHERE rule_id=? ORDER BY position DESC LIMIT 10",
                             (key,))]} for key, cfg, due in db.execute("SELECT * FROM schedules ORDER BY rowid DESC")]

        @app.post("/v1/schedules", status_code=201)
        async def create(body: Schedule):
            return self.save(body)

        @app.put("/v1/schedules/{key}")
        async def update(key: str, body: Schedule):
            return self.save(body, key)

        @app.delete("/v1/schedules/{key}")
        async def delete(key: str):
            with self.store.connection() as db:
                db.execute("DELETE FROM schedules WHERE id=?", (key,))
            return {"id": key}

        @app.post("/v1/schedules/{key}/run", status_code=202)
        async def run(key: str):
            with self.store.connection(write=True) as db:
                row = db.execute("SELECT config FROM schedules WHERE id=?", (key,)).fetchone()
                if not row:
                    raise HTTPException(404)
                try:
                    run_id = self.fire(db, key, Schedule.model_validate_json(row[0]), uuid4().hex)
                except ValueError:
                    raise HTTPException(409, "请检查项目及工作流授权。") from None
                if not run_id:
                    raise HTTPException(409, "该任务正在执行中。")
            self.queue.ready.set()
            return {"run_id": run_id}

        @app.get("/v1/inbox")
        async def inbox():
            with self.store.connection() as db:
                return [dict(row) for row in db.execute(
                    "SELECT * FROM inbox ORDER BY seen,created_at DESC LIMIT 200"
                )]

        @app.post("/v1/inbox/{key}/read")
        async def mark(key: str):
            with self.store.connection() as db:
                db.execute("UPDATE inbox SET seen=1 WHERE id=?", (key,))
            return {"id": key}
