import asyncio
import json
import unittest
from datetime import datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_cook.core.types import RunResult
from agent_cook.events.journal import RunEvents
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.server.store import RunStore
from agent_cook.state.session import Message


DRAFT = {"name": "周报", "steps": [
    {"title": "准备", "instructions": "汇总 {{地区}} 截至 {{today}} 的数据", "output": "数据表", "file": True},
    {"title": "撰写", "instructions": "核对 {{地区}} 口径，再撰写报告", "output": "简短结论"},
], "timing": {"frequency": "weekly", "weekday": 0, "clock": "09:00"}}


@unittest.skipUnless(find_spec("fastapi"), "Requires the service extra")
class Workflows(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import httpx
        from agent_cook.server.app import create_app

        self.path = Path(self.enterContext(TemporaryDirectory()))
        self.calls, self.jobs = [], []
        self.answer = json.dumps(DRAFT)
        self.mode = "success"
        self.gate = asyncio.Event()

        async def generate(system, payload):
            self.calls.append(json.loads(payload))
            return self.answer

        async def execute(job, files, events, directory):
            control = events.control
            self.jobs.append((job, files, control.budget, control.workflow_file, len(control.history.messages)))
            if self.mode == "wait":
                self.gate.set()
                await asyncio.Event().wait()
            if self.mode == "blocked":
                return RunResult(job.id, "[BLOCKED] 资料不全")
            control.history.messages += [Message("user", job.task), Message("assistant", "result")]
            if control.workflow_file and self.mode != "missing":
                directory.mkdir(parents=True)
                (directory / "a").mkdir()
                (directory / "a/report.csv").write_bytes(b"report")
                ref = ArtifactRef("a", directory.name + "/a/report.csv", "text/csv")
                return RunResult(job.id, "first", (ref,))
            return RunResult(job.id, "finished")

        self.app = create_app(self.path, token="token", execute=execute, chat_default="m", workspace=True,
                              memory_complete=generate)
        self.store = RunStore(self.path)
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://app/v1/",
            headers={"Authorization": "Bearer token"}))

    async def save(self, **extra):
        response = await self.client.post("workflows", json={"model": "m", "draft": DRAFT, **extra})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    async def run_flow(self, key):
        response = await self.client.post(f"workflows/{key}/run", json={
            "revision": 1, "values": {"地区": "杭州"}, "budget": 6, "timezone": "Asia/Shanghai"})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    async def test_draft_is_inert_redacts_and_accepts_revisions(self):
        c = self.client
        session = (await c.post("sessions", json={"name": "Original"})).json()["id"]
        id = (await c.post("runs", json={"task": "写周报 api_key=123456789", "session_id": session})).json()["run_id"]
        self.store.claim()
        journal = RunEvents(self.store.append, run_id=id)
        journal.emit("run.steering", text="使用最后一个季度")
        journal.emit("tool.finished", text="private output")
        self.store.finish(id, "succeeded", result=RunResult(id, "summary"))
        response = await c.post("workflows/draft", json={"session_id": session})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("123456789", str(self.calls))
        self.assertNotIn("private output", str(self.calls))
        self.assertIn("使用最后一个季度", str(self.calls))
        self.assertEqual(response.json()["timing"]["weekday"], 0)
        await c.post("workflows/draft", json={"prompt": "加上验收", "previous": response.json()})
        self.assertEqual(self.calls[-1]["previous"]["name"], "周报")
        self.assertEqual((await c.get("workflows")).json(), [])
        self.assertIsNone(self.store.claim())
        self.assertEqual((await c.get("schedules")).json(), [])
        self.answer = json.dumps({**DRAFT, "extensions": {"plugins": ["unapproved"]}, "enabled": True})
        self.assertEqual((await c.post("workflows/draft", json={"prompt": "新建"})).status_code, 502)
        with self.store.connection() as db:
            db.execute("INSERT INTO reviews(run_id,session_id) VALUES(?,?)", (id,session))
        self.assertEqual((await c.post("workflows/draft", json={"session_id": session})).status_code, 409)

    async def test_manual_run_reuses_only_new_context_and_submitted_files(self):
        c = self.client
        key = await self.save()
        path = f"workflows/{key}/run"
        for values in ({}, {"地区": "  "}, {"地区": "a", "extra": "b"}, {"地区": "token=secret"}):
            self.assertEqual((await c.post(path, json={"revision": 1, "values": values})).status_code, 409)
        first = await self.run_flow(key)
        self.assertEqual((await c.post(path, json={"revision": 1, "values": {"地区": "深圳"}})).status_code, 409)
        async with self.app.router.lifespan_context(self.app):
            await asyncio.wait_for(c.get("runs/"+first["run_id"]+"/events"), 4)
            history = (await c.get("sessions/"+first["session_id"])).json()
            self.assertEqual(len(history), 2)
            await asyncio.wait_for(c.get("runs/"+history[-1]["run_id"]+"/events"), 4)
        self.assertEqual(len(self.jobs), 2)
        self.assertIn("杭州", self.jobs[0][0].task)
        self.assertNotIn("{{today}}", self.jobs[0][0].task)
        self.assertEqual(self.jobs[1][1:], ({"report.csv": b"report"}, 6, False, 2))
        item = (await c.get("workflows")).json()[0]["history"][0]
        self.assertEqual((item["status"], item["position"]), ("succeeded", 2))

    async def test_schedule_version_pinned_single_notification_and_no_replay(self):
        from agent_cook.server.automations import Scheduler
        from types import SimpleNamespace
        key = await self.save()
        c = self.client
        body = dict(name="weekly",task="not the submitted task",frequency="daily",clock="09:00",timezone="UTC",
                    workflow={"id": key, "revision": 1, "values": {"地区": "成都"}})
        response = await c.post("schedules", json=body)
        self.assertEqual(response.status_code, 201, response.text)
        item = response.json()
        v2 = dict(draft={**DRAFT, "name": "另一个版本"}, model="m", revision=1)
        self.assertEqual((await c.put(f"workflows/{key}", json=v2)).status_code, 200)
        self.assertEqual((await c.put(f"workflows/{key}", json=v2)).status_code, 409)
        self.assertEqual((await c.delete(f"workflows/{key}")).status_code, 409)
        scheduler = Scheduler(self.store, SimpleNamespace(ready=asyncio.Event()), "m", None)
        now = datetime.fromisoformat(item["due"]) + timedelta(minutes=1)
        scheduler.tick(now)
        first = self.store.claim()
        self.assertIn("成都", first.task)
        self.assertIn("周报", first.task)
        self.assertNotIn("另一个版本", first.task)
        self.store.finish(first.id, "succeeded", result=RunResult(first.id, "a"))
        self.store.finish(first.id, "succeeded", result=RunResult(first.id, "duplicate"))
        scheduler.tick(now)
        self.assertEqual((await c.get("inbox")).json(), [])
        restarted = RunStore(self.path)
        second = restarted.claim()
        self.assertIsNone(restarted.claim())
        self.assertEqual(second.session_id, first.session_id)
        restarted.finish(second.id, "failed", error="stopped")
        scheduler.tick(now)
        scheduler.tick(now)
        self.assertEqual(len((await c.get("inbox")).json()), 1)
        schedule = (await c.get("schedules")).json()[0]
        self.assertEqual([h["status"] for h in schedule["history"]], ["failed"])
        self.assertEqual(schedule["workflow"]["revision"], 1)

    async def test_blocked_missing_cancel_and_project_changes_stop_execution(self):
        c = self.client
        project = (await c.post("projects", json={"name":"safe"})).json()["id"]
        key = await self.save(project_id=project)
        async with self.app.router.lifespan_context(self.app):
            for mode in ("blocked", "missing", "wait"):
                self.mode = mode
                first = await self.run_flow(key)
                path = "runs/"+first["run_id"]
                if mode == "wait":
                    await asyncio.wait_for(self.gate.wait(), 4)
                    await c.post(path+"/cancel")
                await asyncio.wait_for(c.get(path+"/events"), 4)
                self.assertEqual(len((await c.get("sessions/"+first["session_id"])).json()), 1)
                self.assertEqual((await c.get(path)).json()["status"], "cancelled" if mode == "wait" else "failed")
            await c.patch("projects/"+project, json={"instructions":"new configuration"})
            response = await c.post(f"workflows/{key}/run",json={"revision":1, "values":{"地区":"广州"}})
            self.assertEqual(response.status_code,409)
        self.assertEqual(len(self.jobs), 3)
