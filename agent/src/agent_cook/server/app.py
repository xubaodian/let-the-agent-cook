import asyncio
import json
import logging
import os
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import compare_digest
from time import monotonic
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from agent_cook.core.types import DEFAULT_RUN_CONCURRENCY, AgentRunError, RunResult
from agent_cook.events.control import RunControl
from agent_cook.model.catalog import REASONING_EFFORTS
from agent_cook.server.automations import Scheduler
from agent_cook.server import extensions as extension_api
from agent_cook.server.personal import Personal
from agent_cook.server.connectors import Connectors
from agent_cook.server.sessions import mount_sessions, save_history
from agent_cook.server.recovery import LOCAL_SAVE_ERROR, prepare, recover_downloads
from agent_cook.events.journal import RunEvents
from agent_cook.protocol.events import RunEvent
from agent_cook.sandbox.interface import SandboxError, SandboxFactory
from agent_cook.sandbox.limits import MAX_FILE_BYTES, file_limit
from agent_cook.sandbox.paths import portable_path
from agent_cook.server.store import TERMINAL, ConflictingRun, Job, RunStore

Execute = Callable[[Job, dict[str, bytes], RunEvents, Path], Awaitable[RunResult]]
_RUN_TERMINALS = frozenset({"run.completed", "run.failed", "run.cancelled"})
log = logging.getLogger(__name__)


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str = Field(min_length=1, max_length=100_000)
    session_id: str | None = None
    file_ids: list[str] = Field(default_factory=list, max_length=256)
    model: str | None = None
    image_model: str | None = None
    disable_image: bool = False
    extensions: extension_api.Choice | None = None
    planning: bool = False
    reasoning_effort: str | None = None
    resume_from: str | None = Field(None, min_length=1, max_length=128)


class RunQueue:
    def __init__(self, store: RunStore, execute: Execute) -> None:
        self.store = store
        self.execute = execute
        self.ready = asyncio.Event()
        self.controls: dict[str, RunEvents] = {}
        self.active: dict[str, asyncio.Task[RunResult]] = {}

    async def consume(self, limit: int = 0) -> None:
        # Each child claims and registers its job before its first await. Cancellation
        # can never land between marking a run active in SQLite and owning the task.
        async def take_next():
            if limit and len(self.active) >= limit:
                return
            job = self.store.claim()
            if job is not None:
                self.ready.set()  # Dispatch the next job without waiting for this one.
                await self.run(job)

        self.ready.set()  # Include submissions still queued at startup.
        async with asyncio.TaskGroup() as runs:
            while True:
                await self.ready.wait()
                self.ready.clear()
                runs.create_task(take_next())

    async def run(self, job: Job) -> None:
        terminal: RunEvent | None = None

        def record(event: RunEvent) -> None:
            nonlocal terminal
            if event.parent_run_id is None and event.type in _RUN_TERMINALS:
                terminal = event
            else:
                self.store.append(event)

        events = RunEvents(record, run_id=job.id)
        self.controls[job.id] = events
        events.control = RunControl()

        async def execute() -> RunResult:
            nonlocal terminal
            files, effective, events.recovery, restored = await asyncio.to_thread(
                prepare, self.store, job, events.control,
            )
            if restored:
                events.emit("context.restored", **restored)
            if getattr(self.store, "publications", None):
                self.store.publications.attach(job, events.control)
            if (job.session_id and not events.control.restricted and events.control.budget is None
                    and events.control.workflow_file is None and not job.planning):
                events.control.connectors = getattr(self.store, "connectors", None)
            result = await self.execute(
                job, files, events, self.store.artifacts / f"{job.id}-artifacts",
            )
            if events.control.workflow_file is not None:
                reason = None
                if result.text.lstrip().startswith("[BLOCKED]"):
                    reason = result.text.lstrip()[9:].strip()[:1000] or "请检查本步所需资料。"
                elif events.control.workflow_file and not result.artifacts:
                    reason = "该步骤未提交约定的文件。"
                if reason:
                    terminal = None
                    raise AgentRunError("工作流已停止。" + reason)
            if events.control.publication:
                events.control.publication.finish(result)
            if self.store.local:
                try:
                    self.store.local.save(effective, events.control, result)
                except (ValueError, OSError, sqlite3.Error) as error:
                    terminal = None
                    raise AgentRunError(LOCAL_SAVE_ERROR) from error
                except Exception:
                    terminal = None
                    raise
            return result

        task = asyncio.create_task(execute())
        self.active[job.id] = task
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            stopping = asyncio.current_task().cancelling()
            if stopping:
                if not task.done() and not task.cancelling():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                self.store.finish(job.id, "interrupted", error="The service stopped during this run.")
                raise
            self.store.finish(job.id, "cancelled", event=terminal)
        except ValueError:
            self.store.finish(job.id, "failed", error="Unable to restore or save the task. Refresh the session and check its files.")
        except AgentRunError as error:
            self.store.finish(job.id, "failed", error=str(error), event=terminal)
        except Exception as error:
            self.store.finish(job.id, "failed", error=f"Run failed ({type(error).__name__}).", event=terminal)
        else:
            self.store.finish(job.id, "succeeded", result=result, event=terminal,
                              session=save_history(job, events.control))
        finally:
            if getattr(self.store, "learning", None):
                self.store.learning.wake.set()
            self.active.pop(job.id, None)
            self.controls.pop(job.id, None)
            self.ready.set()  # A workflow may have enqueued its next step.


