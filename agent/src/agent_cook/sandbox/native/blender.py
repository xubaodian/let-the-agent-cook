"""Optional headless Blender. Never launch the user's interactive profile."""
import os
import re
import sys
from pathlib import Path
from typing import Sequence

from agent_cook.sandbox.interface import SandboxError
from agent_cook.sandbox.paths import portable_path

DOWNLOAD = "https://www.blender.org/download/"


def find_blender() -> Path | None:
    """Only look in application locations, never in task-controlled PATH or cwd."""
    if sys.platform == "darwin":
        candidates = [base / "Blender.app/Contents/MacOS/Blender"
                      for base in (Path("/Applications"), Path.home() / "Applications")]
    elif sys.platform == "win32":
        base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"
        candidates = sorted(base.glob("Blender */blender.exe"),
                            key=lambda p: tuple(map(int, re.findall(r"\d+", p.parent.name))), reverse=True)
    else:
        candidates = [Path("/usr/bin/blender"), Path("/opt/blender/blender")]
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def blender_runtime() -> tuple[Path, tuple[Path, ...]]:
    program = find_blender()
    if program is None:
        raise SandboxError(f"未找到 Blender。请从 {DOWNLOAD} 安装到系统应用目录后重新检查。")
    if sys.platform == "darwin":
        return program, (program.parents[2],)
    if sys.platform.startswith("linux"):
        # Debian and Ubuntu link liblapack and libblas through /etc/alternatives.
        # Bubblewrap mounts only these system directories read-only if present.
        roots = (Path("/etc/alternatives"), Path("/etc/fonts"))
        if program.parent == Path("/opt/blender"):
            roots += (program.parent,)
        return program, roots
    # Windows Program Files is readable by AppContainer.
    return program, ()


def blender_args(args: Sequence[str], workspace, directory: Path, scratch: Path, env: dict) -> list[str]:
    if list(args) == ["--version"]:
        return ["--version"]
    if args and args[0] in ("-b", "--background"):
        args = args[1:]
    if len(args) < 2 or args[0] not in ("-P", "--python") or (len(args) > 2 and args[2] != "--"):
        raise SandboxError("Use blender --version or blender --background --python scene.py [-- script arguments].")
    script = directory / portable_path(args[1])
    if script.suffix.lower() != ".py":
        raise SandboxError("Blender requires a workspace .py script.")
    workspace.file_size(script.relative_to(workspace.root).as_posix())
    env.update(BLENDER_USER_RESOURCES=str(scratch / "blender"), XDG_CACHE_HOME=str(scratch / "cache"),
               XDG_CONFIG_HOME=str(scratch / "config"), PYTHONNOUSERSITE="1")
    return ["--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
            "--python", str(script), *args[2:]]


async def check_blender(factory) -> dict:
    """Exercise the real sandbox, bundled Python and glTF exporter on a throwaway cube."""
    async with factory.open("blender-check") as box:
        await box.put_file("probe.py", (
            "import bpy, os\n"
            "print('COOK_BLENDER', bpy.app.version_string, flush=True)\n"
            "bpy.ops.export_scene.gltf(filepath=os.path.abspath('probe.glb'), export_format='GLB')\n"
        ).encode())
        result = await box.exec(["blender", "--background", "--python", "probe.py"], cwd=".", timeout_seconds=60)
        if result.timed_out:
            raise SandboxError("Blender 自检超时。请先打开一次 Blender，再重新检查。")
        if result.exit_code:
            detail = "\n".join(s.strip()[-350:] for s in (result.stdout, result.stderr) if s.strip())
            raise SandboxError(f"Blender 隔离导出失败（退出码 {result.exit_code}），请检查本机隔离与 glTF 2.0 导出组件。{detail}")
        if not (await box.get_file("probe.glb")).startswith(b"glTF"):
            raise SandboxError("Blender 未导出有效 GLB，请检查 glTF 2.0 导出组件。")
        version = re.search(r"^COOK_BLENDER ([^\r\n]{1,50})", result.stdout, re.M)
        return {"ready": True, "version": version[1] if version else ""}
