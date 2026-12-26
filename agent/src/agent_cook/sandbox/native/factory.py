import asyncio
import json
import os
import shutil
import sys
from collections.abc import Sequence
from contextlib import asynccontextmanager, nullcontext
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import Any

from agent_cook.sandbox.dependencies import (
    PYTHON_PACKAGES, installer_environment, npm_install_args, package_specs,
    publish_packages, python_install_args,
)
from agent_cook.sandbox.interface import CommandResult, SandboxError
from agent_cook.sandbox.limits import MAX_COMMAND_SECONDS, file_limit
from agent_cook.sandbox.native.executor import environment, execute
from agent_cook.sandbox.native.blender import blender_args, blender_runtime
from agent_cook.sandbox.native.office import office_executable
from agent_cook.sandbox.native.packages import DIRECTORIES, SessionPackages, available, materialize, merge
from agent_cook.sandbox.native.runtime import (
    chromium_runtime, node_runtime, npm_cli, python_runtime, run_installer, uv_executable,
)
from agent_cook.sandbox.paths import portable_path
from agent_cook.sandbox.worker.workspace import (
    Workspace, copy_file, list_files, read_file, search_files, snapshot_manifest, write_file,
)
from agent_cook.settings import DATA

_FILES = {
    "list_files": list_files, "search_files": search_files, "read_file": read_file,
    "write_file": write_file, "copy_file": copy_file,
}
_OFFICE_COMMANDS = ("soffice", "libreoffice", "soffice.com", "soffice.exe")


