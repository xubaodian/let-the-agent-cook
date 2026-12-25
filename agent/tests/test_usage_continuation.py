import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx
from importlib.util import find_spec
from websockets.protocol import State

from agent_cook.core.types import AgentRunError
from agent_cook.events.journal import RunEvents
from agent_cook.model.chatgpt_auth import ChatGPTSession
from agent_cook.model.direct import DirectResponses
from agent_cook.model.openrouter import token_usage
from agent_cook.server.store import Job, RunStore
from agent_cook.state.session import Message
from test_direct_providers import completed, sse


def reply(rid):
    msg = completed([{"type":"message", "content":[{"type":"output_text","text":"OK"}]}])
    msg["response"].update(id=rid, usage={"input_tokens":100, "output_tokens":20,
        "input_tokens_details":{"cached_tokens":60}, "output_tokens_details":{"reasoning_tokens":8}})
    return msg


class Continuation(unittest.IsolatedAsyncioTestCase):
    async def test_openai_stored_chain_skips_replay_and_recovers_from_expiry(self):
        seen = []
        def respond(request):
            seen.append(json.loads(request.content))
            if len(seen)==2:
                return httpx.Response(400,json={"error":{"code":"previous_response_not_found"}})
            return sse(reply("resp_demo"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            async def ask(history, key="project", store=True):
                model=DirectResponses(http,key,continuation=store,store=store)
                return await model.next_turn(model="gpt-test",messages=history,tools=[])
            start=[Message("system","policy"),Message("user","hello")]
            first=await ask(start)
            self.assertTrue(seen[0]["store"])
            self.assertEqual(first.usage["provider"],"openai")
            self.assertEqual(first.usage["total"],120)
            self.assertEqual(first.usage["reasoning"],8)
            self.assertEqual(first.usage["cached"],60)
            history=[*start,first.message,Message("user","again")]
            fallback=await ask(history)
            self.assertFalse(fallback.usage["continued"])
            self.assertEqual(seen[1]["previous_response_id"],"resp_demo")
            self.assertEqual(seen[1]["input"],[{"role":"user","content":"again"}])
            self.assertEqual(len(seen[2]["input"]),4)
            self.assertNotIn("previous_response_id",seen[2])
            self.assertTrue((await ask(history)).usage["continued"])
            await ask(history,"different-project")
            await ask([Message("system","changed"),*history[1:]])
            await ask(history,store=False)
            self.assertFalse(seen[-1]["store"])
            for body in seen[4:]:
                self.assertNotIn("previous_response_id",body)

    async def test_same_socket_only_and_tool_pairing(self):
        call=completed([{"type":"function_call","name":"read","call_id":"call1","arguments":"{}"}])
        call["response"]["id"]="resp_1"
        for plan in (True,False):
            socket=AsyncMock()
            socket.state=State.OPEN
            socket.recv.side_effect=[json.dumps(m) for m in [call,reply("resp_2"),reply("resp_3")]]
            account=ChatGPTSession(Path("."),"id") if plan else "key"
            with patch("agent_cook.model.continuation._DirectSocket",new=AsyncMock(return_value=socket)), \
                 patch.object(ChatGPTSession,"access",return_value="test"):
                model=DirectResponses(None,account,continuation=True,store=plan)
                history=[Message("user","hello")]
                first=await model.next_turn(model="test",messages=history,tools=[])
                history.extend([first.message,Message("tool","data",tool_call_id="call1")])
                second=await model.next_turn(model="test",messages=history,tools=[])
                self.assertTrue(second.usage["continued"])
                await model.next_turn(model="test",messages=[Message("user","unrelated")],tools=[])
                await model.close()
            a,b,c=[json.loads(t.args[0]) for t in socket.send.call_args_list]
            self.assertFalse(a["store"])
            self.assertNotIn("stream",a)
            self.assertEqual(b["previous_response_id"],"resp_1")
            self.assertEqual(b["input"],[{"type":"function_call_output","call_id":"call1","output":"data"}])
            self.assertNotIn("previous_response_id",c)
            socket.close.assert_awaited_once()

    async def test_handshake_failure_falls_back_before_send_only(self):
        seen = []
        def respond(request):
            seen.append(json.loads(request.content))
            return sse(reply("resp"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            model=DirectResponses(http,"key",continuation=True)
            with patch("agent_cook.model.continuation._DirectSocket",new=AsyncMock(side_effect=OSError())):
                result=await model.next_turn(model="test",messages=[Message("user","ask")],tools=[])
                self.assertEqual(result.usage["transport"],"http")
                self.assertFalse(seen[0]["store"])
            socket=AsyncMock()
            socket.recv.side_effect=OSError()
            with patch("agent_cook.model.continuation._DirectSocket",new=AsyncMock(return_value=socket)):
                with self.assertRaises(AgentRunError):
                    await DirectResponses(http,"key",continuation=True).next_turn(
                        model="test",messages=[Message("user","ask")],tools=[])
            self.assertEqual(len(seen),1)


@unittest.skipUnless(find_spec("fastapi"), "Requires server")
class Usage(unittest.TestCase):
    def test_single_owner_report_uses_only_known_denominator_and_includes_children(self):
        from fastapi import HTTPException
        from agent_cook.server.usage import totals
        store=RunStore(Path(self.enterContext(TemporaryDirectory())))
        with store.connection() as db:
            db.execute("INSERT INTO sessions(id,name,updated_at) VALUES ('s','stub','2026-01-01')")
        store.enqueue(Job("r","secret",(),"test",None,"s"),None)
        journal=RunEvents(store.append,run_id="r")
        usage=token_usage({"prompt_tokens":500,"completion_tokens":45,
                           "prompt_tokens_details":{"cached_tokens":200}},chat=True)
        journal.emit("model.finished",usage=usage)
        journal.child().emit("model.finished",usage=token_usage({"prompt_tokens":300,"completion_tokens":15},chat=True))
        journal.emit("context.usage",usage=token_usage({"prompt_tokens":200,"completion_tokens":10,
                     "prompt_tokens_details":{"cached_tokens":0}},chat=True))
        journal.emit("model.finished",prompt_tokens=87)
        journal.emit("model.started",prompt_tokens=800)
        rows=totals(store,"s")
        self.assertNotIn("secret",json.dumps(rows))
        self.assertEqual(len(rows),2)
        stats,legacy=rows
        self.assertEqual((stats["total"],stats["calls"],stats["cached"],stats["cacheInput"],stats["cacheCalls"]),
                         (1070,3,200,700,2))
        self.assertEqual(legacy["input"],87)
        self.assertIsNone(legacy["total"])
        self.assertEqual(legacy["partial"],87)
        self.assertIsNone(legacy["cached"])
        journal.child().emit("image.usage",model="gpt-image-2",usage=dict(
            token_usage({"input_tokens":11,"output_tokens":60}),api="images",provider="openai"))
        images = [r for r in totals(store,"s") if r["api"]=="images"]
        self.assertEqual([(r["model"],r["calls"],r["total"]) for r in images],[("gpt-image-2",1,71)])
        self.assertEqual(totals(store,"other"),[])
        self.assertEqual(totals(store,since="2099-01-01T00:00:00Z"),[])
        with self.assertRaises(HTTPException):
            totals(store,since="not-a-date")
