"""Authenticated desktop-only binding of a publishing destination to an OAuth session."""
import asyncio
import os
import re
from dataclasses import dataclass, field, replace
from secrets import token_urlsafe
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from agent_cook.publishing.service import Target
from agent_cook.server import publish_login as login
from agent_cook.server.desktop_connections import credential

Provider = Literal["github", "cloudflare"]
KEYS = {"github": ("publish_repo", "publish_github"), "cloudflare": ("publish_account", "publish_token")}
GH = "https://api.github.com"
CF = "https://api.cloudflare.com/client/v4"
REPO = r"[A-Za-z0-9-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*"
ACCOUNT = r"[a-fA-F0-9]{32}"


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination: str = Field(min_length=1, max_length=150)
    attempt: str | None = Field(None, max_length=100)
    token: SecretStr | None = None


@dataclass
class Attempt:
    provider: Provider
    key: str = field(default_factory=lambda: token_urlsafe(24))
    prompt: login.Prompt = field(default_factory=login.Prompt)
    session: login.Session | None = None
    choices: list = field(default_factory=list)
    shared: bool = False
    error: str = ""
    task: asyncio.Task | None = None
    timer: asyncio.TimerHandle | None = None


class Connections:
    def __init__(self, desktop, tickets, lock, transport):
        self.desktop = desktop
        self.tickets = tickets
        self.lock = lock
        self.transport = transport
        self.pending: Attempt | None = None

    def editable(self):
        return self.desktop is not None and not any(os.getenv("AGENT_COOK_PUBLISH_" + key)
                                                   for key in ("TOKEN", "ACCOUNT", "REPO", "GITHUB"))

    def target(self):
        return Target.load(self.desktop.data if self.editable() else None)

    def guard(self):
        if not self.editable():
            raise HTTPException(409, "当前使用环境变量管理发布连接。")
        if self.desktop.locked:
            raise HTTPException(409, "请先解锁系统凭据库并重启客户端。")

    def status(self):
        value = self.target()
        data = self.desktop.data if self.editable() else {}
        gh, cf = bool(data.get("github_grant")), bool(data.get("cloudflare_grant"))
        cloud = bool((cf or value.token) and value.account)
        gallery = bool((gh or value.github) and value.repo)
        return {"account": value.account, "repo": value.repo, "cloud": cloud, "gallery": gallery,
                "editable": self.editable(), "locked": bool(self.desktop and self.desktop.locked),
                "cloudflareOAuth": cf, "githubOAuth": gh, "domain": data.get("cloudflare_label"),
                "login": data.get("github_label"),
                "temporary": bool(data and not self.desktop.persisted and (cloud or gallery))}

    def stop(self, key=None):
        attempt = self.pending
        if attempt and (key is None or attempt.key == key):
            self.pending = None
            if attempt.timer:
                attempt.timer.cancel()
            if attempt.task and not attempt.task.done():
                attempt.task.cancel()

    async def get(self, url, token, **params):
        async with httpx.AsyncClient(transport=self.transport, timeout=15, trust_env=False) as client:
            response = await client.get(url, params=params, headers={"Authorization": "Bearer " + token})
        if response.status_code == 401:
            raise ValueError("授权已失效，请重新连接。")
        if not response.is_success:
            raise ValueError(f"无法访问所选目标（HTTP {response.status_code}），请检查账号和权限。")
        return response.json()

    async def discover(self, provider, token):
        choices = []
        for page in range(1, 11):
            if provider == "github":
                rows = await self.get(GH + "/user/repos", token, page=page, per_page=100, sort="pushed")
                choices.extend({"id": r["full_name"], "name": r["full_name"]} for r in rows
                               if r.get("permissions", {}).get("push") and not r.get("archived")
                               and re.fullmatch(REPO, r["full_name"]))
            else:
                rows = (await self.get(CF + "/accounts", token, page=page, per_page=50))["result"]
                choices.extend({"id": r["id"], "name": r["name"] + " · " + r["id"][-6:]} for r in rows
                               if re.fullmatch(ACCOUNT, r["id"]))
            if len(rows) < (100 if provider == "github" else 50):
                break
        if not choices and provider == "cloudflare":
            raise ValueError("没有获得 Cloudflare 账号访问权限。")
        return choices

    async def verify_notifications(self, token):
        await self.get(GH + "/notifications", token, per_page=1)
        return (await self.get(GH + "/user", token))["login"]

    async def verify(self, provider, destination, token):
        if provider == "github":
            if not re.fullmatch(REPO, destination):
                raise ValueError("仓库名格式为 owner/repo。")
            repo = await self.get(f"{GH}/repos/{destination}", token)
            if (repo.get("archived") or not repo.get("permissions", {}).get("push")
                    or repo["full_name"].lower() != destination.lower()):
                raise ValueError("此仓库已归档或当前账号没有写入权限。")
            return (await self.get(GH + "/user", token))["login"]
        if not re.fullmatch(ACCOUNT, destination):
            raise ValueError("请检查 32 位 Account ID。")
        result = await self.get(f"{CF}/accounts/{destination}/workers/subdomain", token)
        domain = (result.get("result") or {}).get("subdomain")
        if not result.get("success") or not domain or not re.fullmatch("[a-z0-9-]{1,63}", domain):
            raise ValueError("请先在 Cloudflare Workers & Pages 启用 workers.dev 子域。")
        return domain + ".workers.dev"

    async def complete(self, attempt, reuse):
        try:
            async with asyncio.timeout(login.TIMEOUT):
                if reuse:
                    async with self.lock:
                        token = await self.refresh(attempt.provider)
                        session = login.Session(token, self.desktop.data[attempt.provider + "_grant"])
                else:
                    session = await login.authorize(attempt.provider, prompt=attempt.prompt)
                choices = await self.discover(attempt.provider, session.token)
                if attempt.provider == "github" and (not choices or attempt.shared):
                    choices.insert(0, {"id": "@notifications", "name": "仅连接通知，稍后选择仓库"})
                attempt.choices, attempt.session = choices, session
        except Exception as exc:
            attempt.error = str(exc) if type(exc) is ValueError else "授权未完成，请检查网络或重新连接。"

    def require(self, key):
        if not self.pending or self.pending.key != key:
            raise HTTPException(409, "本次授权已取消或过期，请重新连接。")
        return self.pending

    async def refresh(self, provider):
        key = provider + "_grant"
        grant = self.desktop.data.get(key)
        if not grant:
            return self.desktop.data.get(KEYS[provider][1], "")
        try:
            session = await login.authorize(provider, profile=grant)
        except Exception:
            raise HTTPException(409, "授权已失效，请重新连接 " + provider + "。") from None
        if provider == "github":
            # A changed or replaced CLI credential must never silently change the publishing identity.
            try:
                actor = (await self.get(GH + "/user", session.token))["login"]
            except (httpx.HTTPError, ValueError, TypeError, KeyError):
                raise HTTPException(409, "无法验证 GitHub 账号，请检查网络或重新连接。") from None
            if actor.casefold() != grant.casefold():
                raise HTTPException(409, "GitHub 登录账号与绑定不一致，请重新授权。")
        elif session.profile != grant:
            self.desktop.update(**{key: session.profile})
        return session.token

    async def resolve(self, target, listing):
        if not self.editable():
            return target
        return replace(target, token=await self.refresh("cloudflare"),
                       github=await self.refresh("github") if listing else "")

    def mount(self, app):
        root = "/v1/publications"
        app.get(root + "/settings")(self.status)
        if not self.desktop:
            return

        @app.post(root + "/oauth/{provider}")
        async def begin(provider: Provider, reuse: bool = False, shared: bool = False):
            self.guard()
            self.stop()
            attempt = self.pending = Attempt(provider, shared=shared)
            attempt.task = asyncio.create_task(self.complete(attempt, reuse))
            attempt.timer = asyncio.get_running_loop().call_later(login.TIMEOUT, self.stop, attempt.key)
            return {"attempt": attempt.key}

        @app.get(root + "/oauth/{key}")
        async def poll(key: str):
            self.guard()
            current = self.require(key)
            if current.error:
                self.stop(key)
                raise HTTPException(422, current.error)
            return {"url": current.prompt.url, "code": current.prompt.code, "options": current.choices}

        @app.delete(root + "/oauth/{key}")
        async def cancel(key: str):
            self.stop(key)
            return {"cancelled": True}

        @app.put(root + "/connections/{provider}")
        async def bind(provider: Provider, body: Selection):
            async with self.lock:
                self.guard()
                dest, token_key = KEYS[provider]
                if body.attempt and body.token is not None:
                    raise HTTPException(422, "请只选择一种登录方式。")
                if body.attempt:
                    attempt = self.require(body.attempt)
                    if (provider != attempt.provider or not attempt.session
                            or not any(option["id"] == body.destination for option in attempt.choices)):
                        raise HTTPException(422, "请选择本次授权返回的目标。")
                    token, profile = attempt.session.token, attempt.session.profile
                elif body.token is not None:
                    token, profile = credential(body.token), None
                else:
                    raise HTTPException(422, "请先完成授权。")
                try:
                    notifications_only = provider == "github" and body.attempt and body.destination == "@notifications"
                    label = (await self.verify_notifications(token) if notifications_only else
                             await self.verify(provider, body.destination, token))
                except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
                    raise HTTPException(422, str(exc) if type(exc) is ValueError else "检查连接失败，请稍后重试。") from None
                if body.attempt:
                    self.require(body.attempt)
                    if provider == "github" and label.casefold() != profile.casefold():
                        raise HTTPException(409, "GitHub 登录账号与授权不一致，请重新授权。")
                self.desktop.update(**{dest: None if notifications_only else body.destination, token_key: None if profile else token,
                                       provider + "_grant": profile, provider + "_label": label})
                self.stop()
                self.tickets.clear()
                return self.status()

        @app.post(root + "/connections/{provider}/check")
        async def check(provider: Provider):
            async with self.lock:
                self.guard()
                destination = self.desktop.data.get(KEYS[provider][0])
                if not destination and not (provider == "github" and self.desktop.data.get("github_grant")):
                    raise HTTPException(409, "请先连接账号。")
                try:
                    token = await self.refresh(provider)
                    label = (await self.verify(provider, destination, token) if destination
                             else await self.verify_notifications(token))
                except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
                    raise HTTPException(422, str(exc) if type(exc) is ValueError else "检查连接失败，请稍后重试。") from None
                return {"label": label}

        @app.delete(root + "/connections/{provider}")
        async def disconnect(provider: Provider):
            async with self.lock:
                self.guard()
                self.stop()
                self.desktop.update(**dict.fromkeys((*KEYS[provider], provider + "_grant", provider + "_label")))
                self.tickets.clear()
                return self.status()
