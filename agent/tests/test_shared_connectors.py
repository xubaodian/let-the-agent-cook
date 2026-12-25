import asyncio
import importlib.util
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx


class SDKTest(unittest.TestCase):
    def test_http_client_and_credential_boundary(self):
        path = Path(__file__).parents[1] / "sdk" / "agent_cook_sdk.py"
        spec = importlib.util.spec_from_file_location("agent_cook_sdk", path)
        sdk = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sdk)
        with self.assertRaises(ValueError):
            sdk.AgentCook("http://external.invalid", "test")
        with self.assertRaises(ValueError):
            sdk.AgentCook("https://user@external.invalid", "test")

        submitted = []
        def respond(req):
            self.assertEqual(req.headers["authorization"], "Bearer fixture")
            if req.url.path == "/v1/runs":
                self.assertEqual(req.headers["idempotency-key"], "fixed")
                self.assertEqual(json.loads(req.content)["reasoning_effort"], "max")
                submitted.append(json.loads(req.content))
            return httpx.Response(200, json={
                "/v1/usage": [{"cached": 87}],
                "/v1/connectors": {"sources": {"github": "notifications"}},
                "/v1/connectors/read": {"items": [{"title": "Review"}]},
                "/v1/sessions": {"id": "session"}, "/v1/runs": {"run_id": "run"},
                "/v1/runs/run": {"status": "running"}, "/v1/models": {"chat": {}}
            }[req.url.path])

        with sdk.AgentCook("http://127.0.0.1:8020", "fixture", transport=httpx.MockTransport(respond)) as app:
            self.assertIn("github", app.connectors())
            self.assertEqual(app.read("github")[0]["title"], "Review")
            self.assertIn("chat", app.models())
            self.assertEqual(app.usage(session_id="session")[0]["cached"], 87)
            job = app.submit("check", session_id=app.session("Test"), reasoning_effort="max", request_id="fixed")
            self.assertEqual(app.run(job["run_id"])["status"], "running")
            self.assertNotIn("disable_image", submitted[-1])
            app.submit("draw", session_id="s", image_model="gpt-image-2", reasoning_effort="max", request_id="fixed")
            self.assertEqual(submitted[-1]["image_model"], "gpt-image-2")
            app.submit("text", session_id="s", disable_image=True, reasoning_effort="max", request_id="fixed")
            self.assertTrue(submitted[-1]["disable_image"])
            with self.assertRaises(ValueError):
                app.submit("bad", session_id="s", disable_image=True, image_model="gpt-image-2")
            with self.assertRaises(ValueError):
                app.run("../secrets")


