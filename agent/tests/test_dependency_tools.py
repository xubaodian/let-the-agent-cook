import json
import os
import unittest
from unittest.mock import AsyncMock

from agent_cook.sandbox.docker import DockerSandboxFactory
from agent_cook.sandbox.interface import SandboxError
from agent_cook.sandbox.native.factory import NativeSandboxFactory
from agent_cook.tools.dependencies import INSTALL_DEPENDENCIES, register_dependency_tool
from agent_cook.tools.registry import ToolRegistry
from agent_cook.tools.spec import ToolCall, ToolContext

IMAGE = os.environ.get("AGENT_COOK_TEST_DOCKER_IMAGE")


async def install(registry, sandbox, ecosystem, *packages):
    async def get_sandbox():
        return sandbox

    name = INSTALL_DEPENDENCIES
    context = ToolContext("dependency-test", frozenset({name}), get_sandbox)
    arguments = json.dumps({"ecosystem": ecosystem, "packages": list(packages)})
    return await registry.invoke(ToolCall("install", name, arguments), context)


class DependencyToolTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.registry = ToolRegistry()
        register_dependency_tool(self.registry)

    async def test_public_package_specs_are_validated_before_dispatch(self):
        workspace = AsyncMock()
        for ecosystem, package in (
            ("python", "-r requirements.txt"), ("python", "pkg @ https://example.invalid/a.whl"),
            ("node", "git+https://example.invalid/repo"), ("node", "name@file:./package"),
        ):
            with self.subTest(ecosystem=ecosystem, package=package):
                result = await install(self.registry, workspace, ecosystem, package)
                self.assertTrue(result.is_error)
        workspace.request.assert_not_awaited()

    async def test_failed_request_does_not_change_the_packages_for_the_next_install(self):
        workspace = AsyncMock()
        workspace.request.side_effect = [{}, SandboxError("No wheel."), {}]
        self.assertFalse((await install(self.registry, workspace, "python", "humanize==4.13.0")).is_error)
        self.assertTrue((await install(self.registry, workspace, "python", "missing")).is_error)
        self.assertFalse((await install(self.registry, workspace, "python", "Babel==2.17.0")).is_error)
        self.assertEqual(workspace.request.call_args.args[1]["packages"], ["humanize==4.13.0", "Babel==2.17.0"])

    async def check_registry_install(self, factory, *, fresh_factory=None):
        async with factory.open("dependency-test") as workspace:
            for ecosystem, spec, argv, expected in (
                ("python", "humanize==4.13.0", ["python", "-c", "from humanize import intcomma; print(intcomma(1234))"], "1,234"),
                ("node", "kleur@4.1.5", [
                    "node", "--input-type=module", "-e", "import kleur from 'kleur'; console.log(kleur.green('ready'))",
                ], "ready"),
            ):
                result = await install(self.registry, workspace, ecosystem, spec)
                self.assertFalse(result.is_error, result.model_content)
                command = await workspace.exec(argv, cwd=".", timeout_seconds=25)
                self.assertEqual(command.exit_code, 0, command.stderr)
                self.assertEqual(command.stdout.strip(), expected)

        async with (fresh_factory or factory).open("fresh-task") as workspace:
            clean = await workspace.exec(["python", "-c", "import humanize"], cwd=".", timeout_seconds=20)
            self.assertNotEqual(clean.exit_code, 0)
            self.assertIn("No module named 'humanize'", clean.stderr)

    @unittest.skipUnless(os.environ.get("AGENT_COOK_TEST_NATIVE") == "1", "Needs native isolation and registry access.")
    async def test_native_installs_python_and_node_into_the_task(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("agent_cook.sandbox.native.packages.cache_directory", return_value=root))
        factory = NativeSandboxFactory(session="same-session", owner="dependency-test")
        await self.check_registry_install(factory, fresh_factory=NativeSandboxFactory())

        resumed = NativeSandboxFactory(session="same-session", owner="next-turn")
        with patch("agent_cook.sandbox.native.factory.run_installer", side_effect=AssertionError("reinstalled")):
            async with resumed.open("next-turn") as workspace:
                for argv in (
                    ["python", "-c", "from humanize import intcomma; assert intcomma(1234) == '1,234'"],
                    ["node", "--input-type=module", "-e", "import kleur from 'kleur'; kleur.green('ready')"],
                ):
                    command = await workspace.exec(argv, cwd=".", timeout_seconds=25)
                    self.assertEqual(command.exit_code, 0, command.stderr)

    @unittest.skipUnless(IMAGE, "Needs a Docker workspace image and registry access.")
    async def test_docker_installs_python_and_node_into_the_task(self):
        await self.check_registry_install(DockerSandboxFactory(IMAGE, allow_network=True))


class SessionDependencyTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("agent_cook.sandbox.native.packages.cache_directory", return_value=self.root))
        self.enterContext(patch("agent_cook.sandbox.native.factory.uv_executable", return_value="uv"))
        self.enterContext(patch("agent_cook.sandbox.native.factory.NativeSandbox._runtime",
                                return_value=(self.root / "binary", ())))
        self.installs = []
        self.enterContext(patch("agent_cook.sandbox.native.factory.run_installer", side_effect=self.installer))

    async def installer(self, *argv, cwd, env):
        import asyncio
        if "pip" in argv:
            self.assertIn("--cache-dir", argv)
            specs = (cwd / "requirements.txt").read_text().splitlines()
            directory = cwd / "python-packages"
        else:
            self.assertIn("--ignore-scripts", argv)
            specs = json.loads((cwd / "package.json").read_text())["dependencies"]
            directory = cwd / "node_modules"
        self.installs.append(specs)
        await asyncio.sleep(.01)
        if "missing" in specs:
            raise SandboxError("offline")
        directory.mkdir()
        (directory / "fixture").write_text(json.dumps(specs))

    async def test_reopen_after_failure_and_success_reuses_both_ecosystems(self):
        def new_turn(owner):
            return NativeSandboxFactory(session="session-a", owner=owner)

        async with new_turn("one").open("one") as box:
            registry = ToolRegistry()
            register_dependency_tool(registry)
            for kind, spec in [("python", "example==1.0"), ("node", "@fixture/test@2.0.0")]:
                first = await install(registry, box, kind, spec)
                self.assertFalse(first.is_error, first.model_content)
                self.assertFalse(json.loads(first.model_content)["reused"])
            (box.root / "node_modules" / "fixture").write_text("tampered")

        for owner in ("continue", "followup"):
            factory = new_turn(owner)
            self.assertIn("example==1.0", factory.packages.instructions())
            async with factory.open(owner) as box:
                registry = ToolRegistry()
                register_dependency_tool(registry)
                self.assertEqual(json.loads((box.root / "node_modules" / "fixture").read_text()),
                                 {"@fixture/test": "2.0.0"})
                for kind, name in [("python", "example"), ("node", "@fixture/test")]:
                    result = await install(registry, box, kind, name)
                    self.assertTrue(json.loads(result.model_content)["reused"])
                self.assertFalse((box.root / "workspace" / "node_modules").exists())
        self.assertEqual(len(self.installs), 2)

        async with new_turn("change").open("change") as box:
            self.assertTrue((await install(registry, box, "python", "missing")).is_error)
            self.assertEqual(json.loads((box.root / "python-packages" / "fixture").read_text()), ["example==1.0"])
            self.assertFalse((await install(registry, box, "python", "extra==2")).is_error)
            self.assertEqual(self.installs[-1], ["example==1.0", "extra==2"])
            self.assertFalse((await install(registry, box, "python", "example==3")).is_error)
        async with new_turn("check").open("check") as box:
            self.assertEqual(json.loads((box.root / "python-packages" / "fixture").read_text()), ["example==3", "extra==2"])

    async def test_fresh_sessions_only_share_explicit_pins_and_never_share_writes(self):
        import asyncio

        async def request(key, spec):
            registry = ToolRegistry()
            register_dependency_tool(registry)
            async with NativeSandboxFactory(session=key, owner=key).open(key) as box:
                self.assertFalse((box.root / "node_modules").exists())
                result = await install(registry, box, "node", spec)
                self.assertFalse(result.is_error, result.model_content)
                return json.loads(result.model_content)["reused"]

        hits = await asyncio.gather(*(request(k, "kleur@4.1.5") for k in "abc"))
        self.assertEqual(sum(hits), 2)
        self.assertEqual(len(self.installs), 1)
        self.assertFalse(await request("d", "kleur"))
        self.assertFalse(await request("e", "kleur"))
        self.assertEqual(len(self.installs), 3)
        async with NativeSandboxFactory(session="a", owner="parent").open("worker") as child:
            self.assertTrue((child.root / "node_modules").exists())
            self.assertIsNone(child.packages)
        async with NativeSandboxFactory().open("isolated") as other:
            self.assertFalse((other.root / "node_modules").exists())

    async def test_cache_miss_after_runtime_change_or_cleanup(self):
        from unittest.mock import patch
        registry = ToolRegistry()
        register_dependency_tool(registry)
        factory = NativeSandboxFactory(session="work", owner="one")
        async with factory.open("one") as box:
            self.assertFalse((await install(registry, box, "node", "kleur@4.1.5")).is_error)
        with patch("agent_cook.sandbox.native.packages._NODE_VERSION", "different"):
            self.assertEqual(NativeSandboxFactory(session="work", owner="two").packages.selected, {})
        target = factory.packages.location("node", factory.packages.selected["node"])
        target.rename(self.root / "cleared")
        async with NativeSandboxFactory(session="work", owner="three").open("three") as box:
            self.assertFalse((box.root / "node_modules").exists())
            self.assertFalse((await install(registry, box, "node", "kleur@4.1.5")).is_error)
        self.assertEqual(len(self.installs), 2)
