import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from test_extension_center import manager, SKILL
from agent_cook.extensions import versions as v


class SkillVersions(unittest.TestCase):
    def test_update_is_inert_then_pin_rollback_and_conflict(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        m=manager(root)
        m.install({"SKILL.md":SKILL},"test")
        old=m.snapshot(dict(skills=["notes"],plugins=[],mcp_tools=[]))
        stale=manager(root)
        name,n=v.propose(m,{"SKILL.md":SKILL+b"new"},"local","notes")
        self.assertEqual(n,2)
        self.assertEqual(v.files(m,v.active(m,name))["SKILL.md"],SKILL)
        with self.assertRaises(ValueError):
            stale.save()
        with self.assertRaises(ValueError):
            v.publish(m,name,n,"rollback")
        v.publish(m,name,n,"approve")
        self.assertEqual(v.pinned(m,old)["skills"].workspace_files({})["notes/SKILL.md"],SKILL)
        v.publish(m,name,1,"rollback")
        self.assertEqual(m.resolve(old)["skills"].names,("notes",))
        with self.assertRaises(ValueError):
            v.propose(m,{"SKILL.md":SKILL,"mcp.json":b"{}"},"agent")

    def test_cli(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        cfg=root/"config.json"
        cfg.write_text("{}")
        path=root/"SKILL.md"
        path.write_bytes(SKILL)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            def execute(*args):
                self.assertEqual(v.main(["--config",str(cfg),*args]),0)
            execute("install",str(path))
            execute("enable","notes")
            path.write_bytes(SKILL+b"updated")
            execute("update","notes",str(path))
            execute("diff","notes","v1","v2")
            self.assertIn("updated",out.getvalue())
            execute("approve","notes","v2")
            execute("rollback","notes","v1")
            execute("disable","notes")
            execute("remove","notes")

    def test_stale_proposals_and_approvals_preserve_other_writers(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        desktop=manager(root)
        cli=manager(root)
        v.propose(cli,{"SKILL.md":SKILL},"CLI")
        with self.assertRaises(ValueError):
            v.propose(desktop,{"SKILL.md":SKILL+b"desktop"},"Desktop")
        self.assertEqual(v.describe(desktop),v.describe(cli))
        with self.assertRaises(ValueError):
            desktop.install({"SKILL.md":SKILL},"bypass")
        v.publish(cli,"notes",1,"approve")
        with self.assertRaises(ValueError):
            v.publish(desktop,"notes",1,"reject")
        desktop.save()
        self.assertEqual(v.describe(manager(root)),v.describe(cli))
        self.assertEqual(v.describe(desktop)["notes"][0]["state"],"active")
