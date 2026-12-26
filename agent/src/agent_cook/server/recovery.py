"""Bind the private runtime journal to ordinary session runs, including desktop sessions."""
import json
import re
from dataclasses import replace

from agent_cook.local_files import LocalTree, portable_path
from agent_cook.sandbox.limits import TransferBudget
from agent_cook.server.sessions import restore
from agent_cook.state.recovery import Recovery
from agent_cook.state.session import Message

INTERRUPTED = {"failed", "cancelled", "interrupted"}
LOCAL_SAVE_ERROR = "本机会话保存失败。请检查磁盘空间，以及同一会话是否在其他终端被修改。"
_SAVE_ERRORS = {LOCAL_SAVE_ERROR, "Unable to restore or save the task. Refresh the session and check its files."}


def eligible(db, key):
    # Workflows, schedules and restricted reviews have their own permissions and lifecycle.
    return key and not db.execute("""
        SELECT 1 FROM reviews WHERE session_id=? UNION ALL
        SELECT 1 FROM findings WHERE session_id=? UNION ALL
        SELECT 1 FROM workflow_runs WHERE session_id=? UNION ALL
        SELECT 1 FROM firings f JOIN runs r ON r.id=f.run_id WHERE json_extract(r.request,'$.session_id')=?
        LIMIT 1""", (key,) * 4).fetchone()


def _summary(db, row):
    count = db.execute("SELECT count(*) FROM recovery_files WHERE session_id=? AND content IS NOT NULL",
                       (row["session_id"],)).fetchone()[0]
    return dict(source=row["run_id"], rounds=row["rounds"], files=count, partial=bool(row["partial"]))


def _legacy(db, key, run):
    # preview.12 kept the request and event log but did not persist failed tool exchanges.
    return db.execute("""
        SELECT id,request FROM runs WHERE id=? AND json_extract(request,'$.session_id')=?
        AND status IN ('failed','cancelled','interrupted') AND started_at IS NOT NULL
        AND NOT EXISTS(SELECT 1 FROM events WHERE run_id=runs.id
            AND json_extract(event,'$.type')='run.started' AND json_extract(event,'$.data.recoverable')=1)
    """, (run, key)).fetchone()


def decorate(db, key, runs):
    if not runs or not eligible(db, key):
        return
    restored = {row[0]: json.loads(row[1]) for row in db.execute(
        "SELECT run_id,summary FROM restored_runs WHERE session_id=?", (key,))}
    for run in runs:
        if run["run_id"] in restored:
            run["restored"] = restored[run["run_id"]]
    last = runs[-1]
    if last["status"] in ("queued", "running"):
        return
    row = db.execute("SELECT * FROM recovery WHERE session_id=?", (key,)).fetchone()
    if row:
        last["recovery"] = _summary(db, row)
        return
    # Offer an explicit fallback even when a user already tried 'continue' in an older build.
    used = {info["source"] for info in restored.values()}
    for run in reversed(runs):
        if run["status"] in INTERRUPTED and run["run_id"] not in used and _legacy(db, key, run["run_id"]):
            run["recovery"] = dict(source=run["run_id"], rounds=0, files=0, partial=True, legacy=True)
            break


def _recorded_exports(db, source):
    # Only re-open paths actually exported by the root run, under its own artifact directory.
    for event, in db.execute("""
        SELECT event FROM events WHERE run_id=? AND json_extract(event,'$.type')='artifact.created'
        AND json_extract(event,'$.parent_run_id') IS NULL ORDER BY seq DESC""", (source,)):
        record = json.loads(event)
        item = record["data"]["artifact"]
        parts = item["path"].split("/", 2)
        if (len(parts) != 3 or parts[0] != source + "-artifacts" or record.get("run_id", source) != source):
            continue
        yield parts[1], parts[2], item


def recover_downloads(store, db, run):
    """Expose receipts left by failed desktop saves, without changing history or retrying a tool."""
    if not store.local or run["status"] != "failed" or run["artifacts"] or run["error"] not in _SAVE_ERRORS:
        return
    found = {}
    for batch, name, item in _recorded_exports(db, run["run_id"]):
        if (name in found or not re.fullmatch(r"[0-9a-f]{32}", batch)
                or not re.fullmatch(batch + r"-[1-9][0-9]*", item.get("id", ""))):
            continue
        try:
            with LocalTree(store.artifacts).open_file(item["path"]):
                found[name] = item
        except (OSError, ValueError):
            continue
    if found:
        run["artifacts"] = list(reversed(found.values()))
        run["error"] = "会话未能完整保存。下方是本轮已提交、仍可下载的文件，请核对版本。"


