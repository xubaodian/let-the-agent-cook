"""Preview a frozen delivery locally, then publish once with explicit host approval."""
import asyncio
import base64
import os
from dataclasses import dataclass, replace
from secrets import token_urlsafe
from time import monotonic
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from agent_cook.publishing.bundle import Bundle, SLUG, image_type
from agent_cook.publishing.prepare import prepare
from agent_cook.publishing.service import Publisher, Target
from agent_cook.sandbox.interface import SandboxError
from agent_cook.sandbox.limits import MAX_FILE_BYTES
from agent_cook.server.desktop_connections import credential


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: str = Field(pattern=r"^[a-fA-F0-9]{32}$")
    token: SecretStr | None = None
    repo: str = Field(default="", max_length=150)
    github: SecretStr | None = None


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    artifact: str
    slug: str | None = Field(None, max_length=40, pattern="^" + SLUG + "$")
    title: str = Field("", max_length=100)
    summary: str = Field("", max_length=300)
    game: bool = False
    version: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str
    listing: bool = False
    original: bool = False
    remove: bool = False


@dataclass(frozen=True)
class Ticket:
    work: Bundle
    target: Target
    current: str | None
    expires: float


def mount(app, store, artifact_file, preview_factory, desktop, *, transport=None):
    publisher = Publisher(store.database.parent, transport)
    tickets = {}
    lock = asyncio.Lock()
    renderers = asyncio.Semaphore(2)

    def target():
        return Target.load(desktop.data if desktop else None)

    def editable():
        return desktop is not None and not any(os.getenv("AGENT_COOK_PUBLISH_" + key)
                                               for key in ("TOKEN", "ACCOUNT", "REPO", "GITHUB"))

    @app.get("/v1/publications/settings")
    async def status():
        value = target()
        return {"account": value.account, "repo": value.repo, "cloud": bool(value.token and value.account),
                "gallery": bool(value.github and value.repo), "editable": editable(),
                "temporary": bool(desktop and not desktop.persisted and desktop.data.get("publish_token"))}

    if desktop:
        @app.put("/v1/publications/settings")
        async def configure(body: Settings):
            if not editable():
                raise HTTPException(409, "当前使用环境变量管理发布连接。")
            prior = target()
            value = Target(body.account, credential(body.token) if body.token else
                           (prior.token if body.account == prior.account else ""),
                           body.repo, credential(body.github) if body.github else
                           (prior.github if body.repo == prior.repo and body.repo else ""))
            try:
                value.validate(bool(body.repo))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            desktop.update(publish_account=value.account, publish_token=value.token,
                           publish_repo=value.repo, publish_github=value.github if body.repo else "")
            tickets.clear()
            return await status()

        @app.delete("/v1/publications/settings")
        async def disconnect():
            if not editable():
                raise HTTPException(409, "当前使用环境变量管理发布连接。")
            desktop.update(publish_account=None, publish_token=None, publish_repo=None, publish_github=None)
            tickets.clear()
            return await status()

    @app.post("/v1/publications/preview")
    async def preview(body: Preview):
        record = store.get(body.run)
        if not record or record["status"] != "succeeded":
            raise HTTPException(409, "请选择已完成任务中交付的文件。")
        path, _ = artifact_file(body.run, body.artifact)
        if path.stat().st_size > MAX_FILE_BYTES:
            raise HTTPException(413, "单个文件不能超过 16 MiB。")
        current_target = target()
        omitted_original = False
        try:
            if body.version:
                if not body.slug:
                    raise ValueError("请选择历史版本对应的作品短名。")
                work, _ = publisher.restore(current_target.account, body.slug, body.version)
            elif path.name.endswith(".publish.zip"):
                work = await asyncio.to_thread(Bundle.decode, path.read_bytes())
            elif preview_factory and path.suffix.lower() in (".html", ".htm", ".pptx") and body.slug:
                kind = "slides" if path.suffix.lower() == ".pptx" else ("game" if body.game else "website")
                async with renderers, preview_factory.open(uuid4().hex) as box:
                    entry = "source" + path.suffix.lower()
                    await box.put_file(entry, path.read_bytes())
                    work = await prepare(box, entry=entry, slug=body.slug, title=body.title,
                                         summary=body.summary, kind=kind, include_original=kind == "slides")
                # Allow the rendered slides alone when the optional original would overflow the archive.
                try:
                    await asyncio.to_thread(Bundle.decode, await asyncio.to_thread(work.encode))
                except ValueError:
                    if not work.original:
                        raise
                    work = replace(work, original=None)
                    omitted_original = True
                    await asyncio.to_thread(Bundle.decode, await asyncio.to_thread(work.encode))
            else:
                raise ValueError("请选择发布包，或在有离线预览环境时选择单文件 HTML、PPTX。")
        except (SandboxError, TimeoutError, OSError):
            raise HTTPException(422, "预览失败，请检查离线浏览器或 LibreOffice 运行环境。") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        history = publisher.history(current_target.account, work.slug)
        for key, pending in list(tickets.items()):
            if pending.expires < monotonic():
                del tickets[key]
        if len(tickets) >= 4:
            del tickets[next(iter(tickets))]
        ticket = token_urlsafe(24)
        tickets[ticket] = Ticket(work, current_target, history["current"], monotonic() + 900)
        mime = {"png": "png", "jpg": "jpeg", "webp": "webp"}[image_type(work.cover)]
        return {**work.metadata, **history, "ticket": ticket, "revision": work.revision(False),
                "omittedOriginal": omitted_original,
                "withOriginal": work.revision(True) if work.original else None,
                "files": [{"name": k, "bytes": len(v)} for k, v in work.files.items()],
                "cover": f"data:image/{mime};base64," + base64.b64encode(work.cover).decode()}

    @app.delete("/v1/publications/{ticket}")
    async def cancel(ticket: str):
        tickets.pop(ticket, None)
        return {"cancelled": True}

    @app.post("/v1/publications/{ticket}/confirm")
    async def confirm(ticket: str, body: Approval):
        async with lock:
            draft = tickets.pop(ticket, None)
            if not draft or draft.expires < monotonic() or draft.target != target():
                raise HTTPException(409, "预览已失效，请重新检查发布内容。")
            try:
                if body.revision != draft.work.revision(body.original) or (body.listing and body.remove):
                    raise ValueError("内容或发布范围与预览不匹配。")
                return await publisher.publish(draft.target, draft.work, expected=draft.current,
                                               original=body.original, listing=body.listing, remove=body.remove)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            except (httpx.HTTPError, KeyError, TypeError, OSError):
                raise HTTPException(502, "未确认发布结果，请核查服务状态后刷新预览。") from None
