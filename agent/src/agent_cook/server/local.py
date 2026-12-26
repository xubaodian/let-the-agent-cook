"""Local-only adapter between directory-scoped CLI snapshots and the run journal."""
import mimetypes
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, replace
from datetime import UTC, datetime
from uuid import uuid4

from agent_cook.delivery import result_snapshots
from agent_cook.local_files import PortablePaths, portable_path
from agent_cook.sandbox.limits import TransferBudget
from agent_cook.server.store import _json
from agent_cook.state.local import LocalSession, LocalSessions


def checked(files):
    paths = PortablePaths()
    budget = TransferBudget()
    for name, content in files.items():
        paths.add(portable_path(name))
        if not budget.accept(name, len(content)):
            raise ValueError("Local session exceeds transfer limit.")
    return files


def exchanges(messages):
    question = []
    for message in messages:
        if message.role == "user":
            question.append(message.content)
        if message.role == "assistant" and not message.tool_calls and question:
            yield "\n".join(part for part in question if part), message.content
            question = []


class LocalBridge:
    def __init__(self, store, workspace):
        self.store = store
        self.workspace = workspace.resolve()
        self.desktop = self.workspace / ".sessions" / "desktop.sqlite3"
        with store.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS local_links (session_id TEXT PRIMARY KEY, "
                       "source TEXT, revision INTEGER, messages INTEGER, directory TEXT)")

    def sync(self, only=None):
        for path in LocalSessions.databases(self.workspace):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as source:
                    origin = None
                    if source.execute("SELECT 1 FROM sqlite_master WHERE name='origin'").fetchone():
                        origin = source.execute("SELECT directory FROM origin WHERE id=1").fetchone()
                    entries = source.execute("SELECT id,revision,saved_at FROM sessions WHERE ? IS NULL OR id=?",
                                             (only, only)).fetchall()
                with self.store.connection() as db:
                    for key, revision, stamp in entries:
                        if not re.fullmatch("[0-9a-f]{32}", key):
                            continue
                        link = db.execute("SELECT source,revision FROM local_links WHERE session_id=?", (key,)).fetchone()
                        if link and (link[0] != path.name or link[1] >= revision):
                            continue
                        self.import_one(path, key, origin[0] if origin else None, stamp)
            except (sqlite3.Error, ValueError, KeyError, OSError):
                # A stale database in another project must not block the workbench.
                continue

    def import_one(self, path, key, origin, stamp):
        current = LocalSessions(path).load(key)
        timestamp = datetime.fromtimestamp(stamp/1e9, UTC).isoformat()
        with self.store.connection(write=True) as db:
            link = db.execute("SELECT * FROM local_links WHERE session_id=?", (key,)).fetchone()
            if (link and (link["revision"] >= current.revision or link["source"] != path.name)) or (
                not link and db.execute("SELECT 1 FROM sessions WHERE id=?", (key,)).fetchone()
            ):
                return
            if db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running') "
                          "AND json_extract(request,'$.session_id')=?", (key,)).fetchone():
                return
            offset = link["messages"] if link else 0
            if offset >= len(current.history.messages):
                offset = max(0, len(current.history.messages) - 2)
            turns = list(exchanges(current.history.messages[offset:]))
            name = (turns[0][0] if turns else "")[:55] or "CLI"
            history = asdict(current.history)
            history["failed_tool_calls"] = sorted(history["failed_tool_calls"])
            db.execute(
                "INSERT INTO sessions(id,name,updated_at,model,history) VALUES (?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at,model=excluded.model,history=excluded.history",
                (key, name, timestamp, current.model, _json(history)),
            )
            for index, (task, answer) in enumerate(turns):
                run = uuid4().hex
                files = []
                if index == len(turns)-1:
                    for filename, data in checked(current.results).items():
                        relative = f"{run}-artifacts/cli/{portable_path(filename)}"
                        target = self.store.artifacts / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(data)
                        files.append({"id": uuid4().hex, "path": relative,
                                      "media_type": mimetypes.guess_type(filename)[0] or "application/octet-stream"})
                req = {"task": task, "model": current.model, "session_id": key, "file_ids": [], "origin": "cli"}
                db.execute("INSERT INTO runs(id,request,status,text,artifacts,created_at,finished_at) "
                           "VALUES (?,?,'succeeded',?,?,?,?)", (run,_json(req),answer,_json(files),timestamp,timestamp))
            db.execute("INSERT OR REPLACE INTO local_links VALUES (?,?,?,?,?)",
                       (key, path.name, current.revision, len(current.history.messages), origin))

    def load(self, key):
        with self.store.connection() as db:
            link = db.execute("SELECT source,revision FROM local_links WHERE session_id=?", (key,)).fetchone()
        if not link:
            return None
        if not re.fullmatch(r"(?:desktop|[0-9a-f]{64})\.sqlite3",link["source"]):
            raise ValueError("Invalid local session location.")
        path = self.desktop.parent / link["source"]
        if not path.is_file() or path.is_symlink():
            raise ValueError("Missing local snapshot.")
        saved = LocalSessions(path).load(key)
        if saved.revision != link["revision"]:
            raise ValueError("Session changed. Refresh and retry.")
        return path, saved

    def save(self, job, control, result):
        if not job.session_id or control.restricted:
            return
        path, before = control.local or (self.desktop, LocalSession(id=job.session_id))
        inputs = {**before.inputs, **self.store.input_files(job.file_ids)}
        results = dict(before.results)
        for name in self.store.input_files(job.file_ids, load=False):
            results.pop(name, None)
        omitted = set()
        snapshots = result_snapshots(self.store.artifacts / "trace", result, omitted=omitted) if result.artifacts else {}
        for name in omitted | snapshots.keys():
            # An evicted replacement must not resurrect an older file on the next turn.
            inputs.pop(name, None)
            results.pop(name, None)
        results.update(snapshots)
        try:
            checked({**inputs, **results})
        except ValueError:
            results = snapshots
            inputs = {k:v for k,v in inputs.items() if k not in results}
            try:
                checked({**inputs, **results})
            except ValueError:
                inputs = {}
        saved = LocalSessions(path).save(replace(before, history=control.history, model=job.model,
                                                 image_model=job.image_model, sandbox="native", inputs=inputs,
                                                 results=results, result_dir=None if result.artifacts else before.result_dir))
        with self.store.connection() as db:
            db.execute("INSERT INTO local_links(session_id,source,revision,messages) VALUES (?,?,?,?) "
                       "ON CONFLICT(session_id) DO UPDATE SET revision=excluded.revision,messages=excluded.messages",
                       (job.session_id, path.name, saved.revision, len(saved.history.messages)))
