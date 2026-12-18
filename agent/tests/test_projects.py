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

    async def test_goal_sequence_requires_explicit_consent_and_validated_steps(self):
        import httpx
        from agent_cook.server.app import create_app
        from agent_cook.server.store import RunStore
        from agent_cook.server.projects import advance
        from agent_cook.core.types import RunResult
        from agent_cook.events.journal import RunEvents
        import asyncio
        from types import SimpleNamespace
        async def complete(system,user):
            return '{"steps":[{"title":"one"},{"title":"two"},{"title":"three"}]}'
        with TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),token="secret",execute=None,chat_default="m",memory_complete=complete)
            store=RunStore(Path(tmp))
            store.extension_manager=None
            queue=SimpleNamespace(ready=asyncio.Event())
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test/v1/",
                                    headers={"Authorization":"Bearer secret"}) as c:
                project=(await c.post("projects",json={"name":"Demo"})).json()["id"]
                goal=(await c.post("goals",json={"text":"Ship","project_id":project})).json()["id"]
                url=f"projects/{project}/goals/{goal}"
                plan=(await c.post(url+"/plan")).json()
                self.assertEqual(len(plan["steps"]),3)
                self.assertIsNone(store.claim())
                self.assertEqual((await c.post(url+"/adopt?execute=true",json=plan)).status_code,200)
                first=store.claim()
                self.assertTrue(first.planning)
                self.assertIsNone(store.claim())
                RunEvents(store.append,run_id=first.id).emit("team.updated",steps=[{"status":"done"}],verified="ok")
                from agent_cook.protocol.artifacts import ArtifactRef
                from agent_cook.server.sessions import restore
                from agent_cook.events.control import RunControl
                path=first.id+"-artifacts/submission/notes.txt"
                file=store.artifacts/path
                file.parent.mkdir(parents=True)
                file.write_bytes(b"source")
                ref=ArtifactRef("notes",path,"text/plain")
                store.finish(first.id,"succeeded",result=RunResult(first.id,"first result",(ref,)))
                advance(store,queue,["m"],None)
                second=store.claim()
                self.assertIn("two",second.task)
                files=restore(store,second,RunControl())
                self.assertEqual(files,{"goal-results/"+first.id+"/notes.txt":b"source"})
                store.finish(second.id,"failed")
                advance(store,queue,["m"],None)
                self.assertIsNone(store.claim())
                home=(await c.get(f"projects/{project}/home")).json()
                self.assertEqual(home["sequences"],[])
                third=next(t for t in home["tasks"] if t["title"]=="three")
                await c.post(f"projects/{project}/tasks/{third['id']}/start?planning=true")
                self.assertEqual(restore(store,store.claim(),RunControl()),{})
                self.assertEqual({t["status"] for t in home["tasks"]},{"review","blocked","todo"})

    async def test_project_to_worker_to_verified_download(self):
        import asyncio
        import json
        from contextlib import asynccontextmanager

        import httpx

        from agent_cook.core.run import run_agent
        from agent_cook.core.types import AgentSpec
        from agent_cook.model.client import ModelTurn
        from agent_cook.server.app import create_app
        from agent_cook.state.session import Message
        from agent_cook.tools.artifacts import ArtifactExporter
        from agent_cook.tools.spec import ToolCall
        from agent_cook.tools.workspace import workspace_tools

        class Box(dict):
            async def request(self, operation, args):
                if operation != "write_file":
                    raise ValueError(operation)
                self[args["path"]] = args["content"].encode()
                return {"written": True}

            async def get_file(self, name):
                return self[name]

            async def put_file(self, name, data):
                self[name] = data

        class Factory:
            @asynccontextmanager
            async def open(self, run_id):
                yield Box()

        def invoke(n, tool, **arguments):
            call = ToolCall(str(n), tool, json.dumps(arguments))
            return ModelTurn(Message("assistant", None, (call,)), "tool_calls")

        class Model:
            async def next_turn(self, *, messages, **kwargs):
                n = 1 + sum(m.role == "assistant" for m in messages)
                if "isolated worker" in messages[0].content:
                    if n == 1:
                        return invoke(n, "write_file", path="report.md", content="checked")
                elif n == 1:
                    return invoke(n, "team", action="plan", steps=[
                        dict(id="draft", owner="worker", task="Draft report", outputs=["report.md"])
                    ])
                elif n == 2:
                    return invoke(n, "team", action="wait")
                elif n == 3:
                    return invoke(n, "submit_results", paths=["team-results/draft/1/report.md"])
                elif n == 4:
                    return invoke(n, "team", action="verify", text="Report submitted")
                return ModelTurn(Message("assistant", "finished"), "stop")

        async def execute(job, files, events, directory):
            tools, names = workspace_tools(ArtifactExporter(directory))
            return await run_agent(
                AgentSpec(job.model, planning=job.planning, tool_names=names, max_model_turns=7),
                job.task, model=Model(), sandbox_factory=Factory(), input_files=files, tools=tools,
                events=events, session=events.control.history,
            )

        with TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), token="t", execute=execute, chat_default="m", workspace=True)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test/v1/",
                headers={"Authorization": "Bearer t"},
            ) as client:
                pid = (await client.post("projects", json={"name": "Test"})).json()["id"]
                base = f"projects/{pid}"
                card = (await client.post(base+"/tasks", json={"title": "Write a report"})).json()["id"]
                started = (await client.post(f"{base}/tasks/{card}/start?planning=true")).json()
                run = started["run_id"]
                stream = await asyncio.wait_for(client.get(f"runs/{run}/events"), 6)
                events = [json.loads(s[6:]) for s in stream.text.splitlines() if s.startswith("data: ")]
                self.assertEqual(events[-1]["type"], "run.completed", stream.text[-1500:])
                boards = [e["data"] for e in events if e["type"] == "team.updated"]
                self.assertEqual(boards[-1]["verified"], "Report submitted")
                history = (await client.get("sessions/"+started["session_id"])).json()[0]
                self.assertTrue(history["planning"])
                artifact, = history["artifacts"]
                data = await client.get(f"runs/{run}/artifacts/"+artifact["id"])
                self.assertEqual(data.content, b"checked")
                self.assertEqual((await client.get(base+"/home")).json()["tasks"][0]["status"], "review")
