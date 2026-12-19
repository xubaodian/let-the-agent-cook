import base64
import io
import json
import os
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import httpx

from agent_cook.core.types import RunResult
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.publishing.bundle import Bundle
from agent_cook.publishing.prepare import prepare
from agent_cook.publishing.providers import gallery
from agent_cook.publishing.service import Publisher, Target
from agent_cook.sandbox.interface import CommandResult
from agent_cook.server.store import Job, RunStore
from agent_cook.tools.publish import register_publish_tool
from agent_cook.tools.registry import ToolRegistry
from agent_cook.tools.spec import ToolCall, ToolContext

COVER = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")
TARGET = Target("a" * 32, "cloud-key", "owner/site", "publish-key")


def example(page=b"<h1>Demo</h1>", **files):
    return Bundle("demo", "Demo", "Play", "game", {"index.html": page, **files}, COVER)


class Publications(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_static_package_validation(self):
        self.assertEqual(Bundle.decode(example().encode()), example())
        for file in ("../secret.js", ".env", "_worker.js", "server.py", "functions/a.js", ".git/data.js", "app.map"):
            with self.subTest(file=file), self.assertRaises(ValueError):
                example(**{file: b"x"})
        for body in (b'<script src="missing.js"></script>', b'api_key="sensitivevalue"', b''):
            with self.assertRaises(ValueError):
                example(body)
        stream = io.BytesIO(example().encode())
        with ZipFile(stream, "a") as z:
            z.writestr("site/Index.html", "duplicate")
        with self.assertRaises(ValueError):
            Bundle.decode(stream.getvalue())
        slides = Bundle("demo", "Demo", "Play", "slides", {"index.html": b"<!--download-->"}, COVER, b"PK\x03\x04")
        self.assertNotIn("slides.pptx", slides.assets(False))
        self.assertIn(b"download", slides.assets(True)["index.html"])
        self.assertNotEqual(slides.revision(True), slides.revision(False))

    async def test_model_only_creates_an_explicit_local_draft(self):
        sandbox = AsyncMock()
        sandbox.get_file.side_effect = {"out/game.html": b'<script src="js/app.js"></script>',
                                       "out/js/app.js": b"alert(1)", "screen.png": COVER}.__getitem__
        registry = ToolRegistry()
        name = register_publish_tool(registry)
        ctx = ToolContext("run", frozenset({name}), AsyncMock(return_value=sandbox))
        args = dict(entry="out/game.html", kind="game", slug="demo", title="Demo", summary="Play",
                    assets=["out/js/app.js"], cover="screen.png")
        result = await registry.invoke(ToolCall("1", name, json.dumps(args)), ctx)
        self.assertFalse(result.is_error, result.model_content)
        path, data = sandbox.put_file.await_args.args
        self.assertEqual(path, "demo.publish.zip")
        self.assertEqual(set(Bundle.decode(data).files), {"index.html", "js/app.js"})
        args["token"] = "not-accepted"
        self.assertTrue((await registry.invoke(ToolCall("2", name, json.dumps(args)), ctx)).is_error)

    async def test_render_slides_and_omit_the_source_from_history(self):
        box = AsyncMock()
        data = b"PK\x03\x04private deck source"
        box.exec.side_effect = [CommandResult(0, "pdf", ""), CommandResult(0, "2", "")]
        box.get_file.side_effect = [data, b"\xff\xd8\xffslide one", b"\xff\xd8\xffslide two"]
        slides = await prepare(box, entry="result.pptx", slug="deck", title="Deck", summary="Two slides",
                               kind="slides", include_original=True)
        self.assertEqual(slides.cover, slides.files["0.jpg"])
        self.assertIn(b"count=2", slides.files["index.html"])
        self.assertEqual(slides.assets(True)["slides.pptx"], data)
        service = Publisher(self.root)
        with patch("agent_cook.publishing.providers.deploy", return_value="https://deck.example.workers.dev/") as deploy, \
             patch("agent_cook.publishing.providers.verify", return_value=True):
            result = await service.publish(TARGET, slides)
        self.assertEqual(set(deploy.await_args.args[-1]), {"index.html", "0.jpg", "1.jpg"})
        restored, original = service.restore(TARGET.account, "deck", result["revision"])
        self.assertFalse(original)
        self.assertIsNone(restored.original)

    async def test_html_preview_rejects_runtime_errors(self):
        box = AsyncMock()
        box.get_file.return_value = b"<html></html>"
        box.request.return_value = {"page_errors": ["Failed to run"]}
        with self.assertRaisesRegex(ValueError, "脚本错误"):
            await prepare(box, entry="demo.html", slug="demo", title="Demo", summary="Play", kind="website")

    async def test_gallery_distinguishes_merged_from_live_and_only_removes_the_listing(self):
        work = example()
        revision = work.revision(False)
        url = "https://demo.owner.workers.dev/"
        live = False
        changes = []

        def provider(req):
            path = req.url.path
            if req.url.host == "owner.github.io":
                self.assertEqual(path, "/site/works/demo/")
                self.assertNotIn("authorization", req.headers)
                return httpx.Response(200, text=f'<article data-revision="{revision if live else "old"}">')
            self.assertEqual(req.url.host, "api.github.com")
            if path.endswith("/site"):
                return httpx.Response(200, json={"default_branch": "main"})
            if path.endswith("/commits/main"):
                return httpx.Response(200, json={"sha": "base", "commit": {"tree": {"sha": "tree"}}})
            if "/contents/" in path:
                info = json.dumps({"launchUrl": url, "revision": revision, "cover": "covers/demo.png"})
                return httpx.Response(200, json={"content": base64.b64encode(info.encode()).decode()})
            if "/git/ref/" in path:
                return httpx.Response(404)
            if path.endswith("/trees"):
                changes.extend(json.loads(req.content)["tree"])
            if path.endswith("/pulls"):
                return httpx.Response(200, json=[] if req.method == "GET" else
                                      {"html_url": "https://github.com/owner/site/pull/2"})
            return httpx.Response(201, json={"sha": "new"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            args = (client, TARGET.repo, TARGET.github, work, url, revision)
            self.assertEqual((await gallery(*args))["status"], "merged")
            live = True
            self.assertEqual((await gallery(*args))["status"], "listed")
            self.assertEqual((await gallery(*args, remove=True))["status"], "pending")
            self.assertEqual({item["path"] for item in changes},
                             {"site/src/content/works/demo.json", "site/public/covers/demo.png"})
            self.assertTrue(all(item["sha"] is None for item in changes))

    async def test_static_upload_retry_pr_and_rollback(self):
        puts, tree = [], []
        online = b"<h1>Demo</h1>"

        def provider(req):
            p = req.url.path
            if req.url.host == "api.github.com":
                self.assertEqual(req.headers["authorization"], "Bearer publish-key")
                if p.endswith("/site"):
                    return httpx.Response(200, json={"default_branch": "main"})
                if p.endswith("/commits/main"):
                    return httpx.Response(200, json={"sha": "base", "commit": {"tree": {"sha": "tree"}}})
                if "/contents/" in p or "/git/ref/" in p:
                    return httpx.Response(404)
                if p.endswith("/pulls"):
                    return httpx.Response(200, json=[] if req.method == "GET" else
                                          {"html_url": "https://github.com/owner/site/pull/1"})
                if p.endswith("/trees"):
                    tree.extend(json.loads(req.content)["tree"])
                return httpx.Response(201, json={"sha": "new"})
            if req.url.host.endswith(".workers.dev"):
                self.assertNotIn("authorization", req.headers)
                return httpx.Response(200, content=online)
            self.assertEqual(req.url.host, "api.cloudflare.com")
            result = {}
            if p.endswith("/assets/upload"):
                self.assertEqual(req.headers["authorization"], "Bearer upload-ticket")
                self.assertIn(base64.b64encode(online), req.content)
                result = {"jwt": "complete"}
            else:
                self.assertEqual(req.headers["authorization"], "Bearer cloud-key")
                if p.endswith("/workers/subdomain"):
                    result = {"subdomain": "owner"}
                if p.endswith("/assets-upload-session"):
                    manifest = json.loads(req.content)["manifest"]
                    self.assertEqual(set(manifest), {"/index.html"})
                    key = manifest["/index.html"]["hash"]
                    self.assertEqual(len(key), 32)
                    result = {"jwt": "upload-ticket", "buckets": [[key]]}
                if req.method == "PUT":
                    self.assertIn(b"complete", req.content)
                    self.assertNotIn(b"main_module", req.content)
                    puts.append(p)
            return httpx.Response(200, json={"success": True, "result": result})

        service = Publisher(self.root, httpx.MockTransport(provider))
        with patch("agent_cook.publishing.providers.gallery", side_effect=httpx.ConnectError("offline")):
            first = await service.publish(TARGET, example(), listing=True)
        self.assertEqual(first["status"], "listing_failed")
        rev = first["revision"]
        again = await service.publish(TARGET, example(), expected=rev, listing=True)
        self.assertEqual(again["status"], "pending")
        self.assertEqual(len(puts), 1)
        self.assertEqual({f["path"] for f in tree}, {"site/public/covers/demo.png", "site/src/content/works/demo.json"})
        prior, _ = service.restore(TARGET.account, "demo", rev)
        online = b"game 2"
        updated = await service.publish(TARGET, example(online), expected=rev)
        with self.assertRaises(ValueError):
            await service.publish(TARGET, prior, expected=rev)
        online = prior.files["index.html"]
        restored = await service.publish(TARGET, prior, expected=updated["revision"])
        self.assertEqual(restored["url"], first["url"])
        self.assertEqual(len(set(puts)), 1)
        self.assertEqual(len(puts), 3)

    @unittest.skipUnless(find_spec("fastapi"), "Install the server extra to test the approval endpoints.")
    async def test_authenticated_preview_cancel_frozen_approval_and_replay(self):
        from agent_cook.server.app import create_app

        store = RunStore(self.root)
        store.enqueue(Job("r", "deliver", (), "m", None), None)
        store.claim()
        path = store.artifacts / "r-artifacts" / "demo.publish.zip"
        path.parent.mkdir(parents=True)
        path.write_bytes(example().encode())
        store.finish("r", "succeeded", result=RunResult("r", "ready", (
            ArtifactRef("a", "r-artifacts/demo.publish.zip", "application/zip"),)))
        app = create_app(self.root, token="auth", execute=AsyncMock(), chat_default="demo")
        with patch.dict(os.environ, {"AGENT_COOK_PUBLISH_ACCOUNT": TARGET.account, "AGENT_COOK_PUBLISH_TOKEN": TARGET.token}), \
             patch.object(Publisher, "publish", new_callable=AsyncMock, return_value={"status":"published"}) as send:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://local/v1/publications/") as client:
                self.assertEqual((await client.get("settings")).status_code, 401)
                client.headers["Authorization"] = "Bearer auth"
                self.assertNotIn(TARGET.token, (await client.get("settings")).text)
                self.assertEqual((await client.put("settings", json={})).status_code, 405)
                for action in ("cancel", "changed", "expired", "confirm"):
                    preview = (await client.post("preview", json={"run":"r", "artifact":"a"})).json()
                    send.assert_not_awaited()
                    ticket = preview["ticket"]
                    confirm = ticket + "/confirm"
                    payload = {"revision":preview["revision"]}
                    if action == "cancel":
                        await client.delete(ticket)
                        self.assertEqual((await client.post(confirm,json=payload)).status_code,409)
                    elif action == "expired":
                        with patch("agent_cook.server.publications.monotonic", return_value=float("inf")):
                            self.assertEqual((await client.post(confirm, json=payload)).status_code, 409)
                    elif action == "changed":
                        self.assertEqual((await client.post(confirm,json={"revision":"fake"})).status_code,422)
                    else:
                        path.write_bytes(example(b"new").encode())
                        self.assertEqual((await client.post(confirm,json=payload)).status_code,200)
                        self.assertEqual(send.await_args.args[1], example())
                        self.assertEqual((await client.post(confirm,json=payload)).status_code,409)
                        send.assert_awaited_once()