@unittest.skipUnless(importlib.util.find_spec("fastapi"), "Requires server")
class SharingTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from agent_cook.server.connectors import Connectors
        from agent_cook.server.publish_connections import Connections
        from agent_cook.server import publish_login as login
        from fastapi import FastAPI

        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("agent_cook.server.desktop_connections._keyring"))
        self.enterContext(patch.object(login, "authorize", new_callable=AsyncMock,
                                       return_value=login.Session("browser-only", "owner")))
        self.actor = "owner"
        self.transport = httpx.MockTransport(self.reply)
        self.c = Connectors(self.root, self.transport, desktop=True)
        self.p = Connections(self.c.desktop, {}, asyncio.Lock(), self.transport)
        self.c.publishing = self.p
        self.addCleanup(self.p.stop)
        app = FastAPI()
        self.c.mount(app)
        self.p.mount(app)
        self.web = await self.enterAsyncContext(httpx.AsyncClient(
            base_url="http://127.0.0.1:8123/v1/", transport=httpx.ASGITransport(app=app)))

    def reply(self, req):
        if req.url.host == "api.github.com":
            self.assertEqual(req.headers["authorization"], "Bearer browser-only")
            return httpx.Response(200, json={
                "/user": {"login": self.actor}, "/user/repos": [],
                "/notifications": [{"id": "id", "subject": {"title": "Review"}, "reason": "review_requested",
                                    "updated_at": "date", "repository": {"full_name": "owner/project"}}]
            }[req.url.path])
        if req.url.path == "/token":
            return httpx.Response(200, json={"refresh_token": "test", "access_token": "short", "expires_in": 3600,
                                            "scope": "https://www.googleapis.com/auth/drive.metadata.readonly"})
        self.assertEqual(req.headers["authorization"], "Bearer short")
        if req.url.path.endswith("/files"):
            self.assertIn("trashed = false", req.url.params["q"])
            return httpx.Response(200, json={"files": [{"name": "report", "private": "secret"}]})
        if req.url.path.endswith("/tasks"):
            return httpx.Response(200, json={"items": [{"title": "Todo", "notes": "private"}, {"status":"completed"}]})
        raise AssertionError(req.url)

    async def test_oauth_notifications_without_write_access_and_account_lock(self):
        from agent_cook.tools.registry import ToolRegistry
        from agent_cook.tools.spec import ToolCall
        base = "publications/"
        key = (await self.web.post(base + "oauth/github?shared=true")).json()["attempt"]
        await self.p.pending.task
        self.assertEqual(self.p.pending.choices[0]["id"], "@notifications")
        state = (await self.web.put(base + "connections/github",
                                    json={"attempt": key, "destination": "@notifications"})).json()
        self.assertTrue(state["githubOAuth"])
        self.assertFalse(state["gallery"])
        self.assertTrue(self.c.status()["githubShared"])
        self.assertNotIn("browser-only", str(self.c.desktop.data))
        self.assertEqual((await self.c.signals("github", datetime.now(UTC), datetime.now(UTC)))[0].title, "Review")
        registry = ToolRegistry()
        self.assertEqual(self.c.register(registry), ("read_connector",))
        ctx = SimpleNamespace(allowed_tools={"read_connector"}, events=None, hook=None)
        call = ToolCall("a", "read_connector", '{"source":"github"}')
        result = await registry.invoke(call, ctx)
        self.assertIn("Review", result.model_content)
        self.assertNotIn("browser-only", result.model_content)
        self.actor = "other"
        self.assertTrue((await registry.invoke(call, ctx)).is_error)
        await self.web.delete(base + "connections/github")
        self.assertFalse(self.c.status()["github"])
        self.assertTrue((await registry.invoke(call, ctx)).is_error)

    async def test_google_explicit_scopes_no_ungranted_access_or_arbitrary_url(self):
        await self.web.put("connections/google/client", json={"client_id": "demo", "secret": "secret"})
        result = (await self.web.post("connections/google?source=drive")).json()
        query = parse_qs(urlsplit(result["url"]).query)
        self.assertNotIn("gmail", query["scope"][0])
        self.assertIn("drive.metadata.readonly", query["scope"][0])
        self.assertNotIn("secret", result["url"])
        r = await self.web.get("http://127.0.0.1:8123/oauth/google?code=test&state=" + query["state"][0])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.c.google_sources(), ["drive"])
        r = await self.web.post("connectors/read", json={"source": "drive", "query": "report"})
        self.assertIn("report", r.text)
        self.assertNotIn("secret", r.text)
        for body in ({"source": "gmail"}, {"source": "github"}, {"source": "drive", "limit": 80},
                     {"source": "drive", "url": "https://untrusted.invalid"}):
            self.assertIn((await self.web.post("connectors/read", json=body)).status_code, (409, 422))
        self.c.desktop.update(google_sources=["tasks", "drive"])
        result = await self.web.post("connectors/read", json={"source": "tasks"})
        self.assertIn("Todo", result.text)
        self.assertNotIn("private", result.text)
        await self.web.delete("connections/google")
        self.assertFalse((await self.web.get("connectors")).json()["sources"])

    async def test_attention_prompt_is_opt_in_versioned_and_pauses_on_identity_change(self):
        from fastapi import FastAPI
        from agent_cook.server.automations import Scheduler
        from agent_cook.server.store import RunStore
        from agent_cook.server.personal import Personal
        store = RunStore(self.root)
        queue = SimpleNamespace(ready=asyncio.Event())
        Scheduler(store, queue, "chat", None)
        assistant = Personal(store, queue, "chat", self.c)
        app = FastAPI()
        assistant.mount(app)
        self.c.github = "first"
        self.c.signals = AsyncMock(return_value=[])
        web = await self.enterAsyncContext(httpx.AsyncClient(
            base_url="http://127.0.0.1/v1/", transport=httpx.ASGITransport(app=app)))
        await assistant.poll()
        self.c.signals.assert_not_awaited()
        prompt = {"text":"Only review requests", "version":0, "sources":["github"]}
        saved = await web.put("personal/attention", json=prompt)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual((await web.put("personal/attention", json=prompt)).status_code, 409)
        view = (await web.get("personal")).json()
        self.assertEqual(view["rules"], [])
        self.assertEqual(view["attention"]["text"], prompt["text"])
        self.assertNotIn("first", str(view))
        with store.connection() as db:
            db.execute("UPDATE watches SET since=?", ((datetime.now(UTC)-timedelta(hours=3)).isoformat(),))
        await assistant.poll(scheduled=True)
        self.c.signals.assert_awaited_once()
        self.c.github = "second"
        await assistant.poll()
        self.c.signals.assert_awaited_once()
        self.assertTrue((await web.get("personal")).json()["watching"][0]["paused"])
        await web.put("personal/attention", json={"text": "", "sources": [], "version":1})
        self.assertEqual((await web.get("personal")).json()["watching"], [])