class NativeSandbox:
    def __init__(self, root: Path, packages: SessionPackages | None = None) -> None:
        self.packages = packages
        self.root = root.resolve(strict=True)
        workspace = self.root / "workspace"
        self.scratch = self.root / "scratch"
        workspace.mkdir()
        self.scratch.mkdir()
        self.workspace = Workspace(workspace)
        self._lock = asyncio.Lock()
        self._python: tuple[Path, tuple[Path, ...]] | None = None
        self._node: Path | None = None

    async def put_file(self, path: str, content: bytes, *, overwrite: bool = False) -> None:
        if len(content) > file_limit(path):
            raise SandboxError("The input file exceeds the per-file transfer limit.")
        async with self._lock:
            try:
                self.workspace.write_bytes(path, content, overwrite=overwrite)
            except (OSError, ValueError) as error:
                raise SandboxError(str(error)[:400]) from error

    async def get_file(self, path: str) -> bytes:
        async with self._lock:
            try:
                return self.workspace.read_bytes(path, file_limit(path))
            except (OSError, ValueError) as error:
                raise SandboxError(str(error)[:400]) from error

    async def export_file(self, path: str, target: Path | None = None) -> str:
        """Stream a regular local output into host staging, or only verify its digest."""
        stop = Event()

        def copy():
            digest = sha256()
            with self.workspace.open_file(path) as source:
                if target and os.fstat(source.fileno()).st_size > shutil.disk_usage(target.parent).free:
                    raise SandboxError("Not enough free space to export this file.")
                with target.open("xb") if target else nullcontext() as output:
                    while not stop.is_set() and (chunk := source.read(1024 * 1024)):
                        digest.update(chunk)
                        if output:
                            output.write(chunk)
            return digest.hexdigest()

        async with self._lock:
            task = asyncio.create_task(asyncio.to_thread(copy))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                stop.set()
                await asyncio.gather(task, return_exceptions=True)
                raise
            except (OSError, ValueError) as error:
                raise SandboxError(f"Cannot export '{path}'. Check the workspace file and free disk space.") from error

    async def _runtime(self, name: str) -> tuple[Path, tuple[Path, ...]]:
        binary = name.lower() if sys.platform == "win32" else name
        if binary in ("python", "python3", "python.exe", "python3.exe"):
            if self._python is None:
                self._python = await python_runtime()
            return self._python
        if binary in ("node", "node.exe"):
            if self._node is None:
                self._node = await asyncio.to_thread(node_runtime)
            prefix = self._node.parent if sys.platform == "win32" else self._node.parent.parent
            return self._node, (prefix,)
        if binary in ("blender", "blender.exe"):
            return blender_runtime()
        if binary in _OFFICE_COMMANDS:
            office = office_executable()
            if office is None:
                raise SandboxError("LibreOffice is unavailable. Run agent-cook setup-runtime to prepare it.")
            if sys.platform == "darwin":
                # NSBundle resolves the .app directory when soffice starts.
                return office, (office.parents[2],)
            if sys.platform == "win32":
                program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files")).resolve()
                if office.is_relative_to(program_files):
                    return office, ()
            # Debian and Ubuntu keep the system registry outside the LibreOffice program tree.
            config = (Path("/etc/fonts"), Path("/etc/libreoffice")) if sys.platform.startswith("linux") else ()
            return office, (office.parent.parent, *config)
        if sys.platform == "win32":
            system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
            programs = {
                "cmd": system / "cmd.exe", "cmd.exe": system / "cmd.exe",
                "powershell": system / "WindowsPowerShell/v1.0/powershell.exe",
                "powershell.exe": system / "WindowsPowerShell/v1.0/powershell.exe",
            }
            if binary in programs and programs[binary].is_file():
                return programs[binary], ()
        elif "/" not in binary and (path := shutil.which(binary, path="/usr/bin:/bin")):
            return Path(path), ()
        if name.startswith("./"):
            executable = self.workspace.root / portable_path(name)
            if executable.is_file() and executable.resolve().is_relative_to(self.workspace.root):
                return executable, ()
        raise SandboxError(
            "Use python, node, blender, a platform system command, or a workspace program prefixed with './'."
        )

    async def _execute(
        self, argv: Sequence[str], cwd: str, timeout: float, *, payload: bytes | None = None,
    ) -> CommandResult:
        if not argv or not argv[0] or not 0 < timeout <= MAX_COMMAND_SECONDS:
            raise SandboxError("Provide a program and a timeout within the command limit.")
        directory = self.workspace.directory_path(cwd)
        executable, reads = await self._runtime(argv[0])
        env = environment(self.scratch, (executable.parent,))
        prefix = [str(executable)]
        if self._python is not None and executable == self._python[0]:
            packages = self.root / PYTHON_PACKAGES
            if packages.is_dir():
                env["PYTHONPATH"] = str(packages)
        if sys.platform == "win32" and executable == self._node:
            # Node's realpath traversal starts at the drive root, outside the AppContainer's access.
            env["NODE_OPTIONS"] = "--preserve-symlinks --preserve-symlinks-main"
        program = argv[0].lower() if sys.platform == "win32" else argv[0]
        office_scratch = None
        if program in ("blender", "blender.exe"):
            argv = [program, *blender_args(argv[1:], self.workspace, directory, self.scratch, env)]
        if program in _OFFICE_COMMANDS:
            # Give the renderer a workspace profile distinct from the user's desktop session.
            prefix.append(f"-env:UserInstallation={(self.scratch / 'libreoffice').as_uri()}")
            env["SAL_USE_VCLPLUGIN"] = "svp"
            if sys.platform == "darwin":
                office_scratch = self.scratch
                env["OSL_SOCKET_PATH"] = str(office_scratch)
        return await execute(
            [*prefix, *argv[1:]], root=self.root, cwd=directory, reads=reads,
            env=env, timeout=timeout, payload=payload, office_scratch=office_scratch,
        )

    async def exec(
        self, argv: Sequence[str], *, cwd: str, timeout_seconds: float,
    ) -> CommandResult:
        async with self._lock:
            try:
                return await self._execute(argv, cwd, timeout_seconds)
            except (OSError, ValueError) as error:
                raise SandboxError(str(error)[:400]) from error

    async def _preview(self, arguments: dict[str, Any], timeout: float) -> dict[str, Any]:
        if "path" not in arguments or set(arguments) - {"path", "actions", "screenshot"}:
            raise SandboxError("Local Playwright takes a workspace HTML path. Use web_fetch for public webpages.")
        path = arguments["path"] = portable_path(arguments["path"])
        self.workspace.file_size(path)
        if shot := arguments.get("screenshot"):
            arguments["screenshot"] = portable_path(shot)
            if not shot.lower().endswith(".png"):
                raise SandboxError("Choose a .png screenshot path.")
        python, reads = await self._runtime("python")
        chromium = await chromium_runtime(python)
        program = DATA / "native/preview.py"
        env = environment(self.scratch, (python.parent,))
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(chromium)
        windows = sys.platform == "win32"
        if windows:
            # The controller launches the browser through the AppContainer helper.
            launcher = [sys.executable]
            if getattr(sys, "frozen", False):
                env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            else:
                launcher.extend(("-I", "-m", "agent_cook"))
            arguments["windows_launcher"] = launcher
            arguments["windows_scratch"] = str(self.scratch)
        result = await execute(
            [str(python), "-I", "-B", str(program)], root=self.root, cwd=self.workspace.root,
            reads=(*reads, chromium, program.parent), env=env, timeout=timeout, maximum=64 * 1024,
            payload=json.dumps(arguments, ensure_ascii=False).encode(), browser_controller=windows,
        )
        if result.timed_out or result.exit_code:
            output = result.stderr.strip()
            if len(output) > 3500:
                output = output[:2700] + "\n…\n" + output[-750:]
            raise SandboxError(f"Local Chromium preview failed (exit {result.exit_code}). {output}")
        return json.loads(result.stdout)

    async def _install(self, ecosystem, specifications, staging, downloads=None):
        if ecosystem == "python":
            uv = uv_executable()
            if uv is None:
                raise SandboxError("uv is needed to install Python packages. Re-run the Agent Cook installer.")
            python, _ = await self._runtime("python")
            argv = python_install_args(uv, python, staging, specifications, downloads)
        else:
            node, _ = await self._runtime("node")
            argv = npm_install_args(node, npm_cli(node), staging, specifications, downloads)
        env = installer_environment(staging, (Path(argv[0]).parent,))
        await run_installer(*argv, cwd=staging, env=env)

    async def _install_dependencies(self, ecosystem: str, packages: list[str]) -> dict[str, Any]:
        requested = package_specs(ecosystem, packages)
        name = DIRECTORIES[ecosystem]
        cache = self.packages
        if cache is None:
            with TemporaryDirectory(prefix="agent-cook-install-", dir=self.root.parent) as path:
                staging = Path(path).resolve()
                await self._install(ecosystem, requested, staging)
                publish_packages(staging / name, self.root / name)
            return {"installed": True}

        current = cache.selected.get(ecosystem, {})
        combined = merge(ecosystem, current, requested)
        if combined == current and available(self.root / name):
            return {"installed": True, "reused": True}
        target = cache.location(ecosystem, combined)
        async with cache.lock(target):
            reused = available(target)
            if not reused:
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with TemporaryDirectory(prefix=".install-", dir=target.parent) as path:
                    staged = Path(path).resolve()
                    await self._install(ecosystem, combined, staged, cache.root / ("downloads-" + ecosystem))
                    if not available(staged / name):
                        raise SandboxError("The package manager did not produce an installation.")
                    try:
                        (staged / name).rename(target)
                    except OSError:
                        if not available(target):  # A parallel CLI may have published first.
                            raise
        await materialize(target, self.root / name)
        cache.select(ecosystem, combined)
        return {"installed": True, "reused": reused}

    async def request(
        self, operation: str, arguments: dict[str, Any], *, timeout_seconds: float = 15,
    ) -> dict[str, Any]:
        async with self._lock:
            try:
                if operation == "snapshot_manifest":
                    return await asyncio.to_thread(snapshot_manifest, self.workspace)
                if tool := _FILES.get(operation):
                    return tool(self.workspace, **arguments)
                if operation == "run_hook":
                    return asdict(await self._execute(
                        ("python", "-I", "-c", arguments["source"]), ".", arguments["timeout_seconds"],
                        payload=json.dumps(arguments["payload"], ensure_ascii=False).encode(),
                    ))
                if operation == "playwright":
                    return await self._preview(dict(arguments), timeout_seconds)
                if operation == "install_dependencies":
                    limit = min(timeout_seconds, MAX_COMMAND_SECONDS)
                    try:
                        async with asyncio.timeout(limit):
                            return await self._install_dependencies(arguments["ecosystem"], arguments["packages"])
                    except TimeoutError as error:
                        raise SandboxError(f"The package installation exceeded {limit:g} seconds.") from error
            except (OSError, ValueError, TypeError, KeyError) as error:
                raise SandboxError(str(error)[:600]) from error
            raise SandboxError(f"The native workspace does not support {operation!r}.")

    async def probe(self, *, runtime: bool = False) -> None:
        if runtime:
            node, _ = await self._runtime("node")
            commands = (
                (
                    "python", "-I", "-B", "-c",
                    "import docx, numpy, openpyxl, pandas, PIL, playwright, pptx, pyarrow, pypdf, pypdfium2, "
                    "scipy, xlrd, xlsxwriter, yaml",
                ),
                ("node", str(npm_cli(node)), "--version"),
                ("soffice", "--headless", "--version"),
            )
        else:
            commands = (("cmd", "/d", "/c", "exit", "0"),) if sys.platform == "win32" else (("true",),)
        for argv in commands:
            result = await self.exec(argv, cwd=".", timeout_seconds=15 if runtime else 5)
            if result.exit_code or result.timed_out:
                raise SandboxError(
                    f"Native isolation probe failed for {argv[0]} (exit {result.exit_code}). {result.stderr.strip()[:400]}"
                )
        if runtime:
            await self.put_file("doctor.html", b"<title>Agent Cook</title><p>Workspace ready</p>")
            result = await self.request("playwright", {"path": "doctor.html"}, timeout_seconds=65)
            if result.get("title") != "Agent Cook":
                raise SandboxError("The native browser could not render the diagnostic page.")


class NativeSandboxFactory:
    supports_dependency_installation = True

    def __init__(self, *, session: str | None = None, owner: str | None = None):
        self.packages = SessionPackages(session) if session else None
        self.owner = owner

    @asynccontextmanager
    async def open(self, run_id: str):
        # LibreOffice's local socket name must fit within the macOS sockaddr_un limit.
        temporary_base = "/private/tmp" if sys.platform == "darwin" else None
        with TemporaryDirectory(prefix="agent-cook-", dir=temporary_base) as path:
            # Isolated team workers can use the parent's selection but cannot change it.
            box = NativeSandbox(Path(path), self.packages if self.owner == run_id else None)
            if self.packages:
                for ecosystem, specs in self.packages.selected.copy().items():
                    try:
                        await materialize(self.packages.location(ecosystem, specs), box.root / DIRECTORIES[ecosystem])
                    except OSError as error:
                        raise SandboxError(f"Could not restore {ecosystem} libraries: {error}") from error
            yield box

    async def probe(self, *, runtime: bool = False) -> None:
        async with self.open("doctor") as sandbox:
            await sandbox.probe(runtime=runtime)
