"""Trusted provider endpoints. Tokens and refresh grants stay with the service."""
import asyncio
import base64
import hashlib
import html
import json
import os
import re
import secrets
from dataclasses import dataclass
from typing import Literal
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from time import monotonic
from urllib.parse import quote, urlencode, urlparse

import httpx
from fastapi import FastAPI, HTTPException, Request

from agent_cook.server.desktop_connections import DesktopConnections, GitHubToken, GoogleClient, credential
from fastapi.responses import PlainTextResponse

from agent_cook.settings import write_private_file

TOKEN = "https://oauth2.googleapis.com/token"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
SCOPE = "https://www.googleapis.com/auth/"
GOOGLE = {"gmail": "gmail.readonly", "calendar": "calendar.events.readonly",
          "drive": "drive.metadata.readonly", "tasks": "tasks.readonly"}
ADDRESS = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


@dataclass(frozen=True)
class Signal:
    key: str
    title: str
    detail: str
    link: str


def encode(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class Connectors:
    def __init__(self, directory, transport=None, *, desktop=False):
        self.path = directory / "google.refresh"
        self.transport = transport
        self.lock = asyncio.Lock()
        self.pending = None
        self.access = None
        self.client_id = os.getenv("AGENT_COOK_GOOGLE_CLIENT_ID")
        self.secret = os.getenv("AGENT_COOK_GOOGLE_CLIENT_SECRET")
        self.redirect = os.getenv("AGENT_COOK_GOOGLE_REDIRECT_URI", "")
        self.github = os.getenv("AGENT_COOK_GITHUB_TOKEN")
        self.publishing = None
        self.desktop = DesktopConnections(directory) if desktop else None
        # A distributor can provision its own desktop client once. Never borrow another app's ID.
        self.preset = None
        if desktop and not (self.client_id or self.secret or self.redirect) and os.getenv("AGENT_COOK_GOOGLE_DESKTOP_CLIENT"):
            try:
                installed = json.loads(os.environ["AGENT_COOK_GOOGLE_DESKTOP_CLIENT"])["installed"]
                self.preset = GoogleClient(client_id=installed["client_id"], secret=installed["client_secret"])
            except (KeyError, TypeError, ValueError):
                pass
        self.manage_google = bool(desktop and not (self.client_id or self.secret or self.redirect
                                                   or os.getenv("AGENT_COOK_GOOGLE_REFRESH_TOKEN")))
        self.manage_github = bool(desktop and not self.github)
        if self.manage_google:
            self.client_id = self.desktop.data.get("client_id")
            self.secret = self.desktop.data.get("secret")
            if not self.client_id and self.preset:
                self.client_id = self.preset.client_id
                self.secret = self.preset.secret.get_secret_value()
        if self.manage_github:
            self.github = self.desktop.data.get("github")
        self.recipients = sorted({s.strip() for s in os.getenv("AGENT_COOK_MAIL_TO", "").split(",")
                                  if ADDRESS.fullmatch(s.strip())})

    def grant(self):
        if self.manage_google:
            return self.desktop.data.get("grant")
        if os.getenv("AGENT_COOK_GOOGLE_REFRESH_TOKEN"):
            return os.environ["AGENT_COOK_GOOGLE_REFRESH_TOKEN"]
        return self.path.read_text(encoding="ascii").strip() if self.path.is_file() else None

    def identity(self):
        grant = self.grant()
        return hashlib.sha256(grant.encode()).hexdigest() if grant else None

    def google_sources(self):
        if not (self.client_id and self.secret and self.grant()):
            return []
        # Legacy installs authorized both scopes together.
        if self.manage_google:
            return self.desktop.data.get("google_sources", ["gmail", "calendar"])
        return ["gmail", "calendar"]

    def github_login(self):
        if (self.manage_github and not self.github and self.publishing and self.publishing.editable()):
            return self.desktop.data.get("github_grant")
        return None

    async def github_token(self):
        if self.github:
            return self.github
        if self.github_login():
            async with self.publishing.lock:
                if self.github_login():
                    return await self.publishing.refresh("github")
        raise ValueError("GitHub 未连接。")

    def register(self, registry):
        from agent_cook.server.shared import register
        return register(self, registry)

    def status(self):
        url = urlparse(self.redirect)
        valid = url.path == "/oauth/google" and url.netloc and (
            url.scheme == "https" or (url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost"))
        )
        return {
            **({"local": True, "manageGoogle": self.manage_google, "manageGitHub": self.manage_github,
                "temporary": bool(self.desktop.data and not self.desktop.persisted), "locked": self.desktop.locked}
               if self.desktop else {}),
            "google": bool(self.google_sources()), "googleSources": self.google_sources(),
            "googleAccount": self.desktop.data.get("google_account") if self.manage_google else None,
            "githubShared": bool(self.github_login()), "githubLogin": self.github_login(),
            "oauth": bool((valid or self.manage_google) and self.client_id and self.secret and not os.getenv("AGENT_COOK_GOOGLE_REFRESH_TOKEN")),
            "github": bool(self.github or self.github_login()), "recipients": self.recipients,
        }

    def client(self):
        return httpx.AsyncClient(transport=self.transport, timeout=20, follow_redirects=False, trust_env=False)

    def mount(self, app):
        from agent_cook.server.shared import mount
        mount(self, app)
        if self.manage_github:
            @app.put("/v1/connections/github")
            async def github(body: GitHubToken):
                token = credential(body.token)
                try:
                    async with self.client() as client:
                        response = await client.get("https://api.github.com/notifications", params={"per_page": 1},
                                                    headers={"Authorization": "Bearer " + token})
                        response.raise_for_status()
                except httpx.HTTPError:
                    raise HTTPException(409, "无法读取 GitHub 通知，请检查网络和令牌权限。") from None
                self.desktop.update(github=token)
                self.github = token
                return self.status()

            @app.delete("/v1/connections/github")
            async def remove_github():
                self.desktop.update(github=None)
                self.github = None
                return self.status()

        if self.manage_google:
            @app.put("/v1/connections/google/client")
            async def configure(body: GoogleClient):
                secret = credential(body.secret)
                async with self.lock:
                    if self.grant():
                        raise HTTPException(409, "请先断开当前 Google 账号。")
                    self.desktop.update(client_id=body.client_id, secret=secret)
                    self.client_id, self.secret = body.client_id, secret
                    self.pending = None
                return self.status()

        @app.get("/v1/connections")
        async def status():
            return self.status()

        @app.post("/v1/connections/google")
        async def start(request: Request, source: Literal["gmail", "calendar", "drive", "tasks"] | None = None):
            if self.manage_google:
                server = request.scope.get("server")
                if not server or server[0] != "127.0.0.1" or not server[1]:
                    raise HTTPException(409, "本机回调不可用。")
                self.redirect = f"http://127.0.0.1:{server[1]}/oauth/google"
            if not self.status()["oauth"]:
                raise HTTPException(409, "请配置服务端 OAuth 客户端和回调地址。")
            state = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(48)
            if not self.manage_google and source in ("drive", "tasks"):
                raise HTTPException(409, "请在本机工作台连接此应用。")
            sources = list(self.google_sources())
            for name in ([source] if source and self.manage_google else ["gmail", "calendar"]):
                if name not in sources:
                    sources.append(name)
            self.pending = state, verifier, monotonic() + 600, sources
            scopes = [GOOGLE[name] for name in sources]
            if self.recipients and "gmail" in sources:
                scopes.append("gmail.send")
            if self.manage_google and source:
                scopes.append("userinfo.email")
            params = {
                "client_id": self.client_id, "redirect_uri": self.redirect, "response_type": "code",
                "scope": " ".join(SCOPE + s for s in scopes), "state": state,
                "access_type": "offline", "prompt": "consent", "code_challenge_method": "S256",
                "code_challenge": encode(hashlib.sha256(verifier.encode()).digest()),
            }
            if self.manage_google and self.desktop.data.get("google_account"):
                params["login_hint"] = self.desktop.data["google_account"]
            return {"url": "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)}

        @app.delete("/v1/connections/google")
        async def disconnect():
            if os.getenv("AGENT_COOK_GOOGLE_REFRESH_TOKEN"):
                raise HTTPException(409, "请在服务端移除环境变量。")
            self.pending = None
            async with self.lock:
                if self.manage_google:
                    self.desktop.update(grant=None, client_id=None, secret=None, google_sources=None, google_account=None)
                    self.client_id = self.preset.client_id if self.preset else None
                    self.secret = self.preset.secret.get_secret_value() if self.preset else None
                else:
                    self.path.unlink(missing_ok=True)
                self.access = None
            return {"google": False}

        # Google redirects a browser without the service bearer. Only a single-use
        # authenticated initiation can open this callback, for ten minutes.
        callback = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @callback.get("/google")
        async def finish(state: str = "", code: str = ""):
            pending = self.pending
            if not pending or monotonic() > pending[2] or not secrets.compare_digest(state.encode(), pending[0].encode()):
                raise HTTPException(400, "Invalid or expired authorization.")
            self.pending = None
            if not code:
                raise HTTPException(400, "Authorization not granted.")
            try:
                async with self.lock, self.client() as client:
                    r = await client.post(TOKEN, data={
                        "grant_type": "authorization_code", "code": code, "code_verifier": pending[1],
                        "client_id": self.client_id, "client_secret": self.secret, "redirect_uri": self.redirect,
                    })
                    r.raise_for_status()
                    result = r.json()
                    grant = result["refresh_token"]
                    if not isinstance(grant, str) or not grant:
                        raise ValueError
                    if self.manage_google:
                        granted = result.get("scope")
                        if granted is not None and not all(SCOPE + GOOGLE[k] in granted.split() for k in pending[3]):
                            raise HTTPException(409, "所选权限未全部授权，原连接已保留。")
                        email = self.desktop.data.get("google_account")
                        if "access_token" in result and SCOPE + "userinfo.email" in (granted or "").split():
                            info = await client.get("https://www.googleapis.com/oauth2/v2/userinfo",
                                                    headers={"Authorization": "Bearer " + result["access_token"]})
                            info.raise_for_status()
                            address = info.json()["email"]
                            if email and address != email:
                                raise HTTPException(409, "请选择已连接的 Google 账号，或先断开原账号。")
                            email = address
                        self.desktop.update(grant=grant, google_sources=pending[3], google_account=email,
                                            client_id=self.client_id, secret=self.secret)
                    else:
                        write_private_file(self.path, grant.encode("ascii"))
                    self.access = None
            except (httpx.HTTPError, KeyError, ValueError, OSError):
                raise HTTPException(502, "Could not save the Google grant. Reconnect to retry.") from None
            return PlainTextResponse("已连接 Google。请关掉此页，回到工作台。",
                                     headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

        app.mount("/oauth", callback)

    async def bearer(self, client, identity=None):
        async with self.lock:
            who = self.identity()
            if not who or (identity and identity != who):
                raise ValueError("Google connection changed.")
            if not self.access or monotonic() >= self.access[1] or self.access[2] != who:
                response = await client.post(TOKEN, data={
                    "grant_type": "refresh_token", "refresh_token": self.grant(),
                    "client_id": self.client_id, "client_secret": self.secret,
                })
                response.raise_for_status()
                data = response.json()
                self.access = data["access_token"], monotonic() + int(data["expires_in"]) - 60, who
            return {"Authorization": "Bearer " + self.access[0]}

    async def signals(self, source, since, now):
        if source not in ("github", "gmail", "calendar") or (source != "github" and source not in self.google_sources()):
            raise ValueError("请先连接此应用。")
        async with self.client() as client:
            headers = ({"Authorization": "Bearer " + await self.github_token()} if source == "github"
                       else await self.bearer(client))

            async def get(url, **params):
                res = await client.get(url, params=params, headers=headers)
                res.raise_for_status()
                return res.json()

            if source == "github":
                rows = []
                for page in range(1, 6):
                    batch = await get("https://api.github.com/notifications", since=since.isoformat(),
                                      per_page=100, page=page)
                    rows.extend(batch)
                    if len(batch) < 100:
                        break
                else:
                    raise ValueError("Too many GitHub notifications.")
                return [Signal(str(row["id"]) + row["updated_at"], row["subject"]["title"][:300],
                               row["repository"]["full_name"] + " · " + row["reason"],
                               "https://github.com/notifications") for row in rows]
            if source == "calendar":
                result = await get("https://www.googleapis.com/calendar/v3/calendars/primary/events",
                                   singleEvents="true", timeMin=now.isoformat(), orderBy="startTime",
                                   timeMax=(now + timedelta(hours=24)).isoformat(), maxResults=100)
                if result.get("nextPageToken"):
                    raise ValueError("Too many calendar entries.")
                return [Signal(row["id"] + row.get("updated", ""), row.get("summary", "日历事项")[:300],
                               row["start"].get("dateTime") or row["start"].get("date", ""),
                               "https://calendar.google.com/calendar/u/0/r") for row in result.get("items", [])
                        if row.get("status") != "cancelled"]
            # Small overlapping windows handle late delivery. Stop before advancing
            # the watermark when the configured page limit would lose messages.
            listing = await get(GMAIL, q=f"in:inbox after:{int(since.timestamp())}", maxResults=100)
            if listing.get("nextPageToken"):
                raise ValueError("Too many new messages.")
            result = []
            for entry in listing.get("messages", []):
                key = quote(entry["id"], safe="")
                msg = await get(GMAIL + "/" + key, format="metadata", metadataHeaders=["Subject", "From"])
                if int(msg.get("internalDate", 0)) < int(since.timestamp()*1000):
                    continue
                fields = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
                detail = fields.get("from", "")[:180] + "\n" + html.unescape(msg.get("snippet", ""))[:500]
                result.append(Signal(key, fields.get("subject", "无主题")[:300], detail,
                                     "https://mail.google.com/mail/u/0/#all/" + key))
            return result

    async def send(self, draft):
        if draft["recipient"] not in self.recipients:
            raise ValueError("Recipient no longer allowed.")
        message = EmailMessage()
        message["To"], message["Subject"] = draft["recipient"], draft["subject"]
        message.set_content(draft["body"])
        async with self.client() as client:
            headers = await self.bearer(client, draft["account"])
            response = await client.post(GMAIL + "/send", headers=headers,
                                         json={"raw": encode(message.as_bytes())})
            response.raise_for_status()
            return response.json()["id"]
