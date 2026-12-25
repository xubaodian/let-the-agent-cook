"""Preview a frozen delivery locally, then publish once with explicit host approval."""
import asyncio
import base64
from hashlib import sha256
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
from agent_cook.sandbox.limits import MAX_FILE_BYTES, MAX_SITE_ARCHIVE
from agent_cook.server.desktop_connections import credential
from agent_cook.server.publish_connections import Connections
from agent_cook.server.publication_reviews import Reviews


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: str = Field(pattern=r"^[a-fA-F0-9]{32}$")
    token: SecretStr | None = None
    repo: str = Field(default="", max_length=150)
    github: SecretStr | None = None


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    artifact: str = ""
    from_chat: bool = False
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
    run: str
    existing: bool
    original: bool


def mount(app, store, artifact_file, preview_factory, desktop, *, transport=None):
    publisher = Publisher(store.database.parent, transport)
    tickets = {}
    lock = asyncio.Lock()
    renderers = asyncio.Semaphore(2)

    connections = Connections(desktop, tickets, lock, transport)
    connections.mount(app)
    target = connections.target
    reviews = store.publications = Reviews(publisher, connections, store)

    @app.get("/v1/publications/receipts/{run}")
    async def receipt(run: str):
        return reviews.receipt(run)

    if desktop:
        @app.put("/v1/publications/settings")
        async def configure(body: Settings):
            connections.guard()
            prior = target()
            value = Target(body.account, credential(body.token) if body.token else
                           (prior.token if body.account == prior.account else ""),
                           body.repo, credential(body.github) if body.github else
                           (prior.github if body.repo == prior.repo and body.repo else ""))
            try:
                value.validate(bool(body.repo))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            if lock.locked():
                raise HTTPException(409, "正在验证或发布，请稍后重试。")
            connections.stop()
            desktop.update(github_grant=None, cloudflare_grant=None, github_label=None, cloudflare_label=None,
                           publish_account=value.account, publish_token=value.token,
                           publish_repo=value.repo, publish_github=value.github if body.repo else "")
            tickets.clear()
            return connections.status()

        @app.delete("/v1/publications/settings")
        async def disconnect():
            connections.guard()
            if lock.locked():
                raise HTTPException(409, "正在验证或发布，请稍后重试。")
            connections.stop()
            desktop.update(github_grant=None, cloudflare_grant=None, github_label=None, cloudflare_label=None,
                           publish_account=None, publish_token=None, publish_repo=None, publish_github=None)
            tickets.clear()
            return connections.status()

    @app.post("/v1/publications/preview")
    async def preview(body: Preview):
        record = store.get(body.run)
        if not record or record["status"] != "succeeded":
            raise HTTPException(409, "请选择已完成任务中交付的文件。")
        chat = reviews.load(body.run) if body.from_chat else {}
        if body.from_chat and (body.artifact or body.version or body.slug):
            raise HTTPException(422, "请直接预览本次对话的作品。")
        current_target = target()
        existing = bool(chat.get("existing"))
        original = False
        if not existing:
            path, _ = artifact_file(body.run, chat.get("artifact", body.artifact))
            limit = MAX_SITE_ARCHIVE if path.name.endswith(".publish.zip") else MAX_FILE_BYTES
            if path.stat().st_size > limit:
                raise HTTPException(413, f"文件不能超过 {limit // 1024**2} MiB。")
        omitted_original = False
        try:
            if existing:
                if current_target.account != chat["account"]:
                    raise ValueError("当前连接与原发布账号不同。")
                work, original = publisher.restore(current_target.account, chat["slug"], chat["revision"])
            elif body.version:
                if not body.slug:
                    raise ValueError("请选择历史版本对应的作品短名。")
                work, _ = publisher.restore(current_target.account, body.slug, body.version)
            elif path.name.endswith(".publish.zip"):
                payload = path.read_bytes()
                if chat and sha256(payload).hexdigest() != chat["digest"]:
                    raise ValueError("交付包已变化，请重新发起发布。")
                work = await asyncio.to_thread(Bundle.decode, payload)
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
        if existing and (history["current"] != chat["revision"] or not history["verified"]
                         or history["url"] != chat["url"]):
            raise HTTPException(409, "线上版本已变化，请在对话中重新选择。")
        if target() != current_target:
            raise HTTPException(409, "发布连接已切换，请重新预览。")
        for key, pending in list(tickets.items()):
            if pending.expires < monotonic():
                del tickets[key]
        if len(tickets) >= 4:
            del tickets[next(iter(tickets))]
        ticket = token_urlsafe(24)
        tickets[ticket] = Ticket(work, current_target, history["current"], monotonic() + 900,
                                body.run, existing, original)
        mime = {"png": "png", "jpg": "jpeg", "webp": "webp"}[image_type(work.cover)]
        return {**work.metadata, **history, "ticket": ticket, "revision": work.revision(False),
                "omittedOriginal": omitted_original, "existing": existing, "original": original,
                "account": current_target.account, "repo": current_target.repo,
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
                if draft.existing and (not body.listing or body.original != draft.original
                                       or body.revision != draft.current):
                    raise ValueError("本次操作仅可收录原线上版本。")
                resolved = await connections.resolve(draft.target, body.listing or body.remove)
                result = await publisher.publish(resolved, draft.work, expected=draft.current,
                                                 original=body.original, listing=body.listing, remove=body.remove)
                reviews.record(draft.run, draft.target, draft.work, result)
                return result
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            except (httpx.HTTPError, KeyError, TypeError, OSError):
                raise HTTPException(502, "未确认发布结果，请核查服务状态后刷新预览。") from None
