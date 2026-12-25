import io
import json
import tempfile
import unittest
import zipfile
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from agent_cook.extensions.manager import ExtensionManager, selection
from agent_cook.extensions.packages import archive
from agent_cook.extensions.plugins import PLUGIN_SCHEMA, bundled_plugins
from agent_cook.extensions.skills import SkillCatalog

SKILL = b"---\nname: notes\ndescription: create meeting notes\n---\nSummarize."
PLUGIN = json.dumps({"$schema": PLUGIN_SCHEMA, "name": "notes-studio",
                     "extensions": {"com.github.xubaodian.agent-cook": {"skills": ["notes"]}}}).encode()


def manager(root):
    return ExtensionManager(root, {"skills": SkillCatalog((), include_bundled=True),
                                   "plugins": (), "mcp_tools": None}, local=True)


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.m = manager(self.root)

    def test_install_is_inert_and_replacement_requires_reapproval(self):
        m = self.m
        m.install({"SKILL.md": SKILL}, "local")
        m.install({"plugin.json": PLUGIN}, "local")
        self.assertNotIn("notes", m.defaults()[0]["skills"])
        with self.assertRaises(ValueError):
            m.resolve(selection(plugins=["notes-studio"]))
        choice = m.snapshot(selection(["notes"], ["notes-studio"]))
        reloaded = manager(self.root).resolve(choice)
        self.assertEqual(reloaded["skills"].workspace_files({}), {"notes/SKILL.md": SKILL})
        self.assertEqual([p.name for p in reloaded["plugins"]], ["notes-studio"])
        m.remove(m.state["packages"][0]["id"])
        m.install({"SKILL.md": SKILL + b" Changed"}, "local")
        with self.assertRaises(ValueError):
            m.resolve(choice)

    def test_untrusted_paths_and_conflicts_are_rejected(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr("notes/../danger", b"x")
        with self.assertRaises(ValueError):
            archive(data.getvalue())
        with self.assertRaises(ValueError):
            self.m.install({"SKILL.md": SKILL, "../danger": b"x"}, "test")
        with self.assertRaises(ValueError):
            self.m.install({"SKILL.md": SKILL.replace(b"notes", b"brief")}, "test")
        self.assertFalse(list((self.root / "packages").iterdir()))
        self.assertEqual(len(self.m.public()["skills"]), 9)

    def test_mcp_secrets_are_out_of_the_catalog_and_tools_are_explicit(self):
        ring = Mock()
        ring.get_password.side_effect = lambda *args: ring.set_password.call_args.args[-1]
        self.enterContext(patch("agent_cook.extensions.packages._keyring", return_value=ring))
        self.enterContext(patch("agent_cook.extensions.manager._keyring", return_value=ring))
        cfg = {"type": "streamable-http", "url": "https://example.invalid/mcp", "headers": {"Authorization": "secret"}}
        self.m.install({"mcp.json": json.dumps({"$schema":"https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
                                               "mcpServers":{"db":cfg}}).encode()}, "test")
        self.assertNotIn("secret", json.dumps(self.m.public()))
        for path in self.root.rglob("*.json"):
            self.assertNotIn("secret", path.read_text())
        with self.assertRaises(ValueError):
            self.m.resolve(selection(tools=["db/write"]))
        self.m.catalog_tools("db", ["read", "write"])
        chosen = self.m.resolve(selection(tools=["db/read"]))
        self.assertEqual(chosen["mcp_tools"], ("db/read",))
        self.assertEqual(chosen["mcp_servers"][0].config, cfg)
        self.assertEqual(self.m.resolve(self.m.initial)["mcp_servers"], ())

    def test_remote_does_not_widen_the_deployment_allowlist(self):
        plugin = next(p for p in bundled_plugins() if p.name == "project-reporting-studio")
        m = ExtensionManager(self.root, {"skills": self.m.skills, "plugins": (plugin,),
                                        "mcp_tools": ("fixture-data/read",)})
        m.catalog_tools("fixture-data", ["read", "remove"])
        self.assertEqual(m.public()["servers"][0]["tools"], ["read"])
        with self.assertRaises(ValueError):
            m.resolve(selection(plugin.skill_refs, [plugin.name], ["fixture-data/remove"]))
        with self.assertRaises(ValueError):
            m.install({"SKILL.md": SKILL}, "test")


@unittest.skipUnless(find_spec("fastapi"), "Requires server dependencies")
class ExtensionApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import httpx
        from agent_cook.server.app import create_app
        from agent_cook.server.store import RunStore
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manager = manager(self.root / "extensions")
        self.store = RunStore(self.root)
        app = create_app(self.root, token="test", chat_default="chat", execute=AsyncMock(),
                         extension_manager=self.manager)
        self.web = await self.enterAsyncContext(httpx.AsyncClient(
            base_url="http://local/v1/", transport=httpx.ASGITransport(app=app),
            headers={"Authorization": "Bearer test"},
        ))

    async def test_discovery_and_confirmation(self):
        reply = await self.web.post("extensions/install", json={"mcpServers":{"demo":{"type":"stdio","command":"demo"}}})
        self.assertEqual(reply.status_code, 201, reply.text)
        catalog = (await self.web.get("extensions")).json()
        server = next(s for s in catalog["servers"] if s["name"] == "demo")
        payload = {"name": "demo", "revision":server["revision"]}
        with patch("agent_cook.server.extensions.inspect_tools", new=AsyncMock(return_value=["read"])) as probe:
            self.assertEqual((await self.web.post("extensions/test", json=payload)).status_code, 409)
            probe.assert_not_awaited()
            result = await self.web.post("extensions/test", json={**payload,"confirmed":True})
            self.assertEqual(result.json()["tools"], ["read"])
        self.assertEqual((await self.web.post("runs", json={"task":"test","extensions":{"mcp_tools":["demo/no"]}})).status_code, 422)
        self.assertEqual((await self.web.post("runs", json={"task":"test","extensions":{"mcp_tools":["demo/read"]}})).status_code, 202)
        self.assertEqual(self.store.claim().extensions["mcp_tools"], ["demo/read"])

    async def test_session_overrides_project_and_schedules_do_not_follow_global(self):
        web = self.web
        project = (await web.post("projects", json={"name":"P"})).json()["id"]
        session = (await web.post("sessions", json={"name":"S","project_id":project})).json()["id"]
        url = "extensions?session=" + session
        await web.put("extensions", json=selection(["brief"]))
        await web.put("extensions?project=" + project, json=selection(["pptx"]))
        self.assertEqual((await web.get(url)).json()["selection"]["skills"], ["pptx"])
        await web.put(url, json=selection([]))
        response = await web.post("runs", json={"session_id":session,"task":"Hello"})
        self.assertEqual(response.status_code, 202)
        job = self.store.claim()
        self.assertEqual(job.extensions["skills"], [])
        self.store.finish(job.id, "failed", error="test")
        await web.put(url, content="null", headers={"content-type":"application/json"})
        self.assertEqual((await web.get(url)).json()["selection"]["skills"], ["pptx"])
        plan = dict(name="demo", task="summary", frequency="daily", clock="10:00", timezone="UTC",
                    extensions=selection(["data-analysis"]), enabled=False)
        key = (await web.post("schedules", json=plan)).json()["id"]
        await web.put("extensions", json=selection([]))
        await web.post(f"schedules/{key}/run", json={})
        self.assertEqual(self.store.claim().extensions["skills"], ["data-analysis"])
