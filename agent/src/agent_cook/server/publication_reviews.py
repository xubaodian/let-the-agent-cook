"""Conversation-scoped publication requests. Tools cannot issue approval tickets."""
import asyncio
import json
import logging
import time

from fastapi import HTTPException

from agent_cook.publishing import merges
from agent_cook.tools.spec import ToolError


class ChatRequest:
    def __init__(self, reviews, job):
        self.reviews = reviews
        self.job = job
        self.selection = None

    def recent(self):
        # Limit the model to previously confirmed, current versions in this conversation.
        account = self.reviews.connections.target().account
        with self.reviews.publisher.db() as db:
            rows = db.execute("""SELECT s.slug,r.title,s.url,s.current AS revision
                FROM sites s JOIN releases r ON (r.account,r.slug,r.revision)=(s.account,s.slug,s.current)
                JOIN published_turns t ON (t.account,t.slug,t.revision)=(s.account,s.slug,s.current)
                WHERE t.session=? AND s.account=? AND s.verified=1
                GROUP BY s.slug ORDER BY MAX(t.rowid) DESC LIMIT 30""", (self.job.session_id, account))
            return [dict(r) for r in rows]

    def existing(self, slug):
        item = next((r for r in self.recent() if r["slug"] == slug), None)
        if not item:
            raise ToolError("No matching verified release in this conversation. Ask the user which work to use.")
        self.selection = {**item, "action": "gallery", "existing": True,
                          "account": self.reviews.connections.target().account}

    def bundle(self, action, path, work, digest):
        self.selection = {"action": action, "path": path, "digest": digest, "title": work.title, "slug": work.slug}

    def feedback(self, submitted):
        if self.selection and "path" in self.selection:
            path = self.selection["path"]
            if path not in submitted:
                return f"Call submit_results with the requested publication bundle {path}."
            if submitted[path].sha256 != self.selection["digest"]:
                return "Bundle changed. Repeat request_publication on the final bundle and submit_results."

    def finish(self, result):
        if not self.selection:
            return
        data = self.selection.copy()
        if "path" in data:
            suffix = data.pop("path")
            file = next((item for item in result.artifacts if item.path.split("/", 2)[-1] == suffix), None)
            if not file:
                raise ValueError("Missing publication delivery")
            data["artifact"] = file.id
        with self.reviews.publisher.db() as db:
            db.execute("INSERT INTO publication_requests VALUES(?,?,?)",
                       (self.job.id, self.job.session_id, json.dumps(data)))


class Reviews:
    def __init__(self, publisher, connections, store):
        self.publisher, self.connections, self.store = publisher, connections, store
        with publisher.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS publication_requests(run TEXT PRIMARY KEY,session TEXT,data TEXT);
                CREATE INDEX IF NOT EXISTS reviews_session ON publication_requests(session);
                CREATE TABLE IF NOT EXISTS published_turns(
                    run TEXT PRIMARY KEY,session TEXT,account TEXT,slug TEXT,revision TEXT,receipt TEXT);
                CREATE INDEX IF NOT EXISTS published_session ON published_turns(session);
            """)

    def attach(self, job, control):
        if job.session_id and not control.restricted and control.workflow_file is None and control.budget is None:
            control.publication = ChatRequest(self, job)

    def load(self, run):
        with self.publisher.db() as db:
            row = db.execute("SELECT data FROM publication_requests WHERE run=?", (run,)).fetchone()
            if not row:
                raise HTTPException(409, "本次对话没有待确认的发布请求。")
            return json.loads(row[0])

    def record(self, run, target, work, result):
        if not result.get("url") or not result.get("revision"):
            return
        with self.store.connection() as db:
            row = db.execute("SELECT json_extract(request,'$.session_id') FROM runs WHERE id=?", (run,)).fetchone()
        if row and row[0]:
            with self.publisher.db() as db:
                db.execute("INSERT OR REPLACE INTO published_turns VALUES(?,?,?,?,?,?)",
                           (run, row[0], target.account, work.slug, result["revision"],
                            json.dumps({**result, "title": work.title, "slug": work.slug})))

    def decorate(self, session, runs):
        completed = {r["run_id"]: r for r in runs if r["status"] == "succeeded"}
        with self.publisher.db() as db:
            for row in db.execute("SELECT run,data FROM publication_requests WHERE session=?", (session,)):
                if row["run"] in completed:
                    data = json.loads(row["data"])
                    completed[row["run"]]["publication"] = {
                        k: v for k, v in data.items() if k not in ("digest", "account")
                    }
            for row in db.execute("SELECT run,receipt FROM published_turns WHERE session=?", (session,)):
                if row["run"] in completed:
                    completed[row["run"]]["receipt"] = merges.live(db, json.loads(row["receipt"]))
        return runs

    def receipt(self, run):
        with self.publisher.db() as db:
            row = db.execute("SELECT receipt FROM published_turns WHERE run=?", (run,)).fetchone()
            if not row:
                raise HTTPException(404, "尚未发布。")
            return merges.live(db, json.loads(row[0]))

    async def poll(self):
        async with self.connections.lock:
            target = self.connections.target()
            if not target.repo or not target.account:
                return
            with self.publisher.db() as db:
                job = db.execute("""SELECT * FROM gallery_checks WHERE repo=? AND account=?
                    AND state IN ('pending','merged') AND checked<=? ORDER BY checked,rowid LIMIT 1""",
                                 (target.repo, target.account, int(time.time()) - 15)).fetchone()
            if job:
                token = await self.connections.refresh("github") if job["state"] == "pending" else ""
                if self.connections.target() == target:
                    await merges.step(self.publisher, job, token)

    async def serve(self):
        while True:
            try:
                await self.poll()
            except HTTPException:
                # A locked keyring or disconnected account must never change the target.
                await asyncio.sleep(30)
            except Exception:
                logging.getLogger(__name__).warning("Could not refresh publication status")
                await asyncio.sleep(15)
            await asyncio.sleep(5)
