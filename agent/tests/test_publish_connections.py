import asyncio
import json
import os
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

import httpx

from agent_cook.server import publish_login as login


class ProviderTools(unittest.IsolatedAsyncioTestCase):
    async def test_isolated_profile_and_prompt(self):
        gh = login.Prompt()
        gh.parse("github", "! First copy your one-time code: ABCD-1234\nOpen this URL: https://example.org")
        self.assertEqual((gh.url, gh.code), ("https://github.com/login/device", "ABCD-1234"))
        cf = login.Prompt()
        cf.parse("cloudflare", "please visit:\n https://dash.cloudflare.com.bad.org/\nand enter the code: ABCD-1234")
        self.assertFalse(cf.url)
        cf.parse("cloudflare", "please visit:\n  https://dash.cloudflare.com/oauth2/device\n\nand enter the code:\n ABCD-1234")
        self.assertEqual(cf.url, "https://dash.cloudflare.com/oauth2/device?user_code=ABCD-1234")
        with patch.dict(os.environ, {"GH_TOKEN": "ignore", "CLOUDFLARE_API_TOKEN": "ignore",
                                     "NODE_OPTIONS": "ignore", "AGENT_COOK_SERVER_TOKEN": "ignore"}):
            self.assertNotIn("ignore", login.environment(Path("isolated")).values())

    async def test_github_token_pinned_to_approved_user(self):
        async def run(provider, home, args, prompt=None):
            if prompt:
                self.assertNotIn("--insecure-storage", args)
                self.assertNotIn("--git-protocol", args)
                prompt.parse("github", "First copy your one-time code: ABCD-1234")
                return "✓ Logged in as cook-user\n! You were already logged in to this account"
            self.assertEqual(args, ["auth", "token", "--hostname", "github.com", "--user", "cook-user"])
            return "opaque"

        with patch.object(login, "run", run):
            session = await login.authorize("github", prompt=login.Prompt())
            self.assertEqual(session.profile, "cook-user")
            self.assertEqual((await login.authorize("github", profile=session.profile)).token, "opaque")

    async def test_refresh_only_in_private_home(self):
        folders = []

        async def run(provider, home, args):
            folders.append(home)
            config = home / ".wrangler/config/default.toml"
            self.assertEqual(config.read_text(), "saved")
            config.write_text("rotated")
            self.assertEqual(args, ["auth", "token", "--json"])
            return json.dumps({"type": "oauth", "token": "fresh"})

        with patch.object(login, "run", run):
            session = await login.authorize("cloudflare", profile="saved")
        self.assertEqual((session.token, session.profile), ("fresh", "rotated"))
        self.assertFalse(folders[0].exists())
        self.assertNotIn("fresh", repr(session))


