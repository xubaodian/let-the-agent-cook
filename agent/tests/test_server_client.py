import unittest
from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

from agent_cook.core.types import RunResult
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.sandbox.interface import CommandResult


@unittest.skipUnless(find_spec("fastapi"), "Install server extras")
class ClientTest(unittest.IsolatedAsyncioTestCase):
    async def test_static_client_and_authorized_office_preview(self):
        import httpx
        from agent_cook.server.app import create_app

        box = AsyncMock()
        box.exec.return_value = CommandResult(0, "", "")
        box.get_file.return_value = b"%PDF-1.7"

        class Factory:
            @asynccontextmanager
            async def open(self, key):
                yield box

        async def execute(job, files, events, root):
            target = root / "batch" / "demo.pptx"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"presentation")
            ref = ArtifactRef("deck", f"{root.name}/batch/demo.pptx", "application/octet-stream")
            return RunResult(job.id, "ok", (ref,))

        with TemporaryDirectory() as temp:
            dist = Path(temp) / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("hello")
            app = create_app(Path(temp) / "data", token="test", chat_default="m", execute=execute,
                             client_dir=dist, preview_factory=Factory(), workspace=True)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test/",
            ) as c:
                self.assertEqual((await c.get("app/")).text, "hello")
                auth = {"Authorization": "Bearer test"}
                r = await c.post("v1/runs", json={"task": "slide"}, headers=auth)
                run = "v1/runs/" + r.json()["run_id"]
                await c.get(run + "/events", headers=auth)
                url = run + "/artifacts/deck/preview"
                self.assertEqual((await c.get(url)).status_code, 401)
                self.assertEqual((await c.get(url, headers=auth)).content, b"%PDF-1.7")
                box.put_file.assert_awaited_once_with("preview.pptx", b"presentation")
                box.get_file.assert_awaited_once_with("preview.pdf")
