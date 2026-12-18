import asyncio
import json
import unittest
from contextlib import asynccontextmanager

from agent_cook.core.run import run_agent
from agent_cook.core.types import AgentSpec
from agent_cook.events.journal import RunEvents
from agent_cook.model.client import ModelTurn
from agent_cook.state.session import Message
from agent_cook.tools.spec import ToolCall


def call(i,**data):
    return ModelTurn(Message("assistant",None,(ToolCall(str(i),"team",json.dumps(data)),)),"tool_calls")


def answer(text):
    return ModelTurn(Message("assistant",text),"stop")


class TeamTest(unittest.IsolatedAsyncioTestCase):
    async def test_plan_fanout_dependency_transport_and_verification(self):
        activity=[]
        boxes=[]
        class Box(dict):
            async def put_file(self,path,content,**kwargs):
                if path in self:
                    raise ValueError
                self[path]=content
            async def get_file(self,path):
                return self[path]
        class Factory:
            @asynccontextmanager
            async def open(self,run_id):
                sandbox=Box()
                boxes.append(sandbox)
                yield sandbox
        both=asyncio.Event()
        worker_count=0
        root_turn=0
        class Model:
            async def next_turn(instance,*,messages,tools,**kw):
                nonlocal worker_count,root_turn
                if "isolated worker" in messages[0].content:
                    self.assertEqual([t.name for t in tools],["team"])
                    task=json.loads(messages[1].content)
                    if task["task"]=="review":
                        self.assertEqual(len(task["prerequisites"]),2)
                        return answer("checked")
                    worker_count+=1
                    if worker_count==2:
                        both.set()
                    await asyncio.wait_for(both.wait(),1)
                    return answer(task["task"]+" done")
                root_turn+=1
                if root_turn==1:
                    return call(1,action="plan",steps=[
                        dict(id="a",task="one",owner="worker",outputs=["data"]),
                        dict(id="b",task="two",owner="worker",outputs=["data"]),
                        dict(id="c",task="review",after=["a","b"],owner="worker")])
                if messages[-1].role=="user":
                    self.assertIn("Verify",messages[-1].content)
                    return call(root_turn,action="verify",text="review finished")
                state=json.loads(messages[-1].content)
                if any(s["status"]!="done" for s in state["steps"]):
                    return call(root_turn,action="wait")
                return answer("done")
        events=RunEvents(activity.append)
        result=await asyncio.wait_for(run_agent(AgentSpec("m",planning=True,max_model_turns=12),"test",
            model=Model(),events=events,sandbox_factory=Factory(),input_files={"data":b"start"}),4)
        self.assertEqual(result.text,"done")
        self.assertEqual(len(boxes),3)
        self.assertEqual(sorted(map(len,boxes)),[1,1,3])
        self.assertIn("team.verification_required",[e.type for e in activity])
        self.assertEqual(events.team.steps["c"].result,"checked")
        self.assertTrue(events.team.verified)

    async def test_cycle_block_retry_and_message(self):
        i=0
        steps=[dict(id="a",owner="worker",task="fail"),dict(id="b",owner="lead",task="review",after=["a"])]
        class Model:
            async def next_turn(instance,*,messages,**kw):
                nonlocal i
                if "isolated worker" in messages[0].content:
                    if i<5:
                        raise ValueError("fixture")
                    if messages[-1].role=="tool":
                        return answer("ok")
                    return call(1,action="send",id="lead",text="fixed")
                i+=1
                if i==1:
                    return call(i,action="plan",steps=[{**steps[0],"after":["b"]},steps[1]])
                if i==2:
                    self.assertIn("cycle",messages[-1].content)
                    return call(i,action="plan",steps=steps)
                if i in (3,5):
                    return call(i,action="wait")
                if i==4:
                    self.assertEqual(json.loads(messages[-1].content)["steps"][1]["status"],"blocked")
                    return call(i,action="retry",id="a")
                if i==6:
                    self.assertEqual(json.loads(messages[-1].content)["messages"][0]["text"],"fixed")
                    return call(i,action="complete",id="b",text="checked")
                if i==7:
                    return call(i,action="verify",text="review passed")
                return answer("ok")
        result=await run_agent(AgentSpec("m",planning=True,max_model_turns=10),"go",model=Model())
        self.assertEqual(result.text,"ok")

    async def test_parent_cancellation_drains_workers(self):
        started,finished=asyncio.Event(),asyncio.Event()
        class Model:
            async def next_turn(instance,*,messages,**kw):
                if "isolated worker" in messages[0].content:
                    try:
                        started.set()
                        await asyncio.Event().wait()
                    finally:
                        finished.set()
                if messages[-1].role=="tool":
                    return call(2,action="wait")
                return call(1,action="plan",steps=[dict(id="a",owner="worker",task="test")])
        parent=asyncio.create_task(run_agent(AgentSpec("m",planning=True),"test",model=Model()))
        await asyncio.wait_for(started.wait(),3)
        parent.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await parent
        self.assertTrue(finished.is_set())

    async def test_repeated_missing_plan_does_not_spend_the_entire_budget(self):
        from agent_cook.core.types import AgentRunError
        class Model:
            turns=0
            async def next_turn(self,**kwargs):
                self.turns+=1
                return answer("no plan")
        model=Model()
        with self.assertRaisesRegex(AgentRunError,"execution plan"):
            await run_agent(AgentSpec("m",planning=True,max_model_turns=None),"go",model=model)
        self.assertEqual(model.turns,3)

    async def test_new_instructions_invalidate_verification(self):
        from agent_cook.events.control import RunControl
        events=RunEvents()
        events.control=RunControl()
        class Model:
            i=0
            async def next_turn(self,**kwargs):
                self.i+=1
                if self.i==1:
                    return call(1,action="plan",steps=[dict(id="check",task="validate",owner="lead")])
                if self.i==2:
                    return call(2,action="complete",id="check",text="checked")
                if self.i==3:
                    return call(3,action="verify",text="first check")
                if self.i==4:
                    events.control.pending.append("Check the updated instructions too.")
                    return answer("initial answer")
                if self.i==5:
                    return answer("unverified")
                if self.i==6:
                    return call(6,action="verify",text="second check")
                return answer("done")
        result=await run_agent(AgentSpec("m",planning=True,max_model_turns=8),"go",model=Model(),events=events)
        self.assertEqual(events.team.verified,"second check")
        self.assertEqual(result.text,"done")
