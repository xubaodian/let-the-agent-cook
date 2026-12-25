import asyncio
import base64
import hashlib
import json
import os
import ssl
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from agent_cook.cli import _api_key
from agent_cook.core.types import AgentRunError
from agent_cook.desktop import dispatch
from agent_cook.model import chatgpt_auth as auth
from agent_cook.model.direct import DirectResponses, discover_direct
from agent_cook.settings import AgentConfig
from agent_cook.state.session import Message
from agent_cook.tools.spec import ToolDefinition


class LoginTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch("agent_cook.settings.settings_directory", return_value=self.root))
        self.enterContext(patch("agent_cook.settings._keyring", side_effect=RuntimeError()))
        self.accounts = auth.Accounts(self.root)
        self.bodies = []
        self.tokens = {"access_token": "private-access", "refresh_token": "private-refresh",
                       "id_token": "private-hint", "expires_in": 3600, "scope": auth.SCOPES}
        self.identity = self.enterContext(patch.object(auth, "_identity", return_value={
            "sub": "subject", "email": "user@example.org"}))
        self.exchange = self.enterContext(patch.object(auth, "_exchange", return_value=self.tokens))

        def callback(params, client):
            self.bodies.append(params)
            return {"code": "auth-code", "client_id": client or f"issued-{len(self.bodies)}",
                    "redirect_uri": "http://127.0.0.1:12345/auth/callback"}
        self.enterContext(patch.object(auth, "_callback", side_effect=callback))

    def test_login_pkce_reconnect_logout_and_account_isolation(self):
        first = self.accounts.login()
        params = self.bodies[0]
        args = self.exchange.call_args.kwargs
        self.assertEqual(params["client_id"], auth.NEW_CLIENT)
        self.assertEqual(args["client_id"], "issued-1")
        self.assertNotIn("client_secret", args)
        digest = hashlib.sha256(args["code_verifier"].encode()).digest()
        self.assertEqual(params["code_challenge"], base64.urlsafe_b64encode(digest).decode().rstrip("="))
        self.assertEqual(self.accounts.login(first), first)
        self.assertEqual(self.bodies[1]["client_id"], "issued-1")
        self.assertNotIn("agent_name_hint", self.bodies[1])
        self.assertEqual(self.bodies[1]["ext_agent_host_id"], params["ext_agent_host_id"])
        self.assertNotEqual(self.bodies[1]["nonce"], params["nonce"])
        self.identity.return_value = {"sub": "new"}
        with self.assertRaises(auth.ChatGPTError):
            self.accounts.login(first)
        other = self.accounts.login()
        self.assertNotEqual(first, other)
        self.assertNotIn("private-", json.dumps(dispatch({"action": "status"})))
        if os.name != "nt":
            self.assertEqual(self.accounts.path.stat().st_mode & 0o777, 0o600)
        with patch.object(auth, "_revoke", return_value=False) as revoke:
            self.assertFalse(self.accounts.logout(first))
            revoke.assert_called_once_with("issued-1", "private-refresh")
        with self.assertRaises(auth.ChatGPTError):
            self.accounts.access(first)
        self.assertEqual(self.accounts.access(other), "private-access")
        self.assertFalse(self.accounts.labels()[0]["signedIn"])

    def test_identity_only_does_not_authorize_inference(self):
        self.tokens["scope"] = "openid email"
        signed = dispatch({"action": "chatgptLogin", "provider": "chatgpt"})
        self.assertIsNone(signed["sources"]["chatgpt"])
        with self.assertRaises(auth.ChatGPTError):
            self.accounts.access(signed["account"])
        self.accounts.login(signed["account"])
        self.assertEqual(self.bodies[-1]["prompt"], "consent")

    def test_rotating_refresh_is_serialized_and_invalid_grant_clears_local_tokens(self):
        self.tokens["expires_in"] = 2
        slot = self.accounts.login()
        self.exchange.reset_mock()
        self.exchange.return_value = dict(self.tokens, access_token="fresh", refresh_token="rotated", expires_in=3600)
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(list(pool.map(self.accounts.access, [slot]*3)), ["fresh"]*3)
        self.exchange.assert_called_once_with(grant_type="refresh_token", client_id="issued-1",
                                              refresh_token="private-refresh")
        self.exchange.return_value = None
        future = time.time() + 5000
        with patch.object(auth.time, "time", return_value=future), self.assertRaises(auth.ChatGPTError):
            self.accounts.access(slot)
        self.assertEqual(self.exchange.call_args.kwargs["refresh_token"], "rotated")
        self.assertNotIn("rotated", self.accounts.path.read_text())

    def test_provider_catalogs_sources_and_credentials_do_not_cross(self):
        save = dict(action="save", turns=300)
        with patch("agent_cook.desktop._openrouter"):
            dispatch(dict(save, chat="demo/chat", image="demo/image", openrouter="router-key"))
        with patch("httpx.get", return_value=httpx.Response(200, json={"data": [{"id":"gpt-test"}]})) as get:
            saved = dispatch(dict(save, provider="openai", chat="gpt-test", openai="project-key",
                                  effortChanges={"gpt-test":"high"}))
            self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer project-key")
            self.assertEqual(saved["image"], "")
            self.assertNotIn("project-key", json.dumps(saved))
            self.assertEqual(_api_key(AgentConfig.load()), "project-key")
        slot = self.accounts.login()
        with patch("httpx.get", return_value=httpx.Response(200, json={"models":[
                {"slug":"gpt-hidden","visibility":"hide"}, {"slug":"gpt-test","display_name":"GPT Test","visibility":"list"}
        ]})) as get:
            models = dispatch(dict(action="models", provider="chatgpt", account=slot))
            self.assertEqual(models["chats"], ["gpt-test"])
            self.assertEqual(models["modelLabels"], {"gpt-test":"GPT Test"})
            with self.assertRaises(ValueError):
                dispatch(dict(save, chat="gpt-hidden", account=slot, provider="chatgpt"))
            self.assertEqual(AgentConfig.load().provider, "openai")
            dispatch(dict(save, chat="gpt-test", provider="chatgpt", account=slot))
            self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer private-access")
        config = AgentConfig.load()
        self.assertNotIn("private-", config.path.read_text())
        self.assertIsInstance(_api_key(config), auth.ChatGPTSession)
        self.assertFalse(config.catalog().chat_efforts)
        self.assertEqual(config.select("openai").catalog().chat_efforts, {"gpt-test":"high"})
        self.assertEqual(config.select("openrouter").catalog().image.default, "demo/image")
        self.assertEqual(config.select("openrouter").catalog().chat.default, "demo/chat")
        self.assertEqual(_api_key(config.select("openrouter")), "router-key")
        with self.assertRaises(ValueError):
            dispatch(dict(save, provider="openai", chat="demo/chat", openrouter="wrong-route"))


