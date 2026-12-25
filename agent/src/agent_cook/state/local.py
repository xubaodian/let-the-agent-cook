import json
import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
from uuid import uuid4

from agent_cook.state import recovery
from agent_cook.state.session import Checkpoint, Message, Session
from agent_cook.tools.spec import ToolCall


@dataclass(frozen=True, slots=True)
class LocalSession:
    id: str = field(default_factory=lambda: uuid4().hex)
    revision: int = 0
    history: Session = field(default_factory=Session)
    model: str | None = None
    image_model: str | None = None
    sandbox: str | None = None
    inputs: dict[str, bytes] = field(default_factory=dict)
    results: dict[str, bytes] = field(default_factory=dict)
    result_dir: str | None = None
    created_on: str = field(default_factory=lambda: date.today().isoformat())

    def continue_history(self, model: str) -> Session:
        messages = list(self.history.messages)
        if self.model != model:
            messages = [replace(message, provider_data={}) for message in messages]
        return Session(messages, self.history.checkpoint, set(self.history.failed_tool_calls))


class LocalSessions:
    """Atomically save a conversation and its file snapshots for one project."""

    def __init__(self, database: Path) -> None:
        self._database = database
        database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                    saved_at INTEGER NOT NULL, record TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS local_drafts (
                    id TEXT PRIMARY KEY, saved_at INTEGER NOT NULL, created_on TEXT, sandbox TEXT, image_model TEXT
                );
                CREATE TABLE IF NOT EXISTS draft_inputs (
                    id TEXT, path TEXT, content BLOB NOT NULL, PRIMARY KEY(id,path)
                );
                CREATE TABLE IF NOT EXISTS session_files (
                    session_id TEXT NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL,
                    content BLOB NOT NULL, PRIMARY KEY (session_id, kind, path)
                );
            """)

            recovery.initialize(db)

    @classmethod
    def for_directory(cls, workspace: Path, directory: Path) -> "LocalSessions":
        identity = sha256(os.fsencode(os.path.normcase(directory.resolve()))).hexdigest()
        database = workspace / ".sessions" / f"{identity}.sqlite3"
        legacy = directory / ".agent-cook" / "sessions.sqlite3"
        if legacy.is_file() and not database.exists():
            database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with closing(sqlite3.connect(database.with_suffix(".lock"), timeout=5)) as lease:
                lease.execute("BEGIN IMMEDIATE")
                if not database.exists():
                    with TemporaryDirectory(dir=database.parent) as staging:
                        copy = Path(staging) / "sessions.sqlite3"
                        with (
                            closing(sqlite3.connect(legacy.resolve().as_uri() + "?mode=ro", uri=True)) as old,
                            closing(sqlite3.connect(copy)) as new,
                        ):
                            old.backup(new)
                        copy.replace(database)
        index = cls(database)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS origin (id INTEGER PRIMARY KEY, directory TEXT)")
            db.execute("INSERT OR REPLACE INTO origin VALUES (1,?)", (str(directory),))
        return index

    @staticmethod
    def databases(workspace: Path):
        folder = workspace.resolve() / ".sessions"
        for path in sorted(folder.glob("*.sqlite3")):
            scope = len(path.stem) == 64 and all(c in "0123456789abcdef" for c in path.stem)
            if (scope or path.stem == "desktop") and not path.is_symlink() and path.is_file():
                yield path

    @classmethod
    def resume_store(cls, workspace: Path, directory: Path, session_id: str | None):
        default = cls.for_directory(workspace, directory)
        if session_id is None:
            return default
        # An explicit ID is portable within this user's workspace. --last remains per-directory.
        for path in cls.databases(workspace):
            try:
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    if db.execute("SELECT 1 FROM sessions WHERE id=?", (session_id,)).fetchone() or (
                        db.execute("SELECT 1 FROM sqlite_master WHERE name='local_drafts'").fetchone()
                        and db.execute("SELECT 1 FROM local_drafts WHERE id=?", (session_id,)).fetchone()
                    ):
                        return cls(path)
            except sqlite3.Error:
                continue
        return default

    def load(self, session_id: str | None) -> LocalSession:
        with closing(sqlite3.connect(self._database)) as db, db:
            db.execute("BEGIN")
            if session_id is None:
                row = db.execute(
                    "SELECT id, revision, record FROM sessions ORDER BY saved_at DESC LIMIT 1"
                ).fetchone()
            else:
                row = db.execute("SELECT id, revision, record FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if row is None:
                raise ValueError("No matching session in this working directory.")
            session_id, revision, payload = row
            snapshots: dict[str, dict[str, bytes]] = {"inputs": {}, "results": {}}
            for kind, path, content in db.execute(
                "SELECT kind, path, content FROM session_files WHERE session_id = ?", (session_id,),
            ):
                snapshots[kind][path] = content

        record = json.loads(payload)
        history = Session(
            messages=[
                Message(**{**message, "tool_calls": tuple(ToolCall(**call) for call in message["tool_calls"])})
                for message in record.pop("messages")
            ],
            checkpoint=Checkpoint(**checkpoint) if (checkpoint := record.pop("checkpoint")) else None,
            failed_tool_calls=set(record.pop("failed_tool_calls")),
        )
        return LocalSession(id=session_id, revision=revision, history=history, **record, **snapshots)

    def resume(self, key: str | None) -> LocalSession:
        """Include pending CLI tasks in --last, without exporting them as completed desktop turns."""
        with closing(sqlite3.connect(self._database)) as db:
            if key is None:
                row = db.execute("""SELECT id,saved_at FROM sessions UNION ALL
                    SELECT id,saved_at FROM local_drafts ORDER BY saved_at DESC LIMIT 1""").fetchone()
                if not row:
                    raise ValueError("No matching session in this working directory.")
                key = row[0]
            draft = db.execute("""SELECT r.model,d.created_on,d.sandbox,d.image_model FROM local_drafts d
                JOIN recovery r ON r.session_id=d.id WHERE d.id=? AND r.revision=0""", (key,)).fetchone()
        if draft:
            return LocalSession(id=key, model=draft[0], created_on=draft[1], sandbox=draft[2], image_model=draft[3])
        return self.load(key)

    def begin(self, saved, model, sandbox, image_model, history, added, *, run_id=None):
        key = saved.id
        run_id = run_id or uuid4().hex

        @contextmanager
        def connection(*, write=False):
            with closing(sqlite3.connect(self._database)) as db, db:
                db.row_factory = sqlite3.Row
                if write:
                    db.execute("BEGIN IMMEDIATE")
                    current = db.execute("SELECT revision FROM sessions WHERE id=?", (key,)).fetchone()
                    owner = db.execute("SELECT run_id FROM recovery WHERE session_id=?", (key,)).fetchone()
                    if ((current[0] if current else 0) != saved.revision or
                            (owner[0] if owner else None) != (run_id if journal.started else previous)):
                        raise ValueError("Session changed. Resume the latest version.")
                    if not journal.started:
                        db.execute("INSERT OR REPLACE INTO local_drafts VALUES(?,?,?,?,?)",
                                   (key, time_ns(), saved.created_on, sandbox, image_model))
                        db.executemany("INSERT OR REPLACE INTO draft_inputs VALUES(?,?,?)",
                                       [(key, name, data) for name, data in added.items()])
                yield db

        journal = recovery.Recovery(connection, key, run_id, model, revision=saved.revision)
        with connection() as db:
            row = db.execute("SELECT * FROM recovery WHERE session_id=?", (key,)).fetchone()
            previous = row["run_id"] if row else None
            if row:
                journal.load(db, row, history, added)
            prior = dict(db.execute("SELECT path,content FROM draft_inputs WHERE id=?", (key,)))
        supplied = {**prior, **added}
        journal.workspace.inputs = {**saved.inputs, **saved.results, **supplied}
        return journal, supplied

    def save(self, session: LocalSession, *, journal=None) -> LocalSession:
        revision = session.revision + 1
        record = json.dumps({
            "messages": [asdict(message) for message in session.history.messages],
            "checkpoint": asdict(session.history.checkpoint) if session.history.checkpoint is not None else None,
            "failed_tool_calls": sorted(session.history.failed_tool_calls),
            "model": session.model, "image_model": session.image_model, "sandbox": session.sandbox,
            "result_dir": session.result_dir, "created_on": session.created_on,
        }, ensure_ascii=False)
        with closing(sqlite3.connect(self._database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute("SELECT run_id FROM recovery WHERE session_id=?", (session.id,)).fetchone()
            if pending:
                if not journal or pending[0] != journal.run:
                    raise ValueError("A CLI task is pending. Resume it in the terminal first.")
                recovery.clear(db, session.id)
                db.execute("DELETE FROM local_drafts WHERE id=?", (session.id,))
                db.execute("DELETE FROM draft_inputs WHERE id=?", (session.id,))
            if session.revision == 0:
                db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (session.id, revision, time_ns(), record))
            else:
                written = db.execute(
                    "UPDATE sessions SET revision = ?, saved_at = ?, record = ? WHERE id = ? AND revision = ?",
                    (revision, time_ns(), record, session.id, session.revision),
                )
                if written.rowcount != 1:
                    raise ValueError("This session changed in another terminal. Resume the latest version.")
            db.execute("DELETE FROM session_files WHERE session_id = ?", (session.id,))
            db.executemany(
                "INSERT INTO session_files VALUES (?, ?, ?, ?)",
                (
                    (session.id, kind, path, content)
                    for kind, files in (("inputs", session.inputs), ("results", session.results))
                    for path, content in files.items()
                ),
            )
        return replace(session, revision=revision)
