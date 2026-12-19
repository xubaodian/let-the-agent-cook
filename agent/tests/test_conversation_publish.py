import asyncio
import json
import os
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from agent_cook.core.types import RunResult
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.publishing import merges
from agent_cook.publishing.service import Publisher
from agent_cook.tools.publish import register_request_tool
from agent_cook.tools.registry import ToolRegistry
from agent_cook.tools.spec import ToolCall, ToolContext
from test_publications import TARGET, example


@unittest.skipUnless(find_spec("fastapi"), "Install the server extra")
class ConversationPublish(unittest.IsolatedAsyncioTestCase):
    async def test_dialog_review_and_followup_are_separate_frozen_actions(self):
        from agent_cook.server.app import create_app

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        url = "https://demo.example.workers.dev/"
        self.enterContext(patch.dict(os.environ, {"AGENT_COOK_PUBLISH_ACCOUNT": TARGET.account,
                                                  "AGENT_COOK_PUBLISH_TOKEN": TARGET.token,
                                                  "AGENT_COOK_PUBLISH_REPO": TARGET.repo,
                                                  "AGENT_COOK_PUBLISH_GITHUB": TARGET.github}))
        deploy = self.enterContext(patch("agent_cook.publishing.providers.deploy", return_value=url))
        self.enterContext(patch("agent_cook.publishing.providers.verify", return_value=True))
        gallery = self.enterContext(patch("agent_cook.publishing.providers.gallery",
                                         return_value={"status": "pending", "pr": "https://github.com/owner/site/pull/1"}))
        data = example().encode()

        async def execute(job, inputs, events, directory):
            registry = ToolRegistry()
            review = events.control.publication
            name = register_request_tool(registry, review)
            box = AsyncMock()
            box.get_file.return_value = data
            context = ToolContext(job.id, frozenset({name}), AsyncMock(return_value=box), events)
            async def call(**args):
                return await registry.invoke(ToolCall("1", name, json.dumps(args)), context)

            if job.task == "publish":
                self.assertTrue((await call(action="publish", bundle="demo.publish.zip", listing=True)).is_error)
                result = await call(action="publish", bundle="demo.publish.zip")
                self.assertFalse(result.is_error, result.model_content)
                self.assertIn("submit_results", review.feedback({}))
                path = directory / "out" / "demo.publish.zip"
                path.parent.mkdir(parents=True)
                path.write_bytes(data)
                return RunResult(job.id, "review", (ArtifactRef("a", path.relative_to(directory.parent).as_posix(),
                                                                "application/zip"),))
            recent = json.loads((await call(action="recent")).model_content)
            answer = await call(action="gallery", slug="demo")
            if job.task == "other":
                self.assertEqual(recent, [])
                self.assertTrue(answer.is_error)
            else:
                self.assertEqual(recent[0]["url"], url)
                self.assertFalse(answer.is_error)
            return RunResult(job.id, "ready", ())

        app = create_app(root, token="auth", execute=execute, chat_default="model", workspace=True)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        client = await self.enterAsyncContext(httpx.AsyncClient(base_url="http://localhost/v1/",
            headers={"Authorization": "Bearer auth"}, transport=httpx.ASGITransport(app=app)))
        session = (await client.post("sessions", json={"name":"chat"})).json()["id"]

        async def run(task, key=session):
            accepted = await client.post("runs", json={"task": task, "session_id": key})
            self.assertEqual(accepted.status_code, 202, accepted.text)
            for _ in range(100):
                rows = (await client.get("sessions/" + key)).json()
                if rows and rows[-1]["status"] not in ("running", "queued"):
                    break
                await asyncio.sleep(.02)
            self.assertEqual(rows[-1]["status"], "succeeded", rows[-1])
            return rows[-1]

        first = await run("publish")
        self.assertEqual(first["publication"]["action"], "publish")
        review = {"run": first["run_id"], "from_chat": True}
        preview = (await client.post("publications/preview", json=review)).json()
        deploy.assert_not_called()
        gallery.assert_not_called()
        self.assertNotIn(TARGET.token, str(preview))
        await client.delete("publications/" + preview["ticket"])
        confirm = lambda draft: "publications/" + draft["ticket"] + "/confirm"
        approval = {"revision":preview["revision"]}
        self.assertEqual((await client.post(confirm(preview), json=approval)).status_code, 409)
        preview = (await client.post("publications/preview", json=review)).json()
        published = await client.post(confirm(preview), json=approval)
        self.assertEqual(published.json()["url"], url)
        self.assertEqual((await client.post(confirm(preview), json=approval)).status_code, 409)
        gallery.assert_not_called()
        other = (await client.post("sessions", json={"name":"other"})).json()["id"]
        self.assertNotIn("publication", await run("other", other))
        followup = await run("gallery")
        self.assertTrue(followup["publication"]["existing"])
        review["run"] = followup["run_id"]
        preview = (await client.post("publications/preview", json=review)).json()
        self.assertTrue(preview["existing"])
        self.assertEqual((await client.post(confirm(preview), json=approval)).status_code, 422)
        gallery.assert_not_called()
        preview = (await client.post("publications/preview", json=review)).json()
        response = await client.post(confirm(preview), json={**approval, "listing":True})
        self.assertEqual(response.json()["status"], "pending")
        gallery.assert_awaited_once()
        deploy.assert_awaited_once()
        receipt = await client.get("publications/receipts/" + followup["run_id"])
        self.assertEqual(receipt.json()["pr"], response.json()["pr"])


