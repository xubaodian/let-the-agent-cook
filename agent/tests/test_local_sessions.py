import asyncio
import unittest
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_cook.core.types import RunResult
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.state.local import LocalSession, LocalSessions
from agent_cook.state.session import Session, Message


@unittest.skipUnless(find_spec("fastapi") and find_spec("httpx"), "Install the server extras.")
class LocalBridgeTest(unittest.IsolatedAsyncioTestCase):
    async def test_shared_history_and_exports_are_local_only(self):
        from httpx import ASGITransport, AsyncClient
        from agent_cook.server.app import create_app

        seen = []

        async def execute(job, inputs, events, artifacts):
            messages = events.control.history.messages
            seen.append((list(messages), inputs))
            messages.extend([Message("user", job.task), Message("assistant", "New")])
            (artifacts / "batch").mkdir(parents=True)
            (artifacts / "batch/result.txt").write_bytes(b"new")
            return RunResult(job.id, "New", (
                ArtifactRef("output", f"{artifacts.name}/batch/result.txt", "text/plain"),
            ))

        with TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "Agent Cook"
            cli = LocalSessions.for_directory(workspace, root)
            original = cli.save(LocalSession(history=Session([Message("user","Test"), Message("assistant","Hello")]),
                                             model="fixture", results={"result.txt": b"cli"}))
            for local in (False, True):
                app = create_app(root / str(local), token="test", execute=execute, chat_default="fixture",
                                 workspace=True, local_workspace=workspace if local else None)
                async with app.router.lifespan_context(app), AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test/v1/",
                    headers={"Authorization": "Bearer test"},
                ) as client:
                    listing = (await client.get("sessions")).json()
                    if not local:
                        self.assertEqual(listing, [])
                        continue
                    self.assertEqual(listing[0]["id"], original.id)
                    row, = (await client.get("sessions/"+original.id)).json()
                    self.assertEqual(row["text"], "Hello")
                    asset = row["artifacts"][0]
                    self.assertEqual((await client.get(f"runs/{row['run_id']}/artifacts/{asset['id']}")).content,b"cli")
                    other = (await client.post("sessions", json={"name":"Desktop"})).json()["id"]
                    for key in (original.id, other):
                        job = (await client.post("runs", json={"task":"Continue", "session_id":key})).json()
                        for _ in range(100):
                            status = (await client.get("runs/"+job["run_id"])).json()
                            if status["status"] not in ("running","queued"):
                                break
                            await asyncio.sleep(.02)
                        self.assertEqual(status["status"], "succeeded", status)
                        saved = LocalSessions.resume_store(workspace, root / "another", key).load(key)
                        self.assertEqual(saved.results["result.txt"], b"new")
                        self.assertEqual(saved.history.messages[-1].content, "New")
                    self.assertEqual(seen[0], (original.history.messages, original.results))
                    self.assertEqual(seen[1], ([], {}))
                    self.assertEqual(cli.load(None).id, original.id)
                    with self.assertRaisesRegex(ValueError, "changed"):
                        cli.save(original)
                    saved = cli.load(original.id)
                    saved.history.messages.extend([Message("user","Again"),Message("assistant","Updated")])
                    cli.save(replace(saved, results={"result.txt":b"more"}))
                    for _ in range(2):
                        rows = (await client.get("sessions/"+original.id)).json()
                        self.assertEqual([r["text"] for r in rows], ["Hello","New","Updated"])
