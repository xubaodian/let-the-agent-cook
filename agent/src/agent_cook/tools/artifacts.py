import mimetypes
from collections.abc import Iterable
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent_cook.local_files import PortablePaths, portable_path
from agent_cook.protocol.artifacts import ArtifactRef
from agent_cook.sandbox.interface import Sandbox, SandboxError
from agent_cook.sandbox.limits import TransferBudget
from agent_cook.tools.spec import SubmittedFile, ToolError

SUBMIT_RESULTS = "submit_results"


async def stale_submissions(sandbox: Sandbox, files: Iterable[SubmittedFile]) -> list[str]:
    stale = []
    stream = getattr(sandbox, "export_file", None)
    for file in files:
        try:
            digest = (await stream(file.workspace_path) if stream else
                      sha256(await sandbox.get_file(file.workspace_path)).hexdigest())
        except SandboxError:
            stale.append(file.workspace_path)
        else:
            if digest != file.sha256:
                stale.append(file.workspace_path)
    return stale


class ArtifactExporter:
    """Publish a complete batch of explicitly selected workspace files."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    async def export(self, sandbox: Sandbox, paths: list[str]) -> tuple[ArtifactRef, ...]:
        return tuple(file.artifact for file in await self.submit(sandbox, paths))

    async def submit(self, sandbox: Sandbox, paths: list[str]) -> tuple[SubmittedFile, ...]:
        try:
            selected = [portable_path(path) for path in paths]
            index = PortablePaths()
            for path in selected:
                index.add(path)
        except ValueError as error:
            raise ToolError(str(error)) from error
        if len(selected) != len(set(selected)):
            raise ToolError("List each result file once.")
        if not selected:
            raise ToolError("Provide at least one result file.")

        self._directory.mkdir(parents=True, exist_ok=True)
        submission = uuid4().hex
        destination = self._directory / submission
        budget = TransferBudget()
        stream = getattr(sandbox, "export_file", None)
        files = []
        with TemporaryDirectory(prefix=".pending-", dir=self._directory) as staging:
            stage = Path(staging)
            for index, path in enumerate(selected, 1):
                target = stage.joinpath(*PurePosixPath(path).parts)
                if not target.is_relative_to(stage):
                    raise ToolError("The result path is not valid on this host.")
                target.parent.mkdir(parents=True, exist_ok=True)
                if stream:
                    digest = await stream(path, target)
                else:
                    data = await sandbox.get_file(path)
                    if not budget.accept(path, len(data)):
                        raise ToolError("The result batch exceeds the export limit. Submit fewer files.")
                    with target.open("xb") as output:
                        output.write(data)
                    digest = sha256(data).hexdigest()
                artifact = ArtifactRef(
                    id=f"{submission}-{index}",
                    path=(PurePosixPath(self._directory.name) / submission / path).as_posix(),
                    media_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
                )
                files.append(SubmittedFile(path, digest, artifact))
            stage.rename(destination)
        return tuple(files)
