import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory


@unittest.skipUnless(find_spec("fastapi"), "Requires server")
class ProjectTests(unittest.IsolatedAsyncioTestCase):
    async def test_board(self):
        import asyncio
        import httpx
        from agent_cook.server.app import create_app
        from agent_cook.core.types import RunResult

        seen = []
        gate = asyncio.Event()
        async def execute(job, files, events, directory):
            seen.append((files, job.model))
            await gate.wait()
            return RunResult(job.id, "ok")

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "project"
            directory.mkdir()
            (directory / "code.txt").write_text("original")
            (directory / ".env").write_text("password")
            for local in (False, True):
                app = create_app(root / str(local), token="t", execute=execute, chat_default="a",
                                 chat_choices=("b",), workspace=True, local_workspace=root if local else None)
                async with app.router.lifespan_context(app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://svc/v1/",
                    headers={"Authorization":"Bearer t"},
                ) as c:
                    pid = (await c.post("projects",json={"name":"test"})).json()["id"]
                    base = "projects/"+pid+"/"
                    cfg = dict(directory=str(directory), paths=["code.txt"], model="b")
                    resp = await c.put(base+"config",json=cfg)
                    if not local:
                        self.assertEqual(resp.status_code,403)
                        continue
                    self.assertEqual(resp.status_code,200,resp.text)
                    self.assertEqual((await c.post(base+"browse",json=cfg)).json(),["code.txt"])
                    for name in [".env","../escape"]:
                        self.assertEqual((await c.put(base+"config",json={**cfg,"paths":[name]})).status_code,422)
                    tid = (await c.post(base+"tasks",json={"title":"try"})).json()["id"]
                    start = base+"tasks/"+tid+"/start"
                    run = (await c.post(start)).json()["run_id"]
                    self.assertEqual((await c.post(start)).status_code,409)
                    gate.set()
                    await asyncio.wait_for(c.get("runs/"+run+"/events"),3)
                    self.assertEqual(seen,[({"project/code.txt":b"original"},"b")])
                    self.assertEqual((await c.get(base+"home")).json()["tasks"][0]["status"],"review")
                    await c.patch("projects/"+pid,json={"archived":True})
                    self.assertEqual((await c.post(start)).status_code,404)
