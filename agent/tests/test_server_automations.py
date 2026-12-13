import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from agent_cook.core.types import RunResult
from agent_cook.server.store import RunStore


@unittest.skipUnless(find_spec("fastapi"), "Install the server extra.")
class ScheduleTest(unittest.TestCase):
    def setUp(self):
        from agent_cook.server.automations import Schedule, Scheduler

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = RunStore(Path(temp.name))
        self.scheduler = Scheduler(self.store, SimpleNamespace(ready=asyncio.Event()), "chat", None)
        self.daily = Schedule(name="Morning", task="Give an update.", frequency="daily",
                              timezone="UTC", clock="09:00")

    def test_local_time_and_weekends(self):
        from agent_cook.server.automations import next_time
        monday = next_time(self.daily.model_copy(update={"frequency": "weekdays"}),
                           datetime(2026, 12, 11, 9, tzinfo=UTC))
        self.assertEqual(monday, "2026-12-14T09:00:00+00:00")

    def test_catch_up_coalesces_restart_and_notifies_once(self):
        saved = self.scheduler.save(self.daily)
        now = datetime.fromisoformat(saved["due"]) + timedelta(days=9)
        self.scheduler.tick(now)
        job = self.store.claim()
        self.scheduler.tick(now + timedelta(days=1))
        self.assertIsNone(self.store.claim())
        self.store.finish(job.id, "succeeded", result=RunResult(job.id, "done"))
        self.scheduler.tick(now)
        self.scheduler.tick(now)
        with self.store.connection() as db:
            inbox = db.execute("SELECT * FROM inbox").fetchall()
            self.assertEqual(len(inbox), 1)
            self.assertEqual(inbox[0]["session_id"], job.session_id)
        self.assertIsNone(self.store.claim())

    def test_disabled_then_once(self):
        now = datetime.now(UTC) + timedelta(days=3)
        rule = self.daily.model_copy(update={"enabled": False, "frequency": "once", "day": now.date()})
        saved = self.scheduler.save(rule)
        self.scheduler.tick(now + timedelta(days=1))
        self.assertIsNone(self.store.claim())
        rule.enabled = True
        self.scheduler.save(rule, saved["id"])
        self.scheduler.tick(now + timedelta(days=1))
        job = self.store.claim()
        self.store.finish(job.id, "failed", error="no signal")
        self.scheduler.tick(now + timedelta(days=2))
        self.assertIsNone(self.store.claim())
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT message FROM inbox").fetchone()[0], "no signal")