class SafeMerge(unittest.IsolatedAsyncioTestCase):
    async def test_wait_for_site_ci_pin_sha_and_resume_after_restart(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        revision = example().revision(False)
        sha, repo, branch = "e" * 40, TARGET.repo, "showcase/demo-add-abc"
        paths = ["site/public/covers/demo.png", "site/src/content/works/demo.json"]
        pr_url = "https://github.com/owner/site/pull/42"
        receipt = {"status":"pending", "revision":revision, "pr":pr_url,
                   "_created":(42, branch, "main", sha, paths)}
        with Publisher(root).db() as db:
            db.execute("INSERT INTO sites(account,slug,current) VALUES(?,?,?)", (TARGET.account,"demo",revision))
            merges.track(db, TARGET, "demo", revision, receipt)
        self.assertTrue(receipt["automatic"])
        self.assertNotIn("_created", receipt)
        calls = []
        ref = {"repo":{"full_name":repo}}
        pr = {"head":{**ref,"sha":sha,"ref":branch}, "base":{**ref,"sha":"abc","ref":"main"},
              "commits":1, "changed_files":2, "mergeable":True, "mergeable_state":"clean", "state":"open"}
        run = {"path":".github/workflows/site.yml", "head_sha":sha, "event":"pull_request", "head_branch":branch,
               "head_repository":{"full_name":repo}, "status":"completed", "conclusion":"success"}
        build = {"name":"build", "status":"completed", "conclusion":"success","app":{"slug":"github-actions"},
                 "head_sha":sha}
        others = {"total_count":0,"state":"pending"}

        def respond(req):
            if req.url.host == "owner.github.io":
                self.assertNotIn("authorization", req.headers)
                return httpx.Response(200, text=f'<article data-revision="{revision}">')
            self.assertEqual(req.headers["authorization"], "Bearer publish-key")
            path = req.url.path
            if req.method == "PUT":
                self.assertEqual(path, "/repos/owner/site/pulls/42/merge")
                self.assertEqual(json.loads(req.content), {"sha":sha})
                calls.append("merge")
                return httpx.Response(200, json={"merged":True})
            if path.endswith("/files"):
                return httpx.Response(200, json=[{"filename":name} for name in paths])
            if path.endswith("/runs"):
                self.assertEqual(req.url.params["head_sha"],sha)
                return httpx.Response(200,json={"total_count":1,"workflow_runs":[run]})
            if path.endswith("/check-runs"):
                return httpx.Response(200,json={"total_count":1,"check_runs":[build]})
            if path.endswith("/status"):
                return httpx.Response(200,json=others)
            return httpx.Response(200,json=pr)

        service = Publisher(root, httpx.MockTransport(respond))
        with service.db() as db:
            job = db.execute("SELECT * FROM gallery_checks").fetchone()
        async with httpx.AsyncClient(transport=service.transport) as client:
            for obj, updates, expected in (
                    (run, {"path":".github/workflows/different.yml"}, "pending"),
                    (run, {"conclusion":None,"status":"queued"}, "pending"),
                    (run, {"conclusion":"failure"}, "ci_failed"),
                    (build, {"conclusion":"failure"}, "ci_failed"),
                    (others, {"total_count":1,"state":"pending"}, "pending"),
                    (pr["head"], {"sha":"b"*40}, "changed"),
                    (pr, {"commits":2}, "changed"),
                    (pr, {"mergeable_state":"blocked"}, "blocked")):
                with patch.dict(obj, updates):
                    self.assertEqual(await merges.advance(client, job, TARGET.github),expected)
        self.assertFalse(calls)
        self.assertEqual(await merges.step(service, job, TARGET.github), "merged")
        with service.db() as db:
            job = db.execute("SELECT * FROM gallery_checks").fetchone()
        self.assertEqual(await merges.step(service, job, ""), "listed")
        with service.db() as db:
            self.assertEqual(merges.live(db, receipt)["status"], "listed")
        self.assertEqual(calls, ["merge"])
