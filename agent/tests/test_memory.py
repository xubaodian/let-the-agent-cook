import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory


@unittest.skipUnless(find_spec("fastapi"), "Requires server")
class MemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_versions_recall_approval_and_restart(self):
        import httpx
        from agent_cook.server.app import create_app
        from agent_cook.server.store import RunStore,Job
        from agent_cook.server.memory import Learning,learn,recall,Change
        from agent_cook.core.types import RunResult
        requests=[]
        async def respond(system,payload):
            requests.append(payload)
            return json.dumps({"changes":[{"kind":"experience","text":"发布前核对版本" if len(requests)==1
                                           else "跨项目发布时检查版本"}]})
        with TemporaryDirectory() as tmp:
            app=create_app(Path(tmp),token="secret",execute=None,chat_default="m")
            store=RunStore(Path(tmp))
            with store.connection() as db:
                db.execute("INSERT INTO projects(id,name,instructions) VALUES('p','A','')")
                db.execute("INSERT INTO sessions(id,project_id,name,updated_at) VALUES('s','p','A','now')")
            store.enqueue(Job("r","发布前检查 api_key=123456789",(),"m",None,"s"),None)
            store.claim()
            from agent_cook.events.journal import RunEvents
            root=RunEvents(store.append,run_id="r")
            root.child().emit("run.steered",text="private peer message")
            root.emit("team.updated",steps=[dict(task="check",attempts=2,status="done")],verified="version matches")
            store.finish("r","succeeded",result=RunResult("r","done"))
            worker=Learning(RunStore(Path(tmp)),respond)
            self.assertTrue(await worker.step())
            self.assertNotIn("123456789",requests[0])
            self.assertNotIn("private peer message",requests[0])
            self.assertEqual(json.loads(requests[0])["material"]["plan"][0]["attempts"],2)
            with store.connection() as db:
                self.assertFalse(recall(db,"other","发布"))
                self.assertFalse(recall(db,"p","香蕉"))
                note=recall(db,"p","发布")[0]
                db.execute("UPDATE memory_options SET due=0")
            self.assertTrue(await worker.step())
            self.assertFalse(await worker.step())
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test/v1/",
                                    headers={"Authorization":"Bearer secret"}) as c:
                proposal=(await c.get("memory")).json()["pending"][0]
                with store.connection() as db:
                    self.assertFalse(recall(db,"other","发布"))
                url="memory/"+proposal["id"]+"/decide"
                self.assertEqual((await c.post(url,json={"accept":True})).status_code,200)
                self.assertEqual((await c.post(url,json={"accept":True})).status_code,409)
                with store.connection() as db:
                    self.assertEqual(len(recall(db,"other","发布")),1)
                key=note["id"]
                edit=dict(text="修正",targets={key:1},action="update")
                self.assertEqual((await c.put("memory",json=edit)).status_code,409)
                self.assertEqual((await c.put("memory?project=p",json=edit)).status_code,200)
                self.assertEqual((await c.put("memory?project=p",json=edit)).status_code,409)
                self.assertEqual((await c.post("memory/"+key+"/restore?current=2&version=1")).status_code,200)
                with store.connection() as db:
                    change=Change(action="archive",targets={key:3})
                    self.assertEqual(learn(db,"p",change,"reflection",["r"]),"pending")
                proposal=(await c.get("memory")).json()["pending"][0]
                await c.post("memory/"+proposal["id"]+"/decide",json={"accept":False})
                with store.connection() as db:
                    self.assertEqual(learn(db,"p",change,"reflection",["r"]),"duplicate")
                self.assertEqual((await c.put("memory",json={"text":"token=abcdefg"})).status_code,409)
