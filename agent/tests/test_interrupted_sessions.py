import asyncio
import json
import sqlite3
import unittest
from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_cook.core.run import run_agent
from agent_cook.core.types import AgentRunError, AgentSpec
from agent_cook.model.client import ModelTurn
from agent_cook.sandbox.native.factory import NativeSandboxFactory
from agent_cook.state.session import Message
from agent_cook.tools.artifacts import ArtifactExporter
from agent_cook.tools.spec import ToolCall, ToolDefinition, ToolResult
from agent_cook.tools.workspace import workspace_tools


def call(key, name, **kwargs):
    return ToolCall(key, name, json.dumps(kwargs))


def batch(*calls):
    return ModelTurn(Message("assistant", tool_calls=calls, provider_data={"private": "model-a"}), "tool_calls")


DONE = ModelTurn(Message("assistant", "Done"), "stop")


@unittest.skipUnless(find_spec("fastapi"), "Requires the server extra")
class InterruptedSessions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "service"
        self.steps = []
        self.seen = []
        self.actions = []
        self.inputs = []
        self.entered = asyncio.Event()

    async def next_turn(self, messages, **kwargs):
        self.seen.append(messages)
        action = self.steps.pop(0)
        if isinstance(action, Exception):
            raise action
        if action == "wait":
            self.entered.set()
            await asyncio.Future()
        return action

    async def execute(self, job, files, events, directory):
        self.inputs.append(files)
        tools, names = workspace_tools(ArtifactExporter(directory), native_preview=True)

        async def external(args, context):
            self.actions.append(args)
            if args.get("wait"):
                self.entered.set()
                await asyncio.Future()
            return ToolResult("external receipt")

        tools.register(ToolDefinition("mcp__shop__order", "external", {"type": "object"}), external)
        return await run_agent(
            AgentSpec(model=job.model, tool_names=(*names, "mcp__shop__order"), require_submission=False,
                      instructions=events.control.instructions),
            job.task, model=self, tools=tools, events=events, session=events.control.history,
            sandbox_factory=NativeSandboxFactory(), input_files=lambda: {**files, "guide/SKILL.md": b"tool"},
        )

    @asynccontextmanager
    async def service(self, local=True, data=None):
        import httpx
        from agent_cook.server.app import create_app
        app = create_app(data or self.data, token="test", chat_default="a", chat_choices=("b",),
                         workspace=True, local_workspace=self.root/"local" if local else None, execute=self.execute)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/v1/",
            headers={"Authorization": "Bearer test"},
        ) as client:
            self.client = client
            if not hasattr(self, "key"):
                self.key = (await client.post("sessions", json={"name": "work"})).json()["id"]
            yield client

    async def send(self, task, *, wait=True, **kwargs):
        response = await self.client.post("runs", json={"session_id": self.key, "task": task, **kwargs})
        self.assertEqual(response.status_code, 202, response.text)
        path = "runs/" + response.json()["run_id"]
        if not wait:
            await asyncio.wait_for(self.entered.wait(), 4)
            return path
        return await self.finish(path)

    async def finish(self, path):
        for _ in range(400):
            result = (await self.client.get(path)).json()
            if result["status"] not in ("queued", "running"):
                return result
            await asyncio.sleep(.01)
        self.fail("task did not finish")

    async def history(self):
        return (await self.client.get("sessions/" + self.key)).json()

    async def upload(self, content):
        return (await self.client.post("files", params={"name": "in.txt"}, content=content)).json()["file_id"]

    async def test_normal_followup_sees_the_same_messages_and_tool_results_across_restart(self):
        self.steps = [ModelTurn(Message("assistant", "initial answer"), "stop"),
                      batch(call("order", "mcp__shop__order", count=3)), AgentRunError("offline")]
        async with self.service():
            self.assertEqual((await self.send("first request"))["status"], "succeeded")
            self.assertEqual((await self.send("second request"))["status"], "failed")
            expected = [m for m in self.seen[-1] if m.role != "system"]
            self.assertEqual([m.role for m in expected], ["user", "assistant", "user", "assistant", "tool"])
            self.assertEqual(expected[-1].content, "external receipt")
        self.steps = [DONE, DONE]
        async with self.service():
            self.assertEqual((await self.send("继续"))["status"], "succeeded")
            continued = [*expected, Message("user", "继续")]
            self.assertEqual([m for m in self.seen[-1] if m.role != "system"], continued)
            self.assertEqual((await self.send("follow up"))["status"], "succeeded")
            self.assertEqual([m for m in self.seen[-1] if m.role != "system"],
                             [*continued, DONE.message, Message("user", "follow up")])
            self.assertEqual(self.actions, [{"count": 3}])

    async def test_desktop_delivers_multiple_batches_even_when_the_resume_snapshot_is_full(self):
        files = {"one.txt": "1111", "two.txt": "2222", "three.txt": "3333"}
        self.steps = [
            batch(*(call("write-" + name, "write_file", path=name, content=data) for name, data in files.items())),
            batch(call("first", "submit_results", paths=["one.txt"])),
            batch(call("incomplete", "submit_results", paths=["two.txt", "missing.txt"])),
            batch(call("second", "submit_results", paths=["two.txt"])),
            batch(call("third", "submit_results", paths=["three.txt"])), DONE,
        ]
        self.enterContext(patch("agent_cook.sandbox.limits.MAX_TRANSFER_BYTES", 6))
        async with self.service():
            result = await self.send("deliver in batches")
            self.assertEqual(result["status"], "succeeded", result)
            self.assertEqual(result["text"], "Done")
            self.assertEqual(len(result["artifacts"]), 3)
            self.assertIn("missing.txt", next(m.content for m in self.seen[-1] if m.tool_call_id == "incomplete"))

        async with self.service() as client:
            previous = (await self.history())[-1]
            self.assertNotIn("recovery", previous)
            for artifact in previous["artifacts"]:
                response = await client.get(f"runs/{result['run_id']}/artifacts/{artifact['id']}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.text, files[Path(artifact["path"]).name])
            self.steps = [DONE]
            self.assertEqual((await self.send("follow up"))["status"], "succeeded")
            self.assertIn("deliver in batches", [m.content for m in self.seen[-1]])
            self.assertEqual(self.inputs[-1], {name: text.encode() for name, text in files.items()})

    async def test_local_save_failure_preserves_only_real_root_downloads_including_older_versions(self):
        self.steps = [
            batch(call("w", "write_file", path="scene.html", content="saved"),
                  call("export", "submit_results", paths=["scene.html"])), DONE,
        ]
        async with self.service():
            with patch("agent_cook.server.local.LocalBridge.save", side_effect=ValueError("private path")):
                failed = await self.send("make a scene")
            self.assertEqual(failed["status"], "failed")
            self.assertNotIn("private path", failed["error"])
            artifact, = failed["artifacts"]
            key = failed["run_id"]

        # Model the older desktop error and unrelated, missing or untrusted event paths.
        with sqlite3.connect(self.data / "runs.sqlite3") as db:
            db.execute("UPDATE runs SET error=? WHERE id=?", (
                "Unable to restore or save the task. Refresh the session and check its files.", key))
            for i, (path, parent) in enumerate([
                (artifact["path"].replace(key, "other"), None),
                (artifact["path"] + ".missing", None),
                (artifact["path"].replace("scene.html", "../outside"), None),
                (artifact["path"], key),
            ], 2):
                item = {**artifact, "id": artifact["id"].split("-")[0] + f"-{i}", "path": path}
                record = {"type":"artifact.created", "run_id":key, "parent_run_id":parent, "data":{"artifact":item}}
                db.execute("INSERT INTO events VALUES(?,?,?)", (key, 1000+i, json.dumps(record)))

        async with self.service() as client:
            row, = await self.history()
            self.assertEqual(row["status"], "failed")
            self.assertIn("仍可下载", row["error"])
            self.assertEqual(row["artifacts"], [artifact])
            url = f"runs/{key}/artifacts/{artifact['id']}"
            self.assertEqual((await client.get(url)).text, "saved")
            (self.data / "artifacts" / artifact["path"]).unlink()
            self.assertEqual((await client.get(url)).status_code, 404)
            self.assertEqual((await self.history())[0]["artifacts"], [])

    async def test_desktop_recovers_over_previous_success_and_retains_latest_files_after_repeated_failure(self):
        self.steps = [DONE, batch(call("w", "write_file", path="src/main.js", content="progress"),
                                  call("buy", "mcp__shop__order", x=1, y=2),
                                  call("bad", "read_file", path="missing")),
                      AgentRunError("disconnected")]
        async with self.service():
            self.assertEqual((await self.send("earlier"))["status"], "succeeded")
            result = await self.send("build website", file_ids=[await self.upload(b"input")])
            self.assertEqual(result["status"], "failed", result)
            last = (await self.history())[-1]
            self.assertEqual(last["recovery"], dict(source=result["run_id"], rounds=1, files=1, partial=False))
            self.assertNotIn("external receipt", json.dumps(last))
            with sqlite3.connect(self.data / "runs.sqlite3") as db:
                self.assertEqual(db.execute("SELECT path FROM recovery_files").fetchall(), [("src/main.js",)])
        async with self.service():
            self.steps = [batch(call("read", "read_file", path="src/main.js"),
                                call("again", "mcp__shop__order", y=2, x=1),
                                call("w2", "write_file", path="src/main.js", content="v2", overwrite=True)),
                          AgentRunError("disconnected again")]
            result = await self.send("继续", model="b", resume_from=result["run_id"])
            self.assertEqual(result["status"], "failed", result)
            self.assertEqual(self.inputs[-1], {"in.txt": b"input"})
            self.assertEqual(self.actions, [{"x": 1, "y": 2}])
            self.assertEqual([m.content for m in self.seen[-1] if m.role == "user"],
                             ["earlier", "build website", "继续"])
            self.assertFalse(any(m.provider_data for m in self.seen[-2]))
            self.assertIn("progress", self.seen[-1][-3].content)
            self.assertIn("blocked", self.seen[-1][-2].content)
            self.steps = [batch(call("check", "read_file", path="src/main.js")), DONE]
            result = await self.send("verify", file_ids=[await self.upload(b"replaced")])
            self.assertEqual(result["status"], "succeeded", result)
            self.assertEqual(self.inputs[-1], {"in.txt": b"replaced"})
            self.assertIn("v2", self.seen[-1][-1].content)
            rows = await self.history()
            self.assertEqual(rows[-1]["restored"]["rounds"], 2)
            self.assertFalse(any("recovery" in r for r in rows))
            with sqlite3.connect(self.data/"runs.sqlite3") as db:
                for table in ("recovery", "recovery_messages", "recovery_files", "recovery_effects"):
                    self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0], 0)
                self.assertIn("bad", json.loads(db.execute("SELECT history FROM sessions").fetchone()[0])["failed_tool_calls"])

    async def test_cancel_in_batch_preserves_pending_steering_and_closes_tool_calls_without_replay(self):
        self.steps = [batch(call("paid", "mcp__shop__order", wait=True), call("untouched", "ls"))]
        async with self.service() as client:
            path = await self.send("order", wait=False)
            self.assertEqual((await client.post(path+"/steer", json={"text":"do not repeat"})).status_code, 202)
            await client.post(path+"/cancel")
            self.assertEqual((await self.finish(path))["status"], "cancelled")
            self.steps = [batch(call("repeat", "mcp__shop__order", wait=True)), DONE]
            self.assertEqual((await self.send("status?"))["status"], "succeeded")
            before = self.seen[-2]
            self.assertEqual([m.tool_call_id for m in before if m.role=="tool"], ["paid", "untouched"])
            self.assertEqual([m.content for m in before if m.role=="user"], ["order", "do not repeat", "status?"])
            self.assertEqual(len(self.actions), 1)
            self.assertIn("blocked", self.seen[-1][-1].content)

    async def test_service_shutdown_and_wal_crash_copy_both_resume_from_committed_step(self):
        crash = self.root / "crash"
        crash.mkdir()
        self.steps = [batch(call("w", "write_file", path="work.txt", content="durable")), "wait"]
        async with self.service(local=False):
            await self.send("prepare file", wait=False)
            # Backup a live database without allowing the shutdown path to flush anything first.
            with sqlite3.connect(self.data/"runs.sqlite3") as db, sqlite3.connect(crash/"runs.sqlite3") as copy:
                db.backup(copy)
        for where in (crash, self.data):
            async with self.service(local=False, data=where):
                rows = await self.history()
                self.assertEqual(rows[-1]["status"], "interrupted")
                self.steps = [batch(call("read", "read_file", path="work.txt")), DONE]
                self.assertEqual((await self.send("continue"))["status"], "succeeded")
                self.assertIn("durable", self.seen[-1][-1].content)
                self.assertIn("prepare file", [m.content for m in self.seen[-1]])

    async def test_legacy_after_empty_followup_and_cross_session_rejection(self):
        async with self.service() as client:
            other = (await client.post("sessions", json={"name":"other"})).json()["id"]
            with sqlite3.connect(self.data/"runs.sqlite3") as db:
                for name, status in [("lost", "failed"), ("continue", "succeeded")]:
                    payload = dict(task=name, session_id=self.key, file_ids=[], model="a")
                    db.execute("INSERT INTO runs(id,request,status,created_at,started_at) VALUES(?,?,?,'x','x')",
                               (name,json.dumps(payload),status))
            self.assertTrue((await self.history())[0]["recovery"]["legacy"])
            reply = await client.post("runs", json=dict(session_id=other, task="continue", resume_from="lost"))
            self.assertEqual(reply.status_code, 409)
            self.steps = [DONE]
            self.assertEqual((await self.send("continue", resume_from="lost"))["status"], "succeeded")
            self.assertIn("lost", [m.content for m in self.seen[-1]])
            self.assertTrue((await self.history())[-1]["restored"]["partial"])

    async def test_compaction_is_saved_before_the_next_model_request(self):
        from agent_cook.context.prompts import CHECKPOINT_HEADINGS
        summary = "\n".join(f"## {heading}\ncheckpoint content" for heading in CHECKPOINT_HEADINGS)
        self.steps = [
            batch(call("first", "ls")),
            ModelTurn(batch(call("files", "ls")).message, "tool_calls", prompt_tokens=360000),
            ModelTurn(Message("assistant", summary), "stop"), AgentRunError("offline"), DONE,
        ]
        async with self.service():
            self.assertEqual((await self.send("original"))["status"], "failed")
            self.assertEqual((await self.send("now continue"))["status"], "succeeded")
            self.assertIn("original", [m.content for m in self.seen[-1]])
            self.assertTrue(any(summary in (m.content or "") for m in self.seen[-1]))
            self.assertEqual(self.seen[-1][-1].content, "now continue")

    async def test_same_name_attachment_beats_stale_snapshot_and_isolated_conversations(self):
        self.steps = [batch(call("write", "write_file", path="in.txt", content="old", overwrite=True)),
                      AgentRunError("offline"), DONE, batch(call("read", "read_file", path="in.txt")), DONE]
        async with self.service() as client:
            attachment = await self.upload(b"source")
            self.assertEqual((await self.send("private", file_ids=[attachment]))["status"], "failed")
            key = self.key
            self.key = (await client.post("sessions", json={"name":"unrelated"})).json()["id"]
            self.assertEqual((await self.send("fresh"))["status"], "succeeded")
            self.assertEqual(self.inputs[-1], {})
            self.assertNotIn("private", [m.content for m in self.seen[-1]])
            self.key = key
            self.assertEqual((await self.send("updated", file_ids=[await self.upload(b"new")]))["status"], "succeeded")
            self.assertIn("new", self.seen[-1][-1].content)


class SnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_in_place_edits_deletes_limits_and_dependencies(self):
        from agent_cook.sandbox.snapshots import WorkspaceSnapshot
        from agent_cook.sandbox.limits import MAX_FILE_BYTES

        snapshot = WorkspaceSnapshot({"input.txt": b"source"})
        async with NativeSandboxFactory().open("root") as env:
            await env.put_file("input.txt", b"source")
            await env.put_file("guide/SKILL.md", b"instructions")
            await env.put_file("node_modules/example/a.js", b"dependency")
            await env.put_file("draft/file.txt", b"one")
            snapshot.exclude_mounts({"input.txt": b"source", "guide/SKILL.md": b"instructions"})
            self.assertEqual(await snapshot.capture(env), {"draft/file.txt": b"one"})
            self.assertEqual(await snapshot.capture(env), {})
            await env.put_file("draft/file.txt", b"second", overwrite=True)
            root = env.workspace.root
            (root/"input.txt").unlink()
            self.assertEqual(await snapshot.capture(env), {"draft/file.txt":b"second", "input.txt":None})
            self.assertEqual(snapshot.removed, {"input.txt"})
            (root/"draft/file.txt").unlink()
            self.assertEqual(await snapshot.capture(env), {"draft/file.txt":None})
            with (root/"huge.data").open("wb") as out:
                out.truncate(MAX_FILE_BYTES + 1)
            self.assertEqual(await snapshot.capture(env), {})
            self.assertTrue(snapshot.partial)
