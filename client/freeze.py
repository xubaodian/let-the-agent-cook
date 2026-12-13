"""Assemble the same locked CLI payload used by the native installer."""
import json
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