@unittest.skipUnless(find_spec("fastapi"), "Install the server extra")
class DesktopPublishLogin(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from fastapi import FastAPI
        from agent_cook.server.desktop_connections import DesktopConnections
        from agent_cook.server.publish_connections import Connections

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        vault = Mock()
        self.store = {}
        vault.set_password.side_effect = lambda svc, key, value: self.store.update({key: value})
        vault.get_password.side_effect = lambda svc, key: self.store.get(key)
        vault.delete_password.side_effect = lambda svc, key: self.store.pop(key)
        self.enterContext(patch("agent_cook.server.desktop_connections._keyring", return_value=vault))
        self.desktop = DesktopConnections(Path(tmp.name))
        self.tickets = {"prior": True}
        self.account = "a" * 32
        self.fail_check = False
        self.actor = "owner"
        self.calls = []

        def fake(request):
            self.calls.append(request.url.host)
            self.assertEqual(request.method, "GET")
            self.assertIn(request.headers["authorization"], ("Bearer opaque", "Bearer rotated"))
            if self.fail_check:
                return httpx.Response(401)
            if request.url.host == "api.github.com":
                repo = {"full_name": "owner/site", "permissions": {"push": True}}
                data = {"/user": {"login": self.actor}, "/user/repos": [repo, {"archived": True}],
                        "/repos/owner/site": repo}[request.url.path]
            else:
                self.assertEqual(request.url.host, "api.cloudflare.com")
                data = {"success": True, "result": [{"name": "Studio", "id": self.account}]
                        if request.url.path.endswith("/accounts") else {"subdomain": "studio"}}
            return httpx.Response(200, json=data)

        self.connections = Connections(self.desktop, self.tickets, asyncio.Lock(), httpx.MockTransport(fake))
        app = FastAPI()
        self.connections.mount(app)
        self.addCleanup(self.connections.stop)
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost/v1/publications/"))
        self.grant = self.enterContext(patch.object(login, "authorize", new_callable=AsyncMock,
                                                  return_value=login.Session("opaque", "private-grant")))

    async def start(self, provider):
        self.grant.return_value = login.Session("opaque", "owner" if provider == "github" else "private-grant")
        response = await self.client.post("oauth/" + provider)
        key = response.json()["attempt"]
        await self.connections.pending.task
        status = await self.client.get("oauth/" + key)
        self.assertNotIn("opaque", status.text)
        self.assertNotIn("private-grant", status.text)
        return key, status.json()["options"]

    async def test_both_providers_bind_refresh_replay_and_disconnect(self):
        for name, value in (("github", "owner/site"), ("cloudflare", self.account)):
            key, options = await self.start(name)
            self.assertEqual([o["id"] for o in options], [value])
            self.assertNotIn("private-grant", str(self.store))
            args = {"attempt": key, "destination": value}
            path = "connections/" + name
            self.assertEqual((await self.client.put(path, json={**args, "destination": "other"})).status_code, 422)
            result = await self.client.put(path, json=args)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertNotIn("private-grant", result.text)
            self.assertTrue(result.json()[name + "OAuth"])
            self.assertFalse(self.tickets)
            self.assertEqual((await self.client.put(path, json=args)).status_code, 409)
            self.grant.return_value = login.Session("rotated", "updated")
            self.assertEqual((await self.client.post(path + "/check")).status_code, 200)
            self.grant.return_value = login.Session("opaque", "private-grant")
        self.grant.return_value = login.Session("rotated", "new")
        target = await self.connections.resolve(self.connections.target(), True)
        self.assertEqual((target.github, target.token), ("rotated", "rotated"))
        result = (await self.client.delete("connections/github")).json()
        self.assertTrue(result["cloud"])
        self.assertFalse(result["gallery"])
        self.assertFalse((await self.client.delete("connections/cloudflare")).json()["cloud"])
        self.assertFalse(self.store)

    async def test_changed_github_identity_does_not_replace_or_publish(self):
        from fastapi import HTTPException

        key, _ = await self.start("github")
        args = {"attempt": key, "destination": "owner/site"}
        self.actor = "another"
        self.assertEqual((await self.client.put("connections/github", json=args)).status_code, 409)
        self.assertNotIn("github_grant", self.desktop.data)
        self.actor = "owner"
        self.assertEqual((await self.client.put("connections/github", json=args)).status_code, 200)
        self.actor = "another"
        with self.assertRaises(HTTPException) as failure:
            await self.connections.resolve(self.connections.target(), True)
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.desktop.data["github_grant"], "owner")

    async def test_cancel_expiry_and_failed_replacement_keep_existing_connection(self):
        path = "connections/github"
        manual = {"destination": "owner/site", "token": "opaque"}
        self.assertTrue((await self.client.put(path, json=manual)).json()["gallery"])
        key, _ = await self.start("github")
        self.assertEqual((await self.client.delete("oauth/" + key)).status_code, 200)
        self.assertEqual((await self.client.get("oauth/" + key)).status_code, 409)
        key, _ = await self.start("github")
        self.connections.stop(key)
        self.assertEqual((await self.client.get("oauth/" + key)).status_code, 409)
        self.fail_check = True
        self.assertEqual((await self.client.put(path, json=manual)).status_code, 422)
        self.assertEqual(self.desktop.data["publish_github"], "opaque")
        with patch.dict(os.environ, {"AGENT_COOK_PUBLISH_TOKEN": "managed"}):
            self.assertEqual((await self.client.post("oauth/github")).status_code, 409)
            self.assertFalse((await self.client.get("settings")).json()["editable"])
            self.assertEqual((await self.client.delete(path)).status_code, 409)
