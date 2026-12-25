"""Inspect the installer the user actually downloads on each ephemeral CI runner."""
import asyncio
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
    if not status.get("taskRecovery"):
        raise RuntimeError("Installed engine lacks interrupted task recovery")
    oauth = engine.parent / "oauth"
    gh = oauth / ("gh.exe" if sys.platform == "win32" else "gh")
    wrangler = oauth / "node_modules/wrangler/wrangler-dist/cli.js"
    if not gh.is_file() or not wrangler.is_file() or not status.get("publish_oauth") or not status.get("chat_publication"):
        raise RuntimeError("Missing official OAuth clients or connection support")
    subprocess.run([gh, "auth", "login", "--help"], check=True, stdout=subprocess.DEVNULL, timeout=30)
    if sys.platform == "darwin":
        node = engine.parents[2] / "MacOS/Agent Cook Desktop"
    else:
        node = engine.parents[2] / ("Agent Cook Desktop.exe" if sys.platform == "win32" else "agent-cook-desktop")
    # Exercise Electron's Node runtime and Wrangler's OS-specific config lookup without a real account.
    sys.path.insert(0, str(RELEASE.parent.parent / "agent/src"))
    from agent_cook.server.publish_login import authorize, command
    os.environ.update(AGENT_COOK_OAUTH_NODE=str(node), AGENT_COOK_OAUTH_TOOLS=str(oauth))
    scopes = subprocess.check_output([*command("cloudflare"), "login", "--scopes-list"], timeout=50,
                                     env={**os.environ, "ELECTRON_RUN_AS_NODE": "1", "WRANGLER_SEND_METRICS": "false"})
    assert b"workers_scripts:write" in scopes
    profile = ('oauth_token = "offline-test"\nexpiration_time = "2099-01-01T00:00:00.000Z"\n'
               'refresh_token = "offline-refresh"\nscopes = ["account:read", "workers_scripts:write"]\n')
    if asyncio.run(authorize("cloudflare", profile=profile)).token != "offline-test":
        raise RuntimeError("Wrangler did not restore the isolated login")
    if not isinstance(status.get("chatEfforts"), dict):
        raise RuntimeError("Desktop engine is missing reasoning effort support")
    if status.get("protocol") != 1 or status.get("ready") != "port-v1":
        raise RuntimeError("Incompatible local engine")


def check_mac_app(app):
    # An intact Python payload alone does not prove the outer Electron bundle is valid.
    subprocess.run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app],
                   check=True, timeout=120)
    info = subprocess.run(["codesign", "--display", "--verbose=4", app], check=True,
                          stderr=subprocess.PIPE, text=True, timeout=30).stderr
    if os.environ.get("SIGNED") == "true":
        if "Authority=Developer ID Application:" not in info or "runtime" not in info:
            raise RuntimeError("Expected a hardened Developer ID Application build")
        subprocess.run(["xcrun", "stapler", "validate", app], check=True, timeout=90)
        subprocess.run(["spctl", "--assess", "--type", "execute", "--verbose=2", app],
                       check=True, timeout=120)
    elif "Signature=adhoc" not in info:
        raise RuntimeError("Expected an ad-hoc signature on the Mac preview")
    check(app / "Contents/Resources")
    with TemporaryDirectory() as profile:
        subprocess.run(["node", Path(__file__).with_name("mac-launch.mjs"),
                        app / "Contents/MacOS/Agent Cook Desktop", profile],
                       check=True, timeout=150)


def verify(target):
    if sys.platform == "darwin":
        dmg = RELEASE / "AgentCook-Desktop-macos-arm64.dmg"
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", target, dmg],
                       check=True, timeout=90)
        try:
            app, = target.glob("*.app")
            with TemporaryDirectory() as installed:
                copy = Path(installed) / app.name
                subprocess.run(["ditto", app, copy], check=True, timeout=90)
                check_mac_app(copy)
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
