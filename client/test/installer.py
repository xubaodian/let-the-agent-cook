"""Inspect the installer the user actually downloads on each ephemeral CI runner."""
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

RELEASE = Path(__file__).resolve().parents[1] / "release"


def check(root, binary="agent-cook"):
    engines = [p for p in root.rglob(binary) if p.parent.name == "engine"]
    if len(engines) != 1:
        raise RuntimeError(f"Expected one desktop engine, found {engines}")
    engine = engines[0]
    if not (engine.parent.parent / "app.asar").is_file():
        raise RuntimeError("Desktop UI missing from installed app")
    result = subprocess.run([engine, "__desktop"], input=b'{"action":"status"}',
                            cwd=root, stdout=subprocess.PIPE, check=True, timeout=60)
    status = json.loads(result.stdout)
    if status.get("protocol") != 1 or status.get("ready") != "port-v1":
        raise RuntimeError("Incompatible local engine")


def verify(target):
    if sys.platform == "darwin":
        dmg = RELEASE / "AgentCook-Desktop-macos-arm64.dmg"
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", target, dmg],
                       check=True, timeout=90)
        try:
            app, = target.glob("*.app")
            check(app / "Contents/Resources")
        finally:
            subprocess.run(["hdiutil", "detach", target], check=True, timeout=60)
    elif sys.platform == "win32":
        setup = RELEASE / "AgentCook-Desktop-windows-x64.exe"
        # NSIS requires an unquoted /D at the end of the command line.
        location = target / "Agent Cook Desktop"
        subprocess.run(f'"{setup}" /S /D={location}', check=True, timeout=150)
        if not (location / "Agent Cook Desktop.exe").is_file():
            raise RuntimeError("Desktop executable not installed")
        check(location / "resources", "agent-cook.exe")
    elif sys.platform.startswith("linux") and platform.machine() == "x86_64":
        package = RELEASE / "AgentCook-Desktop-ubuntu-amd64.deb"
        subprocess.run(["dpkg-deb", "--extract", package, target], check=True)
        if not list((target / "usr/share/applications").glob("*.desktop")):
            raise RuntimeError("Desktop entry missing")
        check(target / "opt")
    else:
        raise RuntimeError("Unsupported installer target")


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Installer verification requires an isolated CI runner.")
    with TemporaryDirectory() as directory:
        verify(Path(directory))
