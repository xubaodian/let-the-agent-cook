"""Stage official OAuth clients at build time. End users need neither Node nor a CLI."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

GH = "2.108.0"
WRANGLER = "4.176.0"
# Hashes from the three assets in github.com/cli/cli/releases/tag/v2.108.0.
ARCHIVES = {
    "darwin": ("macOS_arm64.zip", "1d64e18a3b08c9c22109179b4c7e71efee59851afdcf36a67f0dbedbb77dc509"),
    "win32": ("windows_amd64.zip", "fbf16c540c4c167fd0b55da15e52cd62ee47a36bdb54e3092583699eff301ef7"),
    "linux": ("linux_amd64.tar.gz", "09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e"),
}


def github(root):
    suffix, expected = ARCHIVES[sys.platform]
    url = f"https://github.com/cli/cli/releases/download/v{GH}/gh_{GH}_{suffix}"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=90) as response:
                data = response.read()
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(3)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Unexpected GitHub CLI archive digest")
    archive = io.BytesIO(data)
    exe = "gh.exe" if sys.platform == "win32" else "gh"
    wanted = {exe: root / exe, "LICENSE": root / "LICENSE-gh"}
    if suffix.endswith(".zip"):
        with zipfile.ZipFile(archive) as package:
            for name in package.namelist():
                if path := wanted.get(Path(name).name):
                    path.write_bytes(package.read(name))
    else:
        with tarfile.open(fileobj=archive, mode="r:gz") as package:
            for item in package:
                if item.isfile() and (path := wanted.get(Path(item.name).name)):
                    path.write_bytes(package.extractfile(item).read())
    (root / exe).chmod(0o755)
    if not (root / "LICENSE-gh").exists():
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/cli/cli/v{GH}/LICENSE", timeout=30) as response:
            (root / "LICENSE-gh").write_bytes(response.read())
    subprocess.run([root / exe, "auth", "login", "--help"], check=True, stdout=subprocess.DEVNULL)


def stage(root):
    root.mkdir(parents=True, exist_ok=True)
    github(root)
    # Install into a separate resource tree. No postinstall hooks, local projects or user tools.
    (root / "package.json").write_text('{"name":"agent-cook-publishing","private":true}')
    npm = shutil.which("npm.cmd" if sys.platform == "win32" else "npm")
    subprocess.run([npm, "install", "--prefix", str(root), "--no-audit", "--no-fund", "--no-bin-links",
                    "--ignore-scripts", "--include=optional", "--save-exact", f"wrangler@{WRANGLER}"], cwd=root, check=True)
    # Electron in Node mode passes [executable, script, ...args]. yargs otherwise
    # treats this as a packaged GUI app and parses the script as a subcommand.
    preload = root / "node-argv.cjs"
    preload.write_text('if (process.versions.electron && !process.defaultApp) {\n'
                       '  Object.defineProperty(process, "defaultApp", {value:true});\n}\n')
    main = root / "node_modules/wrangler/wrangler-dist/cli.js"
    command = ["node", "--require", preload, main]
    env = {**os.environ, "WRANGLER_SEND_METRICS": "false", "NO_COLOR": "1"}
    output = subprocess.check_output([*command, "login", "--scopes-list"], env=env, cwd=root)
    if not all(scope in output for scope in (b"workers_scripts:write", b"account:read")):
        raise ValueError("Wrangler does not support the required OAuth scopes")
    subprocess.run([*command, "auth", "token", "--help"], cwd=root, env=env, check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    stage(Path(__file__).resolve().parent / "engine" / "oauth")
