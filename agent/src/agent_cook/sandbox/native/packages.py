"""Native dependencies survive a run, without preserving a writable sandbox."""
import asyncio
import hashlib
import json
import platform
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from weakref import WeakValueDictionary

from agent_cook.sandbox.dependencies import NODE_PACKAGES, PYTHON_PACKAGES, package_specs, publish_packages
from agent_cook.sandbox.native.runtime import _NODE_VERSION, _REQUIREMENTS, _python_version, cache_directory
from agent_cook.sandbox.paths import is_link

DIRECTORIES = {"python": PYTHON_PACKAGES, "node": NODE_PACKAGES}
_locks = WeakValueDictionary()


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _pins(ecosystem, specs):
    if ecosystem == "python":
        return list(specs.values())
    return [name if version == "*" else f"{name}@{version}" for name, version in specs.items()]


def _pinned(ecosystem, value):
    return "==" in value if ecosystem == "python" else value != "*"


def merge(ecosystem, installed, requested):
    # Asking for a library by name alone should not undo an existing pin.
    result = dict(installed)
    for name, value in requested.items():
        if name not in result or _pinned(ecosystem, value):
            result[name] = value
    return result


def available(path):
    return path.is_dir() and not is_link(path.lstat())


def _copy(source, destination):
    # Never hard-link a task's writable files to a trusted installation or copy them back.
    with TemporaryDirectory(prefix="agent-cook-copy-", dir=destination.parent.parent) as work:
        staged = Path(work) / destination.name
        shutil.copytree(source, staged, symlinks=True)
        publish_packages(staged, destination)


async def materialize(source, destination):
    # TemporaryDirectory cleanup must not race a copy in a worker thread on cancellation.
    copy = asyncio.create_task(asyncio.to_thread(_copy, source, destination))
    try:
        await asyncio.shield(copy)
    except asyncio.CancelledError:
        await asyncio.gather(copy, return_exceptions=True)
        raise


class SessionPackages:
    def __init__(self, key: str):
        self.root = cache_directory() / "packages-v1"
        self.session = self.root / "sessions" / _digest(key)
        self.runtime = {"node": _NODE_VERSION,
                        "python": _python_version() + ":" + hashlib.sha256(_REQUIREMENTS.read_bytes()).hexdigest()}
        self.selected = {}
        for ecosystem in DIRECTORIES:
            try:
                raw = (self.session / ecosystem).read_text(encoding="utf-8")
                specs = package_specs(ecosystem, json.loads(raw))
                if available(self.location(ecosystem, specs)):
                    self.selected[ecosystem] = specs
            except (OSError, ValueError):
                continue  # A cleared cache or old runtime is an ordinary cache miss.

    def location(self, ecosystem, specs):
        # Only fully pinned requests can reuse another session's install. Unpinned
        # names retain the versions first resolved in this particular session.
        scope = "" if all(_pinned(ecosystem, v) for v in specs.values()) else self.session.name
        identity = [sys.platform, platform.machine(), ecosystem, self.runtime[ecosystem], scope, specs]
        return self.root / "sets" / _digest(json.dumps(identity, sort_keys=True))

    def lock(self, target):
        return _locks.setdefault((asyncio.get_running_loop(), target), asyncio.Lock())

    def select(self, ecosystem, specs):
        self.session.mkdir(parents=True, exist_ok=True, mode=0o700)
        with TemporaryDirectory(dir=self.session) as work:
            manifest = Path(work) / ecosystem
            manifest.write_text(json.dumps(_pins(ecosystem, specs)), encoding="utf-8")
            manifest.replace(self.session / ecosystem)
        self.selected[ecosystem] = specs

    def instructions(self):
        if not self.selected:
            return ""
        names = {kind: _pins(kind, specs) for kind, specs in self.selected.items()}
        return ("\nAlready installed in this session. Import these directly without reinstalling. "
                "Use install_dependencies only for missing packages or an explicit version change. "
                + json.dumps(names, sort_keys=True))
