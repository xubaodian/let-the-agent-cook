"""Incremental, private snapshots of task files. Never copy the sandbox root or installed tools."""
import asyncio
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from agent_cook.local_files import PortablePaths
from agent_cook.sandbox.interface import SandboxError
from agent_cook.sandbox.limits import MAX_SCAN_ENTRIES, MAX_SITE_ARCHIVE, MAX_SITE_EXPANDED, file_limit
from agent_cook.sandbox.paths import portable_path

_SKIP = frozenset({".git", ".venv", "__pycache__", "node_modules"})


async def _manifest(sandbox):
    try:
        result = await sandbox.request("snapshot_manifest", {}, timeout_seconds=10)
        if "files" in result:
            return result["files"], result["truncated"]
    except SandboxError:
        pass
    # Older worker images only support the paginated listing.
    files, cursor = [], None
    while True:
        page = await sandbox.request("list_files", {
            "recursive": True, "kind": "file", "max_results": 200, "cursor": cursor,
        }, timeout_seconds=10)
        files.extend((entry["path"], None, None) for entry in page["entries"])
        next_cursor = page.get("next_cursor")
        if not next_cursor or len(files) >= MAX_SCAN_ENTRIES:
            return files, page["truncated"]
        if cursor and next_cursor <= cursor:
            raise ValueError("Invalid workspace cursor.")
        cursor = next_cursor


@dataclass
class WorkspaceSnapshot:
    # Ordinary input files are already durable. Only their edits/deletions need storing.
    inputs: dict[str, bytes]
    protected: set[str] = field(default_factory=set)
    stamps: dict = field(default_factory=dict)
    stored: dict[str, int] = field(default_factory=dict)
    removed: set[str] = field(default_factory=set)
    partial: bool = False

    def allowed(self, name):
        return name not in self.protected and not _SKIP.intersection(PurePosixPath(name).parts)

    def exclude_mounts(self, files):
        self.protected.update(files.keys() - self.inputs.keys())

    async def capture(self, sandbox):
        changes = {}
        seen = set()
        paths = PortablePaths()
        try:
            async with asyncio.timeout(45):
                entries, incomplete = await _manifest(sandbox)
                # Count bytes already persisted too, including stale files during a partial scan.
                free = {False: MAX_SITE_EXPANDED, True: MAX_SITE_ARCHIVE}
                for path, length in self.stored.items():
                    free[path.lower().endswith(".publish.zip")] -= length
                if len(entries) > MAX_SCAN_ENTRIES:
                    incomplete = True
                for name, size, stamp in entries[:MAX_SCAN_ENTRIES]:
                    try:
                        if portable_path(name) != name or not self.allowed(name):
                            continue
                        paths.add(name)
                        seen.add(name)
                        if stamp is not None and self.stamps.get(name) == stamp:
                            continue
                        archive = name.lower().endswith(".publish.zip")
                        previous = self.stored.get(name, 0)
                        limit = min(file_limit(name), free[archive] + previous)
                        if size is not None and (size < 0 or size > file_limit(name) or
                                                 (size > limit and name not in self.inputs)):
                            raise ValueError
                        data = await sandbox.get_file(name)
                        if data == self.inputs.get(name):
                            if name in self.stored or name in self.removed:
                                changes[name] = None
                            self.stored.pop(name, None)
                            free[archive] += previous
                        else:
                            if len(data) > limit or (name not in self.stored and len(self.stored) >= MAX_SCAN_ENTRIES):
                                raise ValueError
                            changes[name] = data
                            self.stored[name] = len(data)
                            free[archive] += previous - len(data)
                        self.stamps[name] = stamp
                        self.removed.discard(name)
                    except (OSError, ValueError, SandboxError):
                        incomplete = True
                if not incomplete:
                    for name in (self.stored.keys() | self.inputs.keys()) - seen - self.removed:
                        if self.allowed(name):
                            self.stored.pop(name, None)
                            self.stamps.pop(name, None)
                            if name in self.inputs:
                                self.removed.add(name)
                            changes[name] = None
                self.partial = bool(incomplete)
        except (OSError, ValueError, KeyError, TypeError, SandboxError, TimeoutError):
            self.partial = True
        return changes
