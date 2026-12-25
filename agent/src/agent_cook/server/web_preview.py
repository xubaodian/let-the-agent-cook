"""Return only a delivery's web assets to the authenticated desktop broker.

No public HTTP server, extraction to disk, approval ticket or deployment.
"""
import asyncio
from secrets import token_hex

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from agent_cook.publishing.bundle import Bundle
from agent_cook.publishing.providers import asset_mime
from agent_cook.sandbox.limits import MAX_FILE_BYTES, MAX_SITE_ARCHIVE


def read_site(path):
    bundle = path.name.lower().endswith(".publish.zip")
    if not bundle and path.suffix.lower() not in (".htm", ".html"):
        raise ValueError("请选择单文件 HTML 或 .publish.zip 预览包。")
    limit = MAX_SITE_ARCHIVE if bundle else MAX_FILE_BYTES
    with path.open("rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("预览文件过大。")
    if bundle:
        return Bundle.decode(data).files
    return {"index.html": data}


def parts(files, boundary):
    for name, data in files.items():
        # Bundle validation excludes quotes, backslashes and control characters from paths.
        yield (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="asset"\r\n'
               f'Content-Type: {asset_mime(name)}\r\n\r\n').encode()
        for offset in range(0, len(data), 256 * 1024):
            yield data[offset:offset + 256 * 1024]
        yield b"\r\n"
    yield f"--{boundary}--\r\n".encode()


def mount(app, artifact_file):
    pending = asyncio.Semaphore(1)

    @app.get("/v1/runs/{run_id}/artifacts/{artifact_id}/web-preview")
    async def site_preview(run_id: str, artifact_id: str):
        path, _ = artifact_file(run_id, artifact_id)
        async with pending:
            try:
                files = await asyncio.to_thread(read_site, path)
            except (ValueError, OSError) as exc:
                raise HTTPException(422, str(exc) if isinstance(exc, ValueError) else "无法读取预览文件。") from None
        boundary = token_hex(24)
        return StreamingResponse(parts(files, boundary), media_type=f"multipart/form-data; boundary={boundary}",
                                 headers={"Content-Disposition": "attachment", "Cache-Control": "no-store",
                                          "X-Content-Type-Options": "nosniff"})
