"""Assemble the same locked CLI payload used by the native installer."""
import json
import os
import re
import time
import urllib.request
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "agent" / "installers"))
from build import VERSION, freeze

with tempfile.TemporaryDirectory() as work:
    destination = HERE / "engine"
    payload = freeze(Path(work), f"ghcr.io/xubaodian/agent-cook-sandbox:v{VERSION}", None, None)
    shutil.copytree(payload, destination, symlinks=True)
    executable = destination / ("agent-cook.exe" if sys.platform == "win32" else "agent-cook")
    data = subprocess.check_output([executable, "__desktop"], input=b'{"action":"status"}', timeout=60)
    assert json.loads(data)["protocol"] == 1
    # Exercise the bundled trust store, network client and RSA key parser.
    # Provider availability is external to the build. Never print key material.
    raw = subprocess.check_output([executable, "__desktop"], input=b'{"action":"checkPublicKeys"}', timeout=60)
    result = json.loads(raw)
    if "error" in result:
        print("Public JWKS endpoint unavailable during packaging:", result["error"])
    else:
        assert result["rs256"]
        print("Bundled ChatGPT RS256 public key check passed")

# Exercise the real PyInstaller payload, including dynamic imports and migrations.
# No POST to a model, workspace download or connector account is required.
with tempfile.TemporaryDirectory(prefix="Cook first launch ") as folder:
    log = Path(folder) / "startup.log"
    with log.open("wb") as stream:
        process = subprocess.Popen(
            [executable, "serve", "--local", "--port", "0", "--data-dir", folder],
            env={**os.environ, "OPENROUTER_API_KEY": "fixture-only", "OPENROUTER_MODEL": "fixture/model",
                 "AGENT_COOK_SERVER_TOKEN": "fixture-local", "AGENT_COOK_DESKTOP_READY": "port-v1", "PYTHONUTF8": "1"},
            cwd=folder, stdin=subprocess.DEVNULL, stderr=stream, stdout=stream,
        )
    try:
        for _ in range(300):
            text = log.read_text(errors="replace")
            address = re.search(r"^COOK_READY (\d+)$", text, re.MULTILINE)
            if address:
                break
            if process.poll() is not None:
                raise RuntimeError(text)
            time.sleep(0.2)
        if not address:
            raise TimeoutError(text)
        for route in ("models", "sessions", "personal", "schedules"):
            request = urllib.request.Request("http://127.0.0.1:" + address[1] + "/v1/" + route,
                                             headers={"Authorization": "Bearer fixture-local"})
            with urllib.request.urlopen(request, timeout=10) as response:
                assert response.status == 200
                json.load(response)
    finally:
        process.terminate()
        process.wait(timeout=20)

# Pin and verify both providers' official login tools in the desktop payload.
from oauth_tools import stage
stage(destination / "oauth")
