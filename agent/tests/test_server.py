import asyncio
import json
import os
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agent_cook.cli import main
from agent_cook.core.types import RunResult
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.server.store import Job, RunStore

AUTH = {"Authorization": "Bearer fixture-token"}


def event_data(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


class RunStoreTest(unittest.TestCase):
    def test_server_lease_protects_active_runs_from_a_second_owner(self):
        with TemporaryDirectory() as directory:
            store = RunStore(Path(directory))
            with store.serve():
                with self.assertRaisesRegex(RuntimeError, "active server"), store.serve():
                    self.fail("Another service acquired the lease.")
            with store.serve():
                self.assertEqual(store.recover(), ())


@unittest.skipUnless(find_spec("fastapi") and find_spec("uvicorn"), "Install the server extra.")
class ServerConfigTest(unittest.TestCase):
    def test_desktop_run_limit_respects_config_and_explicit_flag(self):
        from agent_cook.cli import _configure, _parser

        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "agent-cook.json"
            for server, flags, expected in [
                ({}, [], 0), ({"concurrency": 0}, [], 0), ({"concurrency": 1}, ["--concurrency", "0"], 0),
                ({"concurrency": 3}, ["--concurrency", "4"], 4),
            ]:
                with self.subTest(server=server, flags=flags):
                    config.write_text(json.dumps({"server": server}), encoding="utf-8")
                    args = _parser("serve").parse_args(["--local", "--port", "0", "--config", str(config), *flags])
                    _configure(args, root, "serve")
                    self.assertEqual(args.concurrency, expected)

    def test_service_uses_one_config_for_auth_models_and_its_executor(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "agent-cook.json").write_text(json.dumps({
                "api_keys": {"openrouter": "config-key", "exa": "config-exa-key"},
                "models": {"chat": {"default": "config/chat", "available": ["config/chat"]},
                           "chat_efforts": {"config/chat": "medium"}},
                "server": {"token": "config-token", "host": "localhost", "port": 9456, "data_dir": "data"},
            }), encoding="utf-8")
            with (
                patch.dict(os.environ, {}, clear=True),
                patch("agent_cook.settings.settings_directory", return_value=root),
                patch("uvicorn.run") as serve,
                patch("agent_cook.server.app.create_app") as app,
                patch("agent_cook.cli.run_task", new_callable=AsyncMock) as run,
            ):
                self.assertEqual(main(["serve", "-C", directory, "--port", "9457"]), 0)
                self.assertEqual(app.call_args.args[0], root / "data")
                options = app.call_args.kwargs
                self.assertEqual(options["token"], "config-token")
                self.assertEqual(options["chat_choices"], ("config/chat",))
                serve.assert_called_once_with(app.return_value, host="localhost", port=9457, workers=1)
                job = Job("run", "Check.", (), "config/chat", None)
                asyncio.run(options["execute"](job, {}, None, root))
                self.assertEqual(run.await_args.args[2], "config-key")
                self.assertEqual(run.await_args.kwargs["exa_api_key"], "config-exa-key")
                from dataclasses import replace
                for choice, expected in [("high", "high"), ("default", None), (None, "medium")]:
                    asyncio.run(options["execute"](replace(job, reasoning_effort=choice), {}, None, root))
                    self.assertEqual(run.await_args.kwargs["model_efforts"].get(job.model), expected)
                control = SimpleNamespace(restricted=True, instructions="", budget=1, workflow_file=None, history=None)
                asyncio.run(options["execute"](job, {}, SimpleNamespace(control=control), root))
                self.assertEqual(run.await_args.kwargs["model_efforts"], {})


@unittest.skipUnless(find_spec("fastapi") and find_spec("httpx"), "Install the server and MCP extras.")
class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def test_independent_sessions_reach_the_model_together_and_resume_progress(self):
        from httpx import ASGITransport, AsyncClient
        from agent_cook.core.run import run_agent
        from agent_cook.core.types import AgentSpec
        from agent_cook.model.client import ModelTurn
        from agent_cook.server.app import create_app
        from agent_cook.state.session import Message

        started = {task: asyncio.Event() for task in "ABCDEFGHIJKL"}
        release = {task: asyncio.Event() for task in started}

        class Model:
            async def next_turn(self, messages, on_text, **kwargs):
                task = messages[-1].content
                on_text("progress-" + task)
                started[task].set()
                await release[task].wait()
                return ModelTurn(Message("assistant", "answer-" + task), "stop")

        async def execute(job, inputs, events, artifacts):
            return await run_agent(AgentSpec(model=job.model), job.task, model=Model(),
                                   events=events, session=events.control.history)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = create_app(root, local_workspace=root / "local", token="fixture-token",
                             execute=execute, chat_default="gpt-test")
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url="http://fixture/v1/", headers=AUTH,
            ) as client:
                urls = {}
                for task in started:
                    key = (await client.post("sessions", json={"name": task})).json()["id"]
                    body = {"task": task, "session_id": key}
                    response = await client.post("runs", json=body)
                    self.assertEqual(response.status_code, 202)
                    urls[task] = "runs/" + response.json()["run_id"]
                    self.assertEqual((await client.post("runs", json=body)).status_code, 409)

                await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started.values())), 8)
                # A desktop progress read must return even while the model is blocked.
                cursors = {}
                for task, url in urls.items():
                    page = await asyncio.wait_for(client.get(url + "/events?follow=false"), 2)
                    events = event_data(page)
                    self.assertEqual([e["data"]["text"] for e in events if e["type"] == "message.delta"],
                                     ["progress-" + task])
                    cursors[task] = str(events[-1]["seq"])
                    empty = await asyncio.wait_for(client.get(url + "/events?follow=false",
                                                   headers={"Last-Event-ID": cursors[task]}), 2)
                    self.assertEqual(event_data(empty), [])

                await client.post(urls["A"] + "/cancel")
                self.assertEqual((await client.get(urls["B"])).json()["status"], "running")
                for task, gate in release.items():
                    if task != "A":
                        gate.set()
                for task, url in urls.items():
                    cursor = cursors[task]
                    replay = await asyncio.wait_for(client.get(url + "/events", headers={"Last-Event-ID": cursor}), 4)
                    tail = event_data(replay)
                    self.assertTrue(all(e["seq"] > int(cursor) for e in tail))
                    self.assertEqual(tail[-1]["type"], "run.cancelled" if task == "A" else "run.completed")
                    if task != "A":
                        self.assertEqual((await client.get(url)).json()["text"], "answer-" + task)

    async def test_explicit_server_limit_keeps_fifo_and_wakes_on_cancel(self):
        from httpx import ASGITransport, AsyncClient
        from agent_cook.server.app import create_app

        started = asyncio.Queue()

        async def execute(job, *args):
            started.put_nowait(job.task)
            await asyncio.Future()

        with TemporaryDirectory() as directory:
            app = create_app(Path(directory), token="fixture-token", execute=execute,
                             chat_default="fixture", concurrency=1)
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url="http://fixture/v1/", headers=AUTH,
            ) as client:
                runs = [(await client.post("runs", json={"task": task})).json()["run_id"] for task in "AB"]
                self.assertEqual(await asyncio.wait_for(started.get(), 3), "A")
                self.assertEqual((await client.get("runs/" + runs[1])).json()["status"], "queued")
                page = await asyncio.wait_for(client.get("runs/" + runs[1] + "/events?follow=false"), 2)
                self.assertEqual(event_data(page), [])
                await client.post("runs/" + runs[0] + "/cancel")
                self.assertEqual(await asyncio.wait_for(started.get(), 3), "B")

    async def test_disable_image_overrides_the_default_for_one_request(self):
        from httpx import ASGITransport, AsyncClient
        from agent_cook.server.app import create_app
        with TemporaryDirectory() as directory:
            app = create_app(Path(directory), token="fixture-token", execute=AsyncMock(),
                             workspace=True, chat_default="test", image_default="gpt-image-2")
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://fixture", headers=AUTH) as client:
                for data, expected in [({}, "gpt-image-2"), ({"disable_image": True}, None), ({}, "gpt-image-2")]:
                    reply = await client.post("/v1/runs", json={"task":"test", **data})
                    self.assertEqual(reply.status_code, 202, reply.text)
                    self.assertEqual(RunStore(Path(directory)).claim().image_model, expected)
                conflict = await client.post("/v1/runs", json={"task":"test", "disable_image":True, "image_model":"gpt-image-2"})
                self.assertEqual(conflict.status_code, 422)

    async def test_upload_submission_replay_and_download(self):
        from httpx import ASGITransport, AsyncClient

        from agent_cook.server.app import create_app

        executions = []

        async def execute(job, inputs, events, artifact_dir):
            executions.append(job)
            events.emit("run.started", model=job.model)
            artifact_dir.mkdir(parents=True)
            file = artifact_dir / "result.txt"
            file.write_bytes(inputs["sample.txt"])
            artifact = ArtifactRef("result", f"{artifact_dir.name}/result.txt", "text/plain")
            events.emit("run.completed", text="Delivered.")
            return RunResult(job.id, "Delivered.", (artifact,))

        with TemporaryDirectory() as directory:
            app = create_app(
                Path(directory), token="fixture-token", execute=execute, workspace=True,
                chat_default="fixture/default", chat_choices=("fixture/choice",), image_choices=("fixture/image",),
            )
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url="http://fixture",
            ) as client:
                unauthorized = await client.get("/v1/models")
                self.assertEqual(unauthorized.status_code, 401)
                traversal = await client.post("/v1/files", params={"name": "../bad"}, content=b"x", headers=AUTH)
                self.assertEqual(traversal.status_code, 422)
                upload = await client.post("/v1/files", params={"name": "sample.txt"}, content=b"sample", headers=AUTH)
                self.assertEqual(upload.status_code, 201)
                task = {"task": "Deliver this file.", "file_ids": [upload.json()["file_id"]], "model": "fixture/choice"}
                invalid = await client.post("/v1/runs", json={**task, "reasoning_effort": "unknown"}, headers=AUTH)
                self.assertEqual(invalid.status_code, 422)
                task["reasoning_effort"] = "high"
                headers = {**AUTH, "Idempotency-Key": "fixture-request"}
                submitted = await client.post("/v1/runs", json=task, headers=headers)
                self.assertEqual(submitted.status_code, 202)
                run_id = submitted.json()["run_id"]
                duplicate = await client.post("/v1/runs", json=task, headers=headers)
                self.assertEqual(duplicate.json()["run_id"], run_id)
                conflict = await client.post("/v1/runs", json={**task, "task": "Different."}, headers=headers)
                self.assertEqual(conflict.status_code, 409)
                injected = await client.post("/v1/runs", json={**task, "plugins": ["/host"]}, headers=AUTH)
                self.assertEqual(injected.status_code, 422)

                url = f"/v1/runs/{run_id}"
                streamed = await asyncio.wait_for(client.get(f"{url}/events", headers=AUTH), timeout=4)
                events = event_data(streamed)
                self.assertEqual([event["type"] for event in events], ["run.started", "run.completed"])
                self.assertEqual(events[0]["data"]["model"], "fixture/choice")
                replay = await client.get(f"{url}/events", headers={**AUTH, "Last-Event-ID": "1"})
                self.assertEqual(event_data(replay), events[1:])
                state = await client.get(url, headers=AUTH)
                self.assertEqual(state.json()["status"], "succeeded")
                artifact = await client.get(f"{url}/artifacts/result", headers=AUTH)
                self.assertEqual(artifact.content, b"sample")
                self.assertIn("attachment", artifact.headers["content-disposition"])
        self.assertEqual(len(executions), 1)
        self.assertEqual(executions[0].reasoning_effort, "high")

    async def test_restart_keeps_queued_jobs_and_cancellation_releases_the_runner(self):
        from httpx import ASGITransport, AsyncClient

        from agent_cook.server.app import create_app

        started = asyncio.Event()
        closed = asyncio.Event()

        async def execute(job, inputs, events, artifact_dir):
            events.emit("run.started", model=job.model)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = RunStore(root)
            store.enqueue(Job("old-run", "Interrupted task", (), "fixture/model", None), None)
            self.assertEqual(store.claim().id, "old-run")
            store.enqueue(Job("queued-run", "Run after restart", (), "fixture/model", None), None)
            reclaim = AsyncMock()
            app = create_app(
                root, token="fixture-token", execute=execute, chat_default="fixture/model", reclaim=reclaim,
            )
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url="http://fixture", headers=AUTH,
            ) as client:
                await asyncio.wait_for(started.wait(), timeout=4)
                recovered = await client.get("/v1/runs/old-run")
                self.assertEqual(recovered.json()["status"], "interrupted")
                reclaim.assert_awaited_once_with("old-run")
                cancelled = await client.post("/v1/runs/queued-run/cancel")
                self.assertEqual(cancelled.status_code, 202)
                await asyncio.wait_for(closed.wait(), timeout=4)
                streamed = await asyncio.wait_for(client.get("/v1/runs/queued-run/events"), timeout=4)
                self.assertEqual(event_data(streamed)[-1]["type"], "run.cancelled")
                state = await client.get("/v1/runs/queued-run")
                self.assertEqual(state.json()["status"], "cancelled")