def create_app(
    directory: Path, *, token: str, execute: Execute, chat_default: str, concurrency: int = DEFAULT_RUN_CONCURRENCY,
    image_default: str | None = None, chat_choices: tuple[str, ...] = (),
    image_choices: tuple[str, ...] = (), workspace: bool = False,
    local_workspace: Path | None = None,
    client_dir: Path | None = None, preview_factory: SandboxFactory | None = None,
    capabilities: dict | None = None, extension_manager=None, memory_complete=None,
    reclaim: Callable[[str], Awaitable[None]] | None = None,
) -> FastAPI:
    if not token.strip() or type(concurrency) is not int or concurrency < 0:
        raise ValueError("Provide a service token and a non-negative concurrency limit (0 is unlimited).")
    chat_models = tuple(dict.fromkeys((chat_default, *chat_choices)))
    image_models = tuple(dict.fromkeys(model for model in (image_default, *image_choices) if model and workspace))
    store = RunStore(directory)
    store.extension_manager = extension_manager
    if local_workspace is not None:
        from agent_cook.server.local import LocalBridge
        store.local = LocalBridge(store, local_workspace)
    queue = RunQueue(store, execute)
    scheduler = Scheduler(store, queue, chat_default, image_default if workspace else None)
    embedded = local_workspace is not None and os.getenv("AGENT_COOK_DESKTOP_READY") == "port-v1"
    personal = Personal(store, queue, chat_default, Connectors(directory, desktop=embedded))
    store.connectors = personal.connectors
    from agent_cook.server import memory
    store.learning = memory.Learning(store, memory_complete)
    bearer = HTTPBearer(auto_error=False)

    def tick(now):
        personal.tick(now)
        projects.advance(store,queue,chat_models,image_default if workspace else None)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        with store.serve():
            interrupted = store.recover()
            personal.recover()
            if reclaim is not None:
                for run_id in interrupted:
                    try:
                        await reclaim(run_id)
                    except SandboxError:
                        log.warning("Could not reclaim the Docker sandbox for interrupted run %s.", run_id)
            workers = [asyncio.create_task(queue.consume(concurrency))]
            workers.append(asyncio.create_task(scheduler.serve(tick)))
            workers.append(asyncio.create_task(personal.serve()))
            workers.append(asyncio.create_task(store.publications.serve()))
            if memory_complete:
                workers.append(asyncio.create_task(store.learning.serve()))
            try:
                yield
            finally:
                for worker in workers:
                    worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)

    def authenticate(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> None:
        if credentials is None or not compare_digest(credentials.credentials.encode(), token.encode()):
            raise HTTPException(401, "Invalid service token.", headers={"WWW-Authenticate": "Bearer"})

    app = FastAPI(
        title="Agent Cook", lifespan=lifespan, dependencies=[Depends(authenticate)],
        docs_url=None, redoc_url=None, openapi_url=None,
    )

    if client_dir:
        if not (client_dir / "index.html").is_file() or store.database.resolve().is_relative_to(client_dir.resolve()):
            raise ValueError("Provide a built client directory separate from server data.")
        app.mount("/app", StaticFiles(directory=client_dir, html=True))
    if extension_manager is not None:
        extension_api.mount(app, extension_manager, store)
    mount_sessions(app, store, queue)
    scheduler.mount(app)
    personal.mount(app)
    memory.mount(app,store)
    from agent_cook.server import projects, workflows
    workflows.mount(app, store, queue, chat_models, image_default if workspace else None, workspace)
    projects.mount(app, store, queue, chat_models, image_default if workspace else None, workspace)

    @app.get("/v1/capabilities")
    async def features():
        with store.connection() as db:
            busy = db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running') LIMIT 1").fetchone()
        return {**(capabilities or {}), "workspace": workspace, "busy": bool(busy), "projects": True, "memory": True, "planning": True, "workflows": True}

    def get_run(run_id: str) -> dict:
        record = store.get(run_id)
        if record is None:
            raise HTTPException(404, "Run not found.")
        if store.local and record["status"] == "failed":
            with store.connection() as db:
                recover_downloads(store, db, record)
        return record

    @app.get("/healthz")
    async def health():
        return {"status": "ok"}

    @app.get("/v1/usage")
    def usage(session: str = "", since: str = ""):
        from agent_cook.server.usage import totals
        return totals(store, session, since)

    @app.get("/v1/models")
    async def models():
        return {
            "chat": {"default": chat_default, "available": chat_models},
            "image": {"default": image_default if workspace else None, "available": image_models},
        }

    @app.post("/v1/files", status_code=201)
    async def upload(request: Request, name: str):
        if not workspace:
            raise HTTPException(409, "This service needs a workspace backend to accept attachments.")
        try:
            if portable_path(name) != name:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "Provide a portable relative path.") from None
        contents = bytearray()
        async for chunk in request.stream():
            if len(contents) + len(chunk) > file_limit(name):
                raise HTTPException(413, "The attachment exceeds the file size limit.")
            contents.extend(chunk)
        file_id = store.add_file(name, bytes(contents))
        return {"file_id": file_id, "name": name, "bytes": len(contents)}

    @app.post("/v1/runs", status_code=202)
    async def submit(
        body: Submission, key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)] = None,
    ):
        if not body.task.strip():
            raise HTTPException(422, "Provide a nonempty task.")
        if body.file_ids and not workspace:
            raise HTTPException(422, "This service needs a workspace backend to run with attachments.")
        if body.model is not None and body.model not in chat_models:
            raise HTTPException(422, "Select a chat model from /v1/models.")
        if body.reasoning_effort not in (None, "default", *REASONING_EFFORTS):
            raise HTTPException(422, "请选择有效的推理档位。")
        if body.disable_image and body.image_model is not None:
            raise HTTPException(422, "Cannot select and disable image generation at the same time.")
        if body.image_model is not None and body.image_model not in image_models:
            raise HTTPException(422, "Select an image model from /v1/models.")
        chosen = None
        if body.extensions is not None and extension_manager is None:
            raise HTTPException(409, "此服务未启用扩展管理。")
        if extension_manager is not None:
            with store.connection() as db:
                row = db.execute("SELECT project_id FROM sessions WHERE id=?", (body.session_id,)).fetchone()
                restricted = db.execute("SELECT 1 FROM findings WHERE session_id=? UNION SELECT 1 FROM reviews "
                                        "WHERE session_id=?", (body.session_id, body.session_id)).fetchone()
            if not restricted and body.extensions is not None:
                chosen = extension_api.snapshot(extension_manager, body.extensions)
            elif not restricted:
                values, _ = extension_manager.defaults(row[0] if row else None, body.session_id)
                if extension_manager.local or "versions" in values:
                    chosen = values
        job = Job(
            uuid4().hex, body.task, tuple(body.file_ids), body.model or chat_default,
            None if body.disable_image else body.image_model or (image_default if workspace else None),
            body.session_id, chosen, body.planning,
            reasoning_effort=body.reasoning_effort, resume_from=body.resume_from,
        )
        try:
            if store.local and job.session_id:
                await asyncio.to_thread(store.local.sync, job.session_id)
            if job.resume_from:
                with store.connection() as db:
                    if not db.execute("""SELECT 1 FROM runs WHERE id=? AND json_extract(request,'$.session_id')=?
                        AND status IN ('failed','cancelled','interrupted')""", (job.resume_from,job.session_id)).fetchone():
                        raise HTTPException(409, "该恢复点不可用，请刷新当前会话。")
            store.input_files(job.file_ids, load=False)
            run_id = store.enqueue(job, key)
        except ConflictingRun as error:
            raise HTTPException(409, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        queue.ready.set()
        return get_run(run_id)

    @app.post("/v1/runs/{run_id}/team/{step}/{action}")
    async def manage_worker(run_id:str, step:str, action:str):
        from agent_cook.tools.spec import ToolError
        events=queue.controls.get(run_id)
        if not events or not events.team or events.control.closed or events.team.closing:
            raise HTTPException(409,"任务已结束")
        try:
            events.team.manage(action,step)
        except ToolError as error:
            raise HTTPException(409,"子任务状态已变化") from error
        return {"ok":True}

    @app.get("/v1/runs/{run_id}")
    async def status(run_id: str):
        return get_run(run_id)

    @app.post("/v1/runs/{run_id}/cancel", status_code=202)
    async def cancel(run_id: str):
        if get_run(run_id)["status"] == "queued":
            store.finish(run_id, "cancelled", expected="queued")
        elif (task := queue.active.get(run_id)) is not None and not task.done() and not task.cancelling():
            task.cancel()
        return get_run(run_id)

    @app.get("/v1/runs/{run_id}/events")
    async def events(
        run_id: str,
        last: Annotated[int, Header(alias="Last-Event-ID", ge=0, le=2**63 - 1)] = 0,
        follow: bool = True,
    ):
        get_run(run_id)

        async def stream():
            seq = last
            heartbeat = monotonic()
            while True:
                # Reading status first keeps the terminal event visible even if a run finishes during polling.
                terminal = not follow or get_run(run_id)["status"] in TERMINAL
                rows = store.events_after(run_id, seq)
                if rows:
                    for seq, payload in rows:
                        event = json.loads(payload)
                        yield f"id: {seq}\nevent: {event['type']}\ndata: {payload}\n\n"
                    # The desktop protocol bridge can request a single bounded batch.
                    # Leaving a session then never strands a long-lived local connection.
                    if not follow:
                        return
                    heartbeat = monotonic()
                    continue
                if terminal:
                    return
                if monotonic() - heartbeat >= 15:
                    yield ": keep-alive\n\n"
                    heartbeat = monotonic()
                await asyncio.sleep(0.2)

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def artifact_file(run_id: str, artifact_id: str):
        files = get_run(run_id)["artifacts"]
        selected = next((file for file in files if file["id"] == artifact_id), None)
        if selected is None:
            raise HTTPException(404, "Artifact not found.")
        root = (store.artifacts / f"{run_id}-artifacts").resolve()
        target = (store.artifacts / selected["path"]).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(404, "Artifact file not found.")
        return target, selected["media_type"]

    from agent_cook.server import publications, web_preview
    web_preview.mount(app, artifact_file)
    publications.mount(app, store, artifact_file, preview_factory, personal.connectors.desktop)
    personal.connectors.publishing = store.publications.connections

    @app.get("/v1/runs/{run_id}/artifacts/{artifact_id}")
    async def artifact(run_id: str, artifact_id: str):
        target, media = artifact_file(run_id, artifact_id)
        return FileResponse(target, media_type=media, filename=target.name,
                            headers={"X-Content-Type-Options": "nosniff"})

    previews = asyncio.Semaphore(1)

    @app.get("/v1/runs/{run_id}/artifacts/{artifact_id}/preview")
    async def preview(run_id: str, artifact_id: str):
        target, _ = artifact_file(run_id, artifact_id)
        suffix = target.suffix.lower()
        if not preview_factory or suffix not in (".docx", ".pptx", ".xlsx", ".odt", ".odp", ".ods"):
            raise HTTPException(415, "需要隔离且关闭网络的 Office 转换环境，请下载原件。")
        if target.stat().st_size > MAX_FILE_BYTES:
            raise HTTPException(413, "文件太大，请下载原件。")
        name = "preview" + suffix
        try:
            async with previews, preview_factory.open(uuid4().hex) as box:
                await box.put_file(name, target.read_bytes())
                result = await box.exec(["soffice", "--headless", "--convert-to", "pdf", "--outdir", ".", name],
                                        cwd=".", timeout_seconds=90)
                if result.exit_code or result.timed_out:
                    raise SandboxError("Conversion failed.")
                pdf = await box.get_file("preview.pdf")
                if not pdf.startswith(b"%PDF"):
                    raise SandboxError("Invalid PDF.")
        except (SandboxError, OSError, TimeoutError):
            raise HTTPException(503, "工作区未能转换文件，请检查 LibreOffice 或下载原件。") from None
        return Response(pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})

    return app
