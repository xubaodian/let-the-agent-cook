import base64
import hashlib
import io
import json
import os
import tempfile
import unittest
from email.parser import BytesParser
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import httpx

from agent_cook.core.types import RunResult
from agent_cook.delivery import publish_results, result_snapshots
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.publishing.bundle import Bundle
from agent_cook.publishing.providers import asset_key, deploy
from agent_cook.sandbox.client import WorkerSandbox
from agent_cook.sandbox.interface import CommandResult, SandboxError
from agent_cook.sandbox.limits import MAX_RPC_BYTES, MAX_SITE_ARCHIVE, MAX_SITE_ASSET, MIB, WORKER_VERSION, TransferBudget
from agent_cook.sandbox.native.blender import blender_runtime, check_blender, find_blender
from agent_cook.sandbox.native.factory import NativeSandbox, NativeSandboxFactory
from agent_cook.sandbox.worker.__main__ import _execute
from agent_cook.server.store import Job, RunStore
from agent_cook.settings import DATA
from agent_cook.tools.artifacts import ArtifactExporter, stale_submissions
from agent_cook.tools.publish import draft
from agent_cook.tools.spec import ToolContext

COVER = b"\x89PNG\r\n\x1a\n"
INDEX = b'<script type="module" src="app.js"></script>'


