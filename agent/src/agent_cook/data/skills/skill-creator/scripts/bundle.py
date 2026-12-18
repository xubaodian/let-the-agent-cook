"""Validate and bundle a draft in the task workspace. No access to the active registry."""
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from quick_validate import validate_skill


def bundle(root: Path):
    if root.is_symlink():
        raise ValueError("Do not bundle links")
    paths = sorted(root.rglob("*"))
    if len(paths) > 512 or any(p.is_symlink() or p.name.startswith(".") or
                              p.name in ("mcp.json", "plugin.json", "__pycache__") for p in paths):
        raise ValueError("Remove links, hidden files, caches or unrelated manifests")
    valid, why = validate_skill(root)
    if not valid:
        raise ValueError(why)
    files = [p for p in paths if p.is_file()]
    if sum(p.stat().st_size for p in files) > 16 * 1024 * 1024:
        raise ValueError("Draft exceeds 16 MiB")
    with ZipFile(root.name+".skill.zip", "x", ZIP_DEFLATED) as out:
        for file in files:
            out.write(file, file.relative_to(root.parent))


if __name__ == "__main__":
    bundle(Path(sys.argv[1]))