def _legacy_files(store, db, source, files):
    budget = TransferBudget()
    imported = {}
    for _, name, item in _recorded_exports(db, source):
        if name in files or name in imported:
            continue
        try:
            name = portable_path(name)
            content = LocalTree(store.artifacts).read_bytes(item["path"], budget.available(name))
        except (OSError, ValueError):
            continue
        if budget.accept(name, len(content)):
            imported[name] = content
    return imported


def prepare(store, job, control):
    """Load the normal baseline first, then prefer a newer draft over the local CLI bridge."""
    key = job.session_id
    with store.connection() as db:
        if not eligible(db, key):
            if job.resume_from:
                raise ValueError("Not a resumable session.")
            return restore(store, job, control), job, None, None
        row = db.execute("SELECT * FROM recovery WHERE session_id=?", (key,)).fetchone()
        legacy = None
        if not row:
            previous = db.execute("""SELECT id FROM runs WHERE json_extract(request,'$.session_id')=?
                AND id!=? ORDER BY position DESC LIMIT 1""", (key,job.id)).fetchone()
            legacy = _legacy(db, key, job.resume_from or (previous and previous[0]))
        source = row["run_id"] if row else legacy["id"] if legacy else None
        if job.resume_from and source != job.resume_from:
            raise ValueError("The recovery point has changed.")
        overrides = store.input_files(job.file_ids, load=False)
        prior = json.loads(row["inputs"]) if row else json.loads(legacy["request"])["file_ids"] if legacy else []
        if prior:
            keep = [fid for fid in prior if db.execute("SELECT name FROM files WHERE id=?", (fid,)).fetchone()[0]
                    not in overrides]
            job = replace(job, file_ids=(*keep, *job.file_ids))
    files = restore(store, job, control)
    if control.restricted or control.budget is not None or control.workflow_file is not None:
        return files, job, None, None
    revision = control.local[1].revision if control.local else 0
    journal = Recovery(store.connection, key, job.id, job.model, revision=revision, inputs=job.file_ids)
    journal.workspace.inputs = files
    journal.workspace.protected.update(control.protected_files)
    if not source:
        return files, job, journal, None

    history = control.history
    with store.connection() as db:
        if row:
            journal.load(db, row, history, overrides)
            info = _summary(db, row)
            consumed = row["notes"]
        else:
            consumed = 0
            history.messages.append(Message("user", json.loads(legacy["request"])["task"]))
            checkpoint = db.execute("""SELECT json_extract(event,'$.data.checkpoint') FROM events
                WHERE run_id=? AND json_extract(event,'$.type')='context.compacted'
                AND json_extract(event,'$.parent_run_id') IS NULL ORDER BY seq DESC LIMIT 1""", (source,)).fetchone()
            if checkpoint and checkpoint[0]:
                history.messages.append(Message("user", "Prior unverified progress summary:\n" + checkpoint[0][:16000]))
            journal.imported = _legacy_files(store, db, source, files)
            # Overlay exported files in the sandbox, independently of the user attachment budget.
            journal.workspace.stored.update({path: len(data) for path, data in journal.imported.items()})
            journal.resumed = True
            journal.workspace.partial = True
            info = dict(source=source, rounds=0, files=len(journal.imported), partial=True, legacy=True)
        notes = db.execute("""SELECT json_extract(event,'$.data.text') FROM events
            WHERE run_id=? AND json_extract(event,'$.type')='run.steering' ORDER BY seq""", (source,)).fetchall()
        history.messages.extend(Message("user", note[0]) for note in notes[consumed:])
    control.instructions += journal.instructions()
    with store.connection() as db:
        db.execute("INSERT INTO restored_runs VALUES(?,?,?,?)",
                   (job.id, key, json.dumps(info), json.dumps(job.file_ids)))
    return files, job, journal, info
