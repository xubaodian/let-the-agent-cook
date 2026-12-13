import asyncio
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj

from agent_cook.core.run import run_agent
from agent_cook.core.types import AgentSpec
from agent_cook.model.client import ModelTurn
from agent_cook.model.streams import chat_response, responses_response
from agent_cook.state.session import Message


class Stream:
    def __init__(self, *events):
        self.items = events

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True

    async def __aiter__(self):
        for item in self.items:
            yield item


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_multiplexed_tool_arguments_and_usage(self):
        def chunk(i, arg, end=None):
            call = Obj(index=i, type="function", id=str(i) if not end else None,
                       function=Obj(name="weather" if not end else None, arguments=arg))
            delta = Obj(content="hi" if i else "", tool_calls=[call])
            return Obj(choices=[Obj(index=0, finish_reason=end, delta=delta)])
        parts = []
        result = await chat_response(Stream(
            chunk(1, "{}"), chunk(0, '{"city":"杭'), chunk(0, '州"}', "tool_calls"),
            Obj(choices=[], usage=Obj(prompt_tokens=9)),
        ), parts.append)
        calls = result.choices[0].message.tool_calls
        self.assertEqual([c.function.arguments for c in calls], ['{"city":"杭州"}', "{}"])
        self.assertEqual(result.usage.prompt_tokens, 9)
        self.assertEqual(parts, ["hi"])
        with self.assertRaises(ValueError):
            await chat_response(Stream(chunk(0, "{")), parts.append)

    async def test_responses_stream(self):
        parts = []
        stream = Stream(Obj(type="response.output_text.delta", delta="One"),
                        Obj(type="response.completed", response="Done"))
        self.assertEqual(await responses_response(stream, parts.append), "Done")
        self.assertEqual(parts, ["One"])
        self.assertTrue(stream.closed)


@unittest.skipUnless(find_spec("fastapi"), "Requires the server extra")
class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_turns_steering_and_reopen(self):
        import httpx
        from agent_cook.server.app import create_app

        seen = []
        waiting, ready = asyncio.Event(), asyncio.Event()

        class Model:
            async def next_turn(self, messages, on_text, **kwargs):
                seen.append([m.content for m in messages])
                on_text("ok")
                waiting.set()
                await ready.wait()
                return ModelTurn(Message("assistant", "ok"), "stop")

        async def execute(job, inputs, events, directory):
            return await run_agent(AgentSpec(model=job.model), job.task, model=Model(),
                                   events=events, session=events.control.history)

        with TemporaryDirectory() as temp:
            for i in range(2):
                app = create_app(Path(temp), token="test", chat_default="m", execute=execute)
                async with app.router.lifespan_context(app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test/v1/",
                    headers={"Authorization": "Bearer test"},
                ) as c:
                    if i == 0:
                        p = (await c.post("projects", json={"name": "notes"})).json()
                        s = (await c.post("sessions", json={"name": "s", "project_id": p["id"]})).json()
                    data = {"task": str(i), "session_id": s["id"]}
                    run = (await c.post("runs", json=data)).json()["run_id"]
                    url = f"runs/{run}/"
                    if i == 0:
                        await asyncio.wait_for(waiting.wait(), 3)
                        self.assertEqual((await c.post("runs", json=data)).status_code, 409)
                        await c.post(url + "pause")
                        await c.post(url + "steer", json={"text": "correction"})
                        ready.set()
                        await asyncio.sleep(.02)
                        self.assertEqual(len(seen), 1)
                        await c.post(url + "resume")
                    stream = await asyncio.wait_for(c.get(url + "events"), 4)
                    self.assertIn("message.delta", stream.text)
                    self.assertIn("run.completed", stream.text)
                    self.assertEqual(len((await c.get("sessions/" + s["id"])).json()), i+1)
            self.assertIn("correction", seen[-1])
            self.assertIn("0", seen[-1])