class VerificationTest(unittest.TestCase):
    def test_verify_id_token_signature_nonce_and_audience(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = jwt.encode(dict(iss=auth.ISSUER, sub="me", aud="client", nonce="nonce", iat=int(time.time()),
                                exp=int(time.time())+600), key, algorithm="RS256", headers={"kid":"kid"})
        with patch.object(jwt.PyJWKClient, "get_signing_key_from_jwt",
                          return_value=SimpleNamespace(key=key.public_key())):
            self.assertEqual(auth._identity(token, "client", "nonce")["sub"], "me")
            for client, nonce in [("other", "nonce"), ("client", "wrong")]:
                with self.assertRaises(auth.ChatGPTError):
                    auth._identity(token, client, nonce)

    def test_dynamic_login_real_jwks_retry_and_signature(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        jwk.update(kid="current", use="sig", alg="RS256")
        with patch.object(httpx, "get", return_value=httpx.Response(200, json={"keys":[jwk]})):
            self.assertTrue(dispatch({"action":"checkPublicKeys"})["rs256"])
        nonce = []
        def callback(params, client):
            nonce.append(params["nonce"])
            return dict(client_id="issued", code="private-code", redirect_uri="http://127.0.0.1:9876/auth/callback")
        def post(url, data, **kwargs):
            self.assertEqual(data["client_id"], "issued")
            token = jwt.encode(dict(iss=auth.ISSUER, sub="me", aud="issued", nonce=nonce[0],
                                    iat=int(time.time())+12, exp=int(time.time())+600), key,
                               algorithm="RS256", headers={"kid":"current"})
            return httpx.Response(200, json=dict(id_token=token, scope=auth.SCOPES, expires_in=600,
                                                access_token="private-access", refresh_token="private-refresh"))
        accounts = auth.Accounts(Path(self.enterContext(TemporaryDirectory())))
        with patch.object(auth, "_callback", callback), patch.object(httpx, "post", post), patch.object(
            httpx, "get", side_effect=[httpx.Response(503), httpx.Response(200,json={"keys":[jwk]})]
        ) as get, patch.object(auth.time, "sleep"):
            accounts.login()
            self.assertTrue(accounts.labels()[0]["connected"])
            self.assertEqual(get.call_count, 2)
            get.assert_called_with(auth.ISSUER + "/.well-known/jwks.json", timeout=10, follow_redirects=False)

    def test_jwks_failure_is_actionable_and_never_carries_credentials(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = jwt.encode(dict(sub="private"), key, algorithm="RS256", headers={"kid":"private"})
        for failure, reason in [(ssl.SSLCertVerificationError("private"), "KEY_TLS"),
                                (httpx.ReadTimeout("private"), "KEY_NETWORK"),
                                (httpx.Response(403, text="private"), "HTTP 403")]:
            with patch.object(httpx, "get", side_effect=[failure, failure]), patch.object(auth.time, "sleep"):
                with self.assertRaisesRegex(auth.ChatGPTError, reason) as caught:
                    auth._identity(token, "private", "private")
                self.assertNotIn("private", str(caught.exception))

    def test_loopback_validates_state_and_client_and_catches_denial(self):
        import threading
        from http.client import HTTPConnection
        replies = []

        def visit(url):
            query = parse_qs(urlsplit(url).query)
            callback = urlsplit(query["redirect_uri"][0])
            def send():
                for params in ["state=wrong&code=x", good]:
                    client = HTTPConnection(callback.hostname, callback.port, timeout=4)
                    client.request("GET", callback.path+"?"+params)
                    reply = client.getresponse()
                    replies.append(reply.status)
                    reply.read()
                    client.close()
            self.thread = threading.Thread(target=send)
            self.thread.start()
            return True

        with patch.object(auth.webbrowser, "open", side_effect=visit):
            for good in ["state=ok&code=x&client_id=other", "state=ok&error=access_denied"]:
                with self.assertRaises(auth.ChatGPTError):
                    auth._callback({"state": "ok"}, "saved-client", timeout=5)
                self.thread.join()
        self.assertEqual(replies, [400,200,400,200])

    def test_model_errors_dont_leak_key_or_response(self):
        with patch("httpx.get", return_value=httpx.Response(401, text="private-credential")):
            with self.assertRaisesRegex(ValueError, "401") as raised:
                discover_direct("openai", "private-credential")
            self.assertNotIn("private", str(raised.exception))


def sse(*payloads):
    data = "".join("data: "+json.dumps(event)+"\n\n" for event in payloads)
    return httpx.Response(200, text=data, headers={"content-type":"text/event-stream"})


def completed(output):
    return {"type":"response.completed", "response":{"status":"completed", "output":output}}


class DirectTest(unittest.IsolatedAsyncioTestCase):
    async def test_stream_and_tool_replay_for_both_billing_paths(self):
        for plan in (False, True):
            seen, chunks = [], []
            def respond(req):
                self.assertEqual(str(req.url), "https://api.openai.com/v1/responses")
                self.assertEqual(req.headers["Authorization"], "Bearer "+("sub" if plan else "project"))
                body = json.loads(req.content)
                seen.append(body)
                if len(seen)==1:
                    return sse(completed([{"type":"reasoning","encrypted_content":"opaque","summary":[]},
                                          {"type":"function_call","name":"read","arguments":"{}","call_id":"call1"}]))
                return sse({"type":"response.output_text.delta","delta":"ok"},
                           completed([{"type":"message","content":[{"type":"output_text","text":"ok"}]}]))
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
                credential = auth.ChatGPTSession(Path("."), "a") if plan else "project"
                adapter = DirectResponses(http, credential, {"gpt-test":"high"})
                history = [Message("system","policy"),Message("user","hello")]
                with patch.object(auth.ChatGPTSession, "access", return_value="sub"):
                    tool = ToolDefinition("read","Read a file",{"type":"object","properties":{}})
                    response = await adapter.next_turn(model="gpt-test",messages=history,tools=[tool])
                    self.assertEqual(response.message.tool_calls[0].name, "read")
                    history.extend([response.message, Message("tool","data",tool_call_id="call1")])
                    result = await adapter.next_turn(model="gpt-test",messages=history,tools=[],on_text=chunks.append)
                self.assertTrue(seen[0]["stream"])
                self.assertFalse(seen[0]["store"])
                self.assertNotIn("provider", seen[0])
                self.assertEqual(seen[0]["reasoning"], {"effort":"high"})
                self.assertEqual(seen[0]["input"][0]["role"], "developer")
                self.assertEqual(seen[0]["tools"][0]["type"], "namespace" if plan else "function")
                self.assertEqual(seen[1]["input"][-1]["call_id"], "call1")
                self.assertEqual(seen[1]["input"][2]["encrypted_content"], "opaque")
                self.assertEqual(chunks, ["ok"])
                self.assertEqual(result.message.content, "ok")

    async def test_no_paid_fallback_after_plan_limit_or_incomplete_stream(self):
        attempts = []
        def respond(req):
            attempts.append(req.url.host)
            if len(attempts)==1:
                return sse({"type":"response.failed", "response":{"error":{
                    "code":"subscription_sharing_usage_limit_exceeded","message":"sensitive"}}})
            return sse({"type":"response.output_text.delta","delta":"not complete"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            adapter = DirectResponses(http,auth.ChatGPTSession(Path("."), "a"))
            with patch.object(auth.ChatGPTSession,"access",return_value="example"):
                for message in ["管理用量", "响应中断"]:
                    with self.assertRaisesRegex(AgentRunError,message) as raised:
                        await adapter.next_turn(model="demo", messages=[Message("user","go")], tools=[])
                    self.assertNotIn("sensitive", str(raised.exception))
        self.assertEqual(attempts, ["api.openai.com"]*2)
