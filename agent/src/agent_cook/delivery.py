import os
import shutil
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from agent_cook.core.types import RunResult
from agent_cook.local_files import LocalTree, PortablePaths, portable_path
from agent_cook.sandbox.limits import TransferBudget


def _exported_files(result: RunResult) -> dict[str, str]:
    index = PortablePaths()
    files: dict[str, str] = {}
    for artifact in result.artifacts:
        path = PurePosixPath(portable_path(artifact.path))
        if len(path.parts) < 3 or path.parts[0] != f"{result.run_id}-artifacts":
            raise ValueError(f"Result '{artifact.path}' does not belong to this run's export.")
        relative = PurePosixPath(*path.parts[2:]).as_posix()
        index.add(relative)
        files[relative] = path.as_posix()
    return files


def publish_results(trace: Path, result: RunResult) -> Path | None:
    if not result.artifacts:
        return None
    source = LocalTree(trace.parent)
    root = source.root
    destination = root / f"{result.run_id}-results"
    if os.path.lexists(destination):
        raise FileExistsError(f"The results directory '{destination}' already exists.")

    with TemporaryDirectory(prefix=f".{result.run_id}-results-", dir=root) as staging:
        stage = Path(staging)
        for relative, exported in _exported_files(result).items():
            target = stage.joinpath(*PurePosixPath(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open_file(exported) as stream, target.open("xb") as output:
                shutil.copyfileobj(stream, output, length=1024 * 1024)
        stage.rename(destination)
    return destination


def result_snapshots(
    trace: Path, result: RunResult, *, omitted: set[str] | None = None,
) -> dict[str, bytes]:
    """Cache exported bytes for resume. A desktop export also lives in the artifact store."""
    source = LocalTree(trace.parent)
    budget = TransferBudget()
    snapshots = {}
    for relative, exported in _exported_files(result).items():
        limit = budget.available(relative)
        with source.open_file(exported) as stream:
            # Each submission was validated independently. Never turn their combined
            # size into a failed delivery or put an incomplete file in SQLite.
            if omitted is not None and os.fstat(stream.fileno()).st_size > limit:
                omitted.add(relative)
                continue
            data = stream.read(limit + 1)
        if not budget.accept(relative, len(data)):
            raise ValueError(f"Result '{relative}' exceeds the snapshot transfer limit.")
        snapshots[relative] = data
    return snapshots
