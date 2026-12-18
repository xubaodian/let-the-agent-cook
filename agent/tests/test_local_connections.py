import os
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import httpx


@unittest.skipUnless(find_spec("fastapi"), "Requires the server extra")
class LocalConnectionsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.vault = Mock()
        self.saved = {}
        self.vault.set_password.side_effect = lambda svc, k, v: self.saved.update({k: v})
        self.vault.get_password.side_effect = lambda svc, k: self.saved.get(k)
        self.vault.delete_password.side_effect = lambda svc, k: self.saved.pop(k)
        self.enterContext(patch("agent_cook.server.desktop_connections._keyring", return_value=self.vault))

    async def client(self, desktop=True):
        from fastapi import FastAPI
        from agent_cook.server.connectors import Connectors

        def respond(request):
            if request.url.host == "api.github.com":
                self.assertEqual(request.headers["authorization"], "Bearer test-token")
                return httpx.Response(200, json=[])
            self.assertIn(b"code_verifier", request.content)
            return httpx.Response(200, json={"refresh_token": "fixture-grant"})

        app = FastAPI()
        Connectors(self.root, httpx.MockTransport(respond), desktop=desktop).mount(app)
        return await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:42315",
        ))

    async def test_desktop_authorization_normalizes_host_and_keeps_secrets_out_of_responses(self):
        web = await self.client()
        path = "/v1/connections/google"
        r = await web.put(path + "/client", json={"client_id": "fixture", "secret": "private"})
        self.assertTrue(r.json()["oauth"])
        self.assertNotIn("private", r.text)
        url = (await web.post(path, headers={"Host": "evil.invalid"})).json()["url"]
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["redirect_uri"], ["http://127.0.0.1:42315/oauth/google"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        callback = "/oauth/google?state=" + query["state"][0] + "&code=ok"
        self.assertEqual((await web.get(callback)).status_code, 200)
        self.assertEqual((await web.get(callback)).status_code, 400)
        self.assertFalse((self.root / "google.refresh").exists())
        restarted = await self.client()
        self.assertTrue((await restarted.get("/v1/connections")).json()["google"])
        self.assertFalse((await restarted.delete(path)).json()["google"])
        self.assertFalse(self.saved)

    async def test_github_is_desktop_only_and_env_has_precedence(self):
        path = "/v1/connections/github"
        remote = await self.client(False)
        self.assertEqual((await remote.put(path, json={})).status_code, 404)
        local = await self.client()
        reply = await local.put(path, json={"token": "test-token"})
        self.assertTrue(reply.json()["github"])
        self.assertNotIn("test-token", reply.text)
        self.assertFalse((await local.delete(path)).json()["github"])
        self.vault.set_password.side_effect = RuntimeError
        self.assertTrue((await local.put(path, json={"token": "test-token"})).json()["temporary"])
        self.assertFalse((await (await self.client()).get("/v1/connections")).json()["github"])
        os.environ["AGENT_COOK_GITHUB_TOKEN"] = "external"
        self.assertEqual((await (await self.client()).delete(path)).status_code, 404)
