"""Project board. A card owns a conversation, not an individual model step."""
import asyncio
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from agent_cook.local_files import LocalTree
from agent_cook.sandbox.limits import MAX_FILE_BYTES, MAX_TRANSFER_BYTES
from agent_cook.server.store import Job, _json, _now, ConflictingRun


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    directory: str = Field("", max_length=4096)
    paths: list[str] = Field(default_factory=list, max_length=256)
    file_ids: list[str] = Field(default_factory=list, max_length=256)
    model: str = ""


class Card(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=160)
    details: str = Field("", max_length=16000)
    goal_id: str | None = None
    status: Literal["backlog", "todo", "review", "done", "blocked", "cancelled"] = "todo"


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS project_config(project_id TEXT PRIMARY KEY, settings TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cards(
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, title TEXT, details TEXT, status TEXT,
            goal_id TEXT, session_id TEXT UNIQUE, run_id TEXT UNIQUE, updated TEXT);
        CREATE INDEX IF NOT EXISTS cards_project ON cards(project_id,updated);
    """)


def config(db, key):
    row = db.execute("SELECT settings FROM project_config WHERE project_id=?", (key,)).fetchone()
    return Settings.model_validate_json(row[0]) if row else Settings()


def directory(path):
    root = Path(path).expanduser()
    if not root.is_absolute() or root.resolve() in (Path.home(), Path(root.anchor)):
        raise ValueError
    return LocalTree(root)


def discover(path):
    tree = directory(path)
    files, pending = [], ["."]
    count = 0
    while pending:
        entries, truncated = tree.entries(pending.pop(), recursive=False)
        count += len(entries)
        if truncated or count > 20000:
            raise ValueError
        for name, kind in entries:
            leaf = name.split("/")[-1].lower()
            if leaf.startswith(".") or leaf in {"node_modules", "__pycache__", "venv", "dist", "build",
                    "credentials.json", "agent-cook.json", "id_rsa", "id_ed25519"}:
                continue
            if kind == "directory":
                pending.append(name)
            elif not leaf.endswith((".pem", ".key", ".p12", ".sqlite3", ".env")):
                files.append(name)
    return sorted(files)


def project_files(store, cfg):
    from agent_cook.server.local import checked
    files = store.input_files(tuple(cfg.file_ids))
    if cfg.paths or cfg.directory:
        if not store.local:
            raise ValueError
        tree = directory(cfg.directory)
        remaining = MAX_TRANSFER_BYTES - sum(map(len, files.values()))
        for path in cfg.paths:
            name = "project/" + path
            if name in files:
                raise ValueError
            files[name] = tree.read_bytes(path, min(remaining, MAX_FILE_BYTES))
            remaining -= len(files[name])
    return checked(files)


def defaults(store, project):
    manager = store.extension_manager
    if manager:
        values, _ = manager.defaults(project)
        if manager.local or "versions" in values:
            return values
    return None


def check(db, key, writable=True):
    row = db.execute("SELECT archived FROM projects WHERE id=?", (key,)).fetchone()
    if not row or writable and row[0]:
        raise HTTPException(404, "项目不存在或已归档。")


def mount(app, store, queue, models, image, workspace):
    @app.get("/v1/projects/{key}/home")
    async def home(key: str):
        with store.connection() as db:
            check(db, key, False)
            cfg = config(db, key)
            def rows(query):
                return [dict(r) for r in db.execute(query, (key,))]
            return {
                "config": cfg, "local": bool(store.local),
                "inputs": [dict(db.execute("SELECT id,name FROM files WHERE id=?", (i,)).fetchone())
                           for i in cfg.file_ids],
                "goals": rows("SELECT * FROM goals WHERE project_id=? ORDER BY rowid DESC"),
                "tasks": rows("SELECT * FROM cards WHERE project_id=? ORDER BY updated DESC"),
                "deliveries": rows("""
                    SELECT r.id run_id,s.id session_id,s.name,json_extract(a.value,'$.path') path
                    FROM sessions s JOIN runs r ON json_extract(r.request,'$.session_id')=s.id
                    JOIN json_each(r.artifacts) a WHERE s.project_id=? ORDER BY r.position DESC LIMIT 200
                """),
                "schedules": rows("SELECT id,json_extract(config,'$.name') name,due FROM schedules "
                                  "WHERE json_extract(config,'$.project_id')=?"),
            }

    @app.post("/v1/projects/{key}/browse")
    async def browse(key: str, body: Settings):
        if not store.local:
            raise HTTPException(403)
        with store.connection() as db:
            check(db, key)
        try:
            return await asyncio.to_thread(discover, body.directory)
        except (ValueError, OSError, RuntimeError):
            raise HTTPException(422, "请选用可读、较小的项目子目录。") from None

    @app.put("/v1/projects/{key}/config")
    async def save(key: str, body: Settings):
        if body.model and body.model not in models:
            raise HTTPException(422, "请重新选择模型。")
        if (body.paths or body.directory) and not store.local or body.file_ids and not workspace:
            raise HTTPException(403)
        try:
            if body.directory:
                if set(body.paths) - set(await asyncio.to_thread(discover, body.directory)):
                    raise ValueError
                body.directory = str(directory(body.directory).root)
            await asyncio.to_thread(project_files, store, body)
        except (ValueError, OSError, RuntimeError):
            raise HTTPException(422, "请检查目录、同名文件及工作区大小限制。") from None
        with store.connection(write=True) as db:
            check(db, key)
            db.execute("INSERT OR REPLACE INTO project_config VALUES (?,?)", (key, body.model_dump_json()))
        return body

    @app.post("/v1/projects/{key}/tasks", status_code=201)
    @app.put("/v1/projects/{key}/tasks/{item}")
    async def upsert(key: str, body: Card, item: str = ""):
        with store.connection(write=True) as db:
            check(db, key)
            if body.goal_id and not db.execute("SELECT 1 FROM goals WHERE id=? AND project_id=?",
                                              (body.goal_id,key)).fetchone():
                raise HTTPException(422, "目标不属于当前项目。")
            values = (body.title, body.details, body.status, body.goal_id, _now())
            if not item:
                item = uuid4().hex
                db.execute("INSERT INTO cards(title,details,status,goal_id,updated,id,project_id) VALUES(?,?,?,?,?,?,?)",
                           (*values, item, key))
            elif not db.execute("UPDATE cards SET title=?,details=?,status=?,goal_id=?,updated=? "
                                "WHERE id=? AND project_id=? AND status!='running'", (*values, item, key)).rowcount:
                raise HTTPException(409, "任务不存在或正在执行。")
        return {"id": item}

    @app.post("/v1/projects/{key}/tasks/{item}/start", status_code=202)
    async def start(key: str, item: str):
        with store.connection(write=True) as db:
            check(db, key)
            card = db.execute("SELECT * FROM cards WHERE id=? AND project_id=?", (item, key)).fetchone()
            if not card or card["status"] == "running":
                raise HTTPException(409, "任务不存在或正在执行。")
            model = config(db, key).model or models[0]
            if model not in models:
                raise HTTPException(409, "请更新项目模型。")
            sid = card["session_id"] or uuid4().hex
            if not card["session_id"]:
                db.execute("INSERT INTO sessions(id,project_id,name,updated_at) VALUES(?,?,?,?)",
                           (sid,key,card["title"],_now()))
            task = (card["title"] + "\n" + card["details"]).strip()
            goal = db.execute("SELECT text FROM goals WHERE id=? AND project_id=?", (card["goal_id"],key)).fetchone()
            if goal:
                task += "\n关联目标：" + goal[0]
            run = uuid4().hex
            try:
                store.enqueue_in(db, Job(run,task,(),model,image,sid,defaults(store,key)), None)
            except (ConflictingRun, ValueError):
                raise HTTPException(409, "请恢复会话或等待正在执行的任务。") from None
            db.execute("UPDATE cards SET session_id=?,run_id=?,status='running',updated=? WHERE id=?",
                       (sid,run,_now(),item))
        queue.ready.set()
        return {"session_id":sid, "run_id":run}