class Web3D(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    async def test_optional_blender_launcher_and_probe(self):
        with patch("agent_cook.sandbox.native.blender.find_blender", return_value=None):
            with self.assertRaisesRegex(SandboxError, "blender.org"):
                blender_runtime()
        mac = Path("/Applications/Blender.app/Contents/MacOS/Blender")
        with patch("sys.platform", "darwin"), patch("agent_cook.sandbox.native.blender.find_blender", return_value=mac):
            self.assertEqual(blender_runtime(), (mac, (Path("/Applications/Blender.app"),)))

        linux = Path("/usr/bin/blender")
        with patch("sys.platform", "linux"), patch("agent_cook.sandbox.native.blender.find_blender", return_value=linux):
            self.assertEqual(blender_runtime(), (linux, (Path("/etc/alternatives"), Path("/etc/fonts"))))

        async def fake(argv, **opts):
            self.assertEqual(argv[1:6], ["--background", "--factory-startup", "--disable-autoexec",
                                         "--python-exit-code", "1"])
            self.assertEqual(argv[6], "--python")
            script = Path(argv[7])
            self.assertTrue(script.is_relative_to(opts["cwd"]))
            self.assertTrue(Path(opts["env"]["BLENDER_USER_RESOURCES"]).is_relative_to(opts["root"]))
            self.assertNotIn("OPENROUTER_API_KEY", opts["env"])
            self.assertIn("export_scene.gltf", script.read_text())
            (opts["cwd"] / "probe.glb").write_bytes(b"glTFcube")
            return CommandResult(0, "COOK_BLENDER 4.5.0\n", "")

        with patch("agent_cook.sandbox.native.factory.blender_runtime", return_value=(mac, ())), \
                patch("agent_cook.sandbox.native.factory.execute", side_effect=fake):
            self.assertEqual(await check_blender(NativeSandboxFactory()), {"ready": True, "version": "4.5.0"})
            box = NativeSandbox(self.root)
            for args in (["--python-expr", "x"], ["--python", "../bad.py"], ["--python", "x.py", "--debug"]):
                with self.assertRaises(SandboxError):
                    await box.exec(["blender", *args], cwd=".", timeout_seconds=20)

    @unittest.skipUnless(os.getenv("AGENT_COOK_TEST_NATIVE") == "1" and find_blender(), "Needs Blender and native isolation")
    async def test_real_isolated_blender(self):
        factory = NativeSandboxFactory()
        probe = await check_blender(factory)
        self.assertTrue(probe["ready"])
        self.assertTrue(probe["version"])
        async with factory.open("landing") as box:
            script = "web-3d/scripts/landing.py"
            await box.put_file(script, (DATA / "skills" / script).read_bytes())
            result = await box.exec(["blender", "--background", "--python", script], cwd=".", timeout_seconds=90)
            self.assertEqual(result.exit_code, 0, result.stderr + result.stdout)
            asset = await box.get_file("dist/assets/landing.glb")
            self.assertEqual(asset[:8], b"glTF\x02\0\0\0")
            self.assertEqual(int.from_bytes(asset[8:12], "little"), len(asset))
            self.assertEqual(asset[16:20], b"JSON")
            scene = json.loads(asset[20:20 + int.from_bytes(asset[12:16], "little")])
            self.assertEqual(len(scene["meshes"]), 19)
            self.assertEqual({v["name"] for v in scene["materials"]}, {"Limestone", "Splash line", "Mooring iron"})

    async def test_native_output_streams_beyond_both_transfer_limits_and_still_detects_edits(self):
        box = NativeSandbox(self.root)
        names = ["scene.zip", "source.zip"]
        for name in names:
            with (box.workspace.root / name).open("wb") as out:
                out.write(name.encode())
                out.truncate(17 * MIB)
        await box.put_file("readme.txt", b"ready")
        exporter = ArtifactExporter(self.root / "r-artifacts")
        with self.assertRaises(SandboxError):
            await exporter.submit(box, ["scene.zip", "missing.txt"])
        self.assertEqual(list((self.root / "r-artifacts").iterdir()), [])
        with patch.object(box, "get_file", side_effect=AssertionError("output must stream")):
            submitted = await exporter.submit(box, [*names, "readme.txt"])
            self.assertEqual(await stale_submissions(box, submitted), [])
            (box.workspace.root / "scene.zip").write_bytes(b"edited")
            self.assertEqual(await stale_submissions(box, submitted), ["scene.zip"])

        result = RunResult("r", "OK", tuple(f.artifact for f in submitted))
        dst = publish_results(self.root / "trace", result)
        for name in names:
            self.assertEqual((dst / name).stat().st_size, 17 * MIB)
            with (dst / name).open("rb") as saved:
                self.assertEqual(saved.read(len(name)), name.encode())
        omitted = set()
        self.assertEqual(result_snapshots(self.root / "trace", result, omitted=omitted), {"readme.txt": b"ready"})
        self.assertEqual(omitted, set(names))

    async def test_large_site_survives_draft_submit_delivery_and_resume(self):
        box = NativeSandbox(self.root)
        left, right = os.urandom(17*MIB), os.urandom(16*MIB)
        files = {"index.html": INDEX, "app.js": b"fetch('near.glb')", "near.glb": left, "far.ktx2": right}
        for path, data in files.items():
            await box.put_file("dist/" + path, data)
        await box.put_file("cover.png", COVER)
        args = dict(entry="dist/index.html", assets=["dist/" + n for n in files if n != "index.html"],
                    slug="river", title="River", summary="Move", kind="website", cover="cover.png")
        await draft(args, ToolContext("r", frozenset(), AsyncMock(return_value=box)))
        name = "river.publish.zip"
        exporter = ArtifactExporter(self.root / "r-artifacts")
        result = RunResult("r", "OK", await exporter.export(box, [name, "cover.png"]))
        dst = publish_results(self.root / "trace", result)
        self.assertGreater((dst / name).stat().st_size, 32*MIB)
        snapshots = result_snapshots(self.root / "trace", result)
        self.assertEqual(Bundle.decode(snapshots[name]).files, files)

    @unittest.skipUnless(os.name == "posix", "The workspace worker runs on Linux.")
    async def test_worker_keeps_each_rpc_bounded_and_commits_only_the_final_chunk(self):
        path = "scene.publish.zip"
        operations = []

        async def exchange(body, timeout):
            self.assertLessEqual(len(body), MAX_RPC_BYTES)
            answer = json.dumps({"version": WORKER_VERSION, "ok": True,
                                 "result": _execute(self.root, io.BytesIO(body))}).encode()
            self.assertLessEqual(len(answer), MAX_RPC_BYTES)
            operations.append((self.root / path).exists())
            return answer

        data = os.urandom(16*MIB+7)
        box = WorkerSandbox(exchange)
        await box.put_file(path, data)
        self.assertEqual(operations, [False, False, True])
        self.assertEqual(await box.get_file(path), data)
        self.assertEqual(len(operations), 6)
        self.assertEqual(list(self.root.iterdir()), [self.root / path])
        with self.assertRaises(SandboxError):
            await box.put_file("notes.txt", data)

    def test_bounds_and_binary_assets(self):
        budget = TransferBudget()
        self.assertTrue(budget.accept("one.publish.zip", MAX_SITE_ARCHIVE))
        self.assertFalse(budget.accept("more.publish.zip", 1))
        self.assertTrue(budget.accept("near.glb", MAX_SITE_ASSET))
        self.assertFalse(budget.accept("note.txt", 8*MIB))
        self.assertFalse(TransferBudget().accept("far.glb", MAX_SITE_ASSET+1))
        with self.assertRaisesRegex(ValueError, "25 MiB"):
            Bundle("river", "River", "View", "website",
                   {"index.html": b"hi", "scene.glb": b"x"*(MAX_SITE_ASSET+1)}, COVER)
        with self.assertRaisesRegex(ValueError, "192 MiB"):
            page = b"0"*(20*MIB)
            Bundle("river", "River", "View", "website",
                   {"index.html": b"hi", **{f"{n}.bin": page for n in range(10)}}, COVER)
        with self.assertRaises(ValueError):
            Bundle("river", "River", "View", "website", {"index.html": b"hi", "../scene.bin": b"x"}, COVER)
        corrupt = io.BytesIO()
        with ZipFile(corrupt, "w") as z:
            z.writestr("work.json", b" " * 65537)
        with self.assertRaises(ValueError):
            Bundle.decode(corrupt.getvalue())

    async def test_cloudflare_respects_buckets_and_preserves_keys(self):
        assets = {"index.html": b"start", "app.js": b"x", "a.glb": os.urandom(MIB), "b.ktx2": b"tile"}
        for name, data in assets.items():
            expected = hashlib.sha256(base64.b64encode(data) + name.split(".")[-1].encode()).hexdigest()[:32]
            self.assertEqual(asset_key(name, data), expected)
        uploads = []

        def provider(req):
            path = req.url.path
            result = {}
            if req.method == "GET":
                result = {"subdomain": "local"}
            elif path.endswith("assets-upload-session"):
                manifest = json.loads(req.content)["manifest"]
                self.assertEqual(manifest["/a.glb"]["size"], MIB)
                result = {"jwt": "session", "buckets": [[manifest["/"+k]["hash"]] for k in ("a.glb", "b.ktx2")]}
            elif path.endswith("assets/upload"):
                self.assertEqual(req.headers["Authorization"], "Bearer session")
                uploads.append(req.content)
                result = {"jwt":"complete"} if len(uploads) == 2 else {}
            elif req.method == "PUT":
                self.assertIn(b"complete", req.content)
            return httpx.Response(200, json={"success":True, "result":result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            await deploy(client, "sample", "token", "test", assets)
        self.assertEqual(len(uploads), 2)
        self.assertIn(b"model/gltf-binary", uploads[0])
        self.assertIn(b"image/ktx2", uploads[1])
        self.assertNotIn(b"model/gltf-binary", uploads[1])

    @unittest.skipUnless(find_spec("fastapi"), "Install the server extra.")
    async def test_web_preview_is_authenticated_and_only_sends_public_assets(self):
        from agent_cook.server.app import create_app

        store = RunStore(self.root)
        store.enqueue(Job("r", "deliver", (), "m", None), None)
        store.claim()
        root = store.artifacts / "r-artifacts"
        root.mkdir(parents=True)
        bundle = Bundle("scene", "Scene", "Move", "website",
                        {"index.html": INDEX, "app.js": b"fetch('a.glb')", "a.glb": b"glTF"}, COVER)
        (root / "scene.publish.zip").write_bytes(bundle.encode())
        (root / "private.txt").write_bytes(b"private")
        (root / "single.html").write_bytes(b"<button>Go</button>")
        store.finish("r", "succeeded", result=RunResult("r", "ok", tuple(
            ArtifactRef(name.split(".")[0], "r-artifacts/"+name, "application/octet-stream")
            for name in ("scene.publish.zip", "private.txt", "single.html"))))
        app = create_app(self.root, token="auth", execute=AsyncMock(), chat_default="demo")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://local/v1/runs/r/artifacts/") as c:
            self.assertEqual((await c.get("scene/web-preview")).status_code, 401)
            c.headers["Authorization"] = "Bearer auth"
            response = await c.get("scene/web-preview")
            self.assertEqual(response.status_code, 200)
            raw = ("Content-Type: " + response.headers["Content-Type"] + "\r\n\r\n").encode() + response.content
            parts = BytesParser().parsebytes(raw).get_payload()
            self.assertEqual([part.get_content_type() for part in parts], ["text/html", "text/javascript", "model/gltf-binary"])
            self.assertNotIn(b"private", raw)
            self.assertNotIn(b"work.json", raw)
            self.assertIn(b"<button>Go</button>", (await c.get("single/web-preview")).content)
            self.assertEqual((await c.get("private/web-preview")).status_code, 422)
            self.assertEqual((await c.get("missing/web-preview")).status_code, 404)
            (root / "scene.publish.zip").write_bytes(b"not a zip")
            self.assertEqual((await c.get("scene/web-preview")).status_code, 422)
