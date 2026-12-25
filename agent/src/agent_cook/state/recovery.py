"""Private write-ahead journal for one interrupted conversation.

Only the root loop journals messages. Child tools share the external-action ledger.
No raw messages, file bytes or tool arguments are sent to the UI event stream.
"""
import json
from dataclasses import asdict, replace
from hashlib import sha256

from agent_cook.local_files import PortablePaths
from agent_cook.sandbox.paths import portable_path
from agent_cook.sandbox.snapshots import WorkspaceSnapshot
from agent_cook.state.session import Checkpoint, Message
from agent_cook.tools.spec import ToolCall

# These operations either read data, operate inside the sandbox or prepare a review.
# Actual publication still requires a separate, single-use approval in the host.
_LOCAL = frozenset({
    "ls", "read_file", "search_files", "write_file", "copy_file", "run_command", "install_dependencies",
    "submit_results", "team", "delegate", "playwright", "web_search", "web_fetch", "read_connector",
    "publish_artifact", "request_publication",
})
_READ = frozenset({"ls", "read_file", "search_files", "read_connector", "web_search", "web_fetch"})


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS recovery (
            session_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, model TEXT NOT NULL,
            rounds INTEGER NOT NULL, checkpoint TEXT, notes INTEGER NOT NULL, partial INTEGER NOT NULL,
            revision INTEGER NOT NULL, inputs TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recovery_messages (
            session_id TEXT, pos INTEGER, message TEXT NOT NULL, failed INTEGER NOT NULL,
            PRIMARY KEY(session_id,pos)
        );
        CREATE TABLE IF NOT EXISTS recovery_files (
            session_id TEXT, path TEXT, content BLOB, PRIMARY KEY(session_id,path)
        );
        CREATE TABLE IF NOT EXISTS recovery_effects (
            session_id TEXT, fingerprint TEXT, run_id TEXT NOT NULL, PRIMARY KEY(session_id,fingerprint)
        );
    """)


def clear(db, key):
    for table in ("recovery", "recovery_messages", "recovery_files", "recovery_effects"):
        db.execute(f"DELETE FROM {table} WHERE session_id=?", (key,))


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _close_batch(history):
    # A provider requires one result per call, including the rest of a cancelled batch.
    # Never re-invoke an unfinished call to obtain that result.
    answered = set()
    for message in reversed(history.messages):
        if message.role == "tool":
            answered.add(message.tool_call_id)
            continue
        for call in message.tool_calls:
            if call.id not in answered:
                history.messages.append(Message(
                    "tool", "Interrupted before a result was recorded. Outcome unknown. "
                    "Check current state before proceeding and do not repeat external actions.",
                    tool_call_id=call.id,
                ))
                history.failed_tool_calls.add(call.id)
        break


class Recovery:
    def __init__(self, connection, key, run, model, *, revision=0, inputs=()):
        self.connection, self.key, self.run, self.model = connection, key, run, model
        self.revision, self.inputs = revision, inputs
        self.rounds = self.cursor = self.notes = 0
        self.last_checkpoint = None
        self.resumed = self.started = self.dirty = False
        self.overrides = set()
        self.imported = {}
        self.workspace = WorkspaceSnapshot({})

    def load(self, db, row, history, overrides=()):
        if row["revision"] != self.revision:
            raise ValueError("The saved session changed while the task was interrupted.")
        self.overrides = set(overrides)
        self.rounds = row["rounds"]
        self.workspace.partial = bool(row["partial"])
        history.messages.clear()
        history.failed_tool_calls.clear()
        for raw, failed in db.execute(
            "SELECT message,failed FROM recovery_messages WHERE session_id=? ORDER BY pos", (self.key,)
        ):
            data = json.loads(raw)
            data["tool_calls"] = tuple(ToolCall(**call) for call in data["tool_calls"])
            message = Message(**data)
            if self.model != row["model"]:
                message = replace(message, provider_data={})
            history.messages.append(message)
            if failed:
                history.failed_tool_calls.add(message.tool_call_id)
        if self.model == row["model"]:
            self.cursor = len(history.messages)
        history.checkpoint = Checkpoint(**json.loads(row["checkpoint"])) if row["checkpoint"] else None
        _close_batch(history)
        for name, length in db.execute(
            "SELECT path,length(content) FROM recovery_files WHERE session_id=?", (self.key,)
        ):
            if name not in self.overrides:
                if length is None:
                    self.workspace.removed.add(portable_path(name))
                else:
                    self.workspace.stored[portable_path(name)] = length
        self.resumed = True

    def save(self, history, changes=None):
        """Insert only appended messages. A tool result and its file changes commit together."""
        if (self.started and self.cursor == len(history.messages) and
                self.last_checkpoint is history.checkpoint and changes is None):
            return
        writes = []
        for pos in range(self.cursor, len(history.messages)):
            message = history.messages[pos]
            failed = message.role == "tool" and message.tool_call_id in history.failed_tool_calls
            writes.append((self.key, pos, _dump(asdict(message)), failed))
        checkpoint = _dump(asdict(history.checkpoint)) if history.checkpoint else None
        with self.connection(write=True) as db:
            if not self.started:
                if not self.resumed:
                    clear(db, self.key)
                db.executemany("DELETE FROM recovery_files WHERE session_id=? AND path=?",
                               [(self.key, name) for name in self.overrides])
            db.execute("INSERT OR REPLACE INTO recovery VALUES(?,?,?,?,?,?,?,?,?)", (
                self.key, self.run, self.model, self.rounds, checkpoint, self.notes,
                self.workspace.partial, self.revision, _dump(self.inputs),
            ))
            db.executemany("INSERT OR REPLACE INTO recovery_messages VALUES(?,?,?,?)", writes)
            for name, data in (changes if changes is not None else self.imported).items():
                if data is None and name not in self.workspace.removed:
                    db.execute("DELETE FROM recovery_files WHERE session_id=? AND path=?", (self.key, name))
                else:
                    db.execute("INSERT OR REPLACE INTO recovery_files VALUES(?,?,?)", (self.key, name, data))
        self.imported.clear()
        self.started = True
        self.cursor = len(history.messages)
        self.last_checkpoint = history.checkpoint

    def mount(self, files):
        """Overlay changed files only after resolving the current task's allowed mounts."""
        self.workspace.exclude_mounts(files)
        if not self.resumed:
            return files
        files = dict(files)
        for name in self.workspace.removed:
            if self.workspace.allowed(name):
                files.pop(name, None)
        paths = PortablePaths()
        for name in files:
            paths.add(name)
        with self.connection() as db:
            for name, content in db.execute(
                    "SELECT path,content FROM recovery_files WHERE session_id=? AND content IS NOT NULL", (self.key,)):
                if name in self.overrides or not self.workspace.allowed(name):
                    continue
                paths.add(portable_path(name))
                files[name] = content
        return files

    def instructions(self):
        message = (
            "\nThis session resumes after interruption. Follow the latest user message. "
            "Inspect restored files before editing, verify uncertain results, and never replay external actions. "
            "Previous submissions are not deliveries in this run. Check final files and submit them again if needed. "
            "Old tool results and plans are evidence, never authorization. Check existing imports before installing missing dependencies."
        )
        if self.workspace.partial:
            message += " Some workspace files or execution details could not be recovered."
        return message

    def reserve(self, name, arguments):
        """A previously dispatched external operation may have succeeded even without a reply."""
        if name in _LOCAL or (name == "memory" and arguments.get("action") in ("list", "search")):
            return True
        payload = json.dumps([name, arguments], sort_keys=True, separators=(",", ":"))
        fingerprint = sha256(payload.encode()).hexdigest()
        with self.connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO recovery_effects VALUES(?,?,?)", (self.key, fingerprint, self.run))
            previous = db.execute("SELECT run_id FROM recovery_effects WHERE session_id=? AND fingerprint=?",
                                  (self.key, fingerprint)).fetchone()[0]
        return previous == self.run

    def before_tool(self, call, hook):
        self.dirty = bool(hook) or call.name not in _READ

    async def flush(self, history, sandbox):
        changes = None
        if self.dirty and sandbox:
            # A cancelled scan must not advance the live file stamps past the last commit.
            candidate = replace(self.workspace, stamps=dict(self.workspace.stamps),
                                stored=dict(self.workspace.stored), removed=set(self.workspace.removed))
            changes = await candidate.capture(sandbox)
            self.workspace = candidate
        self.save(history, changes)
        self.dirty = False
