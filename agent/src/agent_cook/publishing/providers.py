"""Fixed provider origins. Never use an artifact's URLs with a credential."""
import asyncio
import base64
import json
import mimetypes
import re
from hashlib import sha256

import httpx

from .bundle import Bundle, image_type


async def request(client, method, url, token, *, missing=False, **kwargs):
    response = await client.request(method, url, headers={"Authorization": "Bearer " + token}, **kwargs)
    if missing and response.status_code == 404:
        return None
    if not response.is_success:
        service = "GitHub" if url.startswith("https://api.github.com/") else "Cloudflare"
        raise ValueError(f"{service} 请求失败（HTTP {response.status_code}），请检查账号、权限和项目设置。")
    return response.json()


def asset_mime(path: str) -> str:
    # Avoid OS-specific registry mappings for executable browser assets.
    suffix = path.rsplit(".", 1)[-1].lower()
    return {"js": "text/javascript", "mjs": "text/javascript", "html": "text/html",
            "css": "text/css", "wasm": "application/wasm", "glb": "model/gltf-binary",
            "gltf": "model/gltf+json", "ktx2": "image/ktx2", "json": "application/json",
            "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}.get(
                suffix) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def asset_key(path: str, data: bytes) -> str:
    # Keep previous revisions' keys without retaining a second copy of the entire site.
    digest = sha256()
    view = memoryview(data)
    block = 3 * 256 * 1024
    for offset in range(0, len(data), block):
        digest.update(base64.b64encode(view[offset:offset + block]))
    digest.update(path.rsplit(".", 1)[-1].encode())
    return digest.hexdigest()[:32]


async def deploy(client: httpx.AsyncClient, account: str, token: str, name: str, files: dict[str, bytes]):
    root = f"https://api.cloudflare.com/client/v4/accounts/{account}/workers"
    script = "/scripts/" + name

    async def cloud(method, path, bearer=token, **kwargs):
        result = await request(client, method, root + path, bearer, **kwargs)
        if not result.get("success"):
            raise ValueError("Cloudflare 未确认操作，请检查 Workers 权限。")
        return result["result"]

    domain = (await cloud("GET", "/subdomain")).get("subdomain", "")
    if not domain or not re.fullmatch("[a-z0-9-]{1,63}", domain):
        raise ValueError("请先在 Cloudflare Workers 控制台注册 workers.dev 子域。")
    manifest, parts = {}, {}
    for path, data in files.items():
        key = await asyncio.to_thread(asset_key, path, data)
        manifest["/" + path] = {"hash": key, "size": len(data)}
        parts[key] = (data, asset_mime(path))
    session = await cloud("POST", script + "/assets-upload-session", json={"manifest": manifest})
    completion = session["jwt"]
    for bucket in session["buckets"]:
        # Respect provider-assigned buckets, including deduplication of unchanged assets.
        batch = {}
        for key in bucket:
            if key not in parts:
                raise ValueError("Cloudflare 请求了清单外的资源。")
            data, mime = parts[key]
            batch[key] = (key, await asyncio.to_thread(base64.b64encode, data), mime)
        uploaded = await cloud("POST", "/assets/upload?base64=true", session["jwt"], files=batch)
        batch.clear()
        completion = uploaded.get("jwt")
    if not completion:
        raise ValueError("Cloudflare 静态资源上传未完成。")
    metadata = {"assets": {"jwt": completion, "config": {"html_handling": "auto-trailing-slash"}}}
    await cloud("PUT", script, files={"metadata": (None, json.dumps(metadata), "application/json")})
    await cloud("POST", script + "/subdomain", json={"enabled": True, "previews_enabled": False})
    return f"https://{name}.{domain}.workers.dev/"


async def verify(client, address, expected):
    # Public origin. No bearer, no provider redirect, no unbounded response body.
    for wait in (0, 1, 2, 4):
        if wait:
            await asyncio.sleep(wait)
        try:
            async with client.stream("GET", address, headers={"Cache-Control": "no-cache"}) as response:
                if response.status_code != 200:
                    continue
                body = bytearray()
                async for piece in response.aiter_bytes():
                    body.extend(piece)
                    if len(body) > len(expected):
                        break
                if body == expected:
                    return True
        except httpx.HTTPError:
            continue
    return False


async def listing_status(client, repo: str, slug: str, revision: str):
    # Only claim inclusion after a public Pages response for the exact version.
    owner, name = repo.lower().split("/")
    host = owner + ".github.io"
    base = "/" if name == host else "/" + repo.split("/")[1] + "/"
    url = f"https://{host}{base}works/{slug}/"
    try:
        async with client.stream("GET", url, timeout=10) as response:
            if response.status_code == 200:
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 1024 * 1024:
                        break
                if f'data-revision="{revision}"'.encode() in data:
                    return {"status": "listed", "detail": url}
    except httpx.HTTPError:
        pass
    return {"status": "merged"}


async def gallery(client, repo: str, token: str, work: Bundle, url: str, revision: str, *, remove=False):
    """Propose only a raster cover and a validated record. Never push to the default branch."""
    root = "https://api.github.com/repos/" + repo
    owner = repo.split("/")[0]

    async def github(method, path, **kwargs):
        return await request(client, method, root + path, token, **kwargs)

    path = "site/src/content/works/" + work.slug + ".json"
    ext = image_type(work.cover)
    cover = f"covers/{work.slug}.{ext}"
    record = {"kind": work.kind, "title": work.title, "summary": work.summary, "cover": cover,
              "launchUrl": url, "revision": revision}
    default = (await github("GET", ""))["default_branch"]
    base = await github("GET", "/commits/" + default)
    existing = await github("GET", "/contents/" + path, params={"ref": base["sha"]}, missing=True)
    old_cover = None
    if existing:
        prior = json.loads(base64.b64decode(existing["content"]))
        if prior.get("launchUrl") != url:
            raise ValueError("同名展品属于其他发布地址，请换一个短名。")
        if not remove and prior.get("revision") == revision:
            return await listing_status(client, repo, work.slug, revision)
        old_cover = prior.get("cover")
        for field in ("order", "featured"):
            if field in prior:
                record[field] = prior[field]
    elif remove:
        return {"status": "absent"}
    action = "remove" if remove else "add"
    branch = f"showcase/{work.slug}-{action}-{revision[:10]}-{base['sha'][:8]}"
    pulls = await github("GET", "/pulls", params={"head": owner + ":" + branch, "state": "open"})
    if pulls:
        return {"status": "pending", "pr": pulls[0]["html_url"]}
    ref = await github("GET", "/git/ref/heads/" + branch, missing=True)
    subject = ("下架作品 " if remove else "收录作品 ") + work.slug
    if not ref:
        entry = {"type": "blob", "mode": "100644"}
        changes = [{**entry, "path": path, **({"sha": None} if remove else
                    {"content": json.dumps(record, indent=2, ensure_ascii=False) + "\n"})}]
        if old_cover and (remove or old_cover != cover) and re.fullmatch(
                r"covers/" + re.escape(work.slug) + r"\.(png|jpg|webp)", old_cover):
            changes.append({**entry, "path": "site/public/" + old_cover, "sha": None})
        if not remove:
            blob = await github("POST", "/git/blobs", json={
                "content": base64.b64encode(work.cover).decode(), "encoding": "base64"})
            changes.append({**entry, "path": "site/public/" + cover, "sha": blob["sha"]})
        tree = await github("POST", "/git/trees", json={"base_tree": base["commit"]["tree"]["sha"], "tree": changes})
        commit = await github("POST", "/git/commits", json={
            "message": subject, "tree": tree["sha"], "parents": [base["sha"]]})
        await github("POST", "/git/refs", json={"ref": "refs/heads/" + branch, "sha": commit["sha"]})
    pr = await github("POST", "/pulls", json={"title": subject, "head": branch, "base": default,
                                             "body": f"Agent Cook · {url}\n\n版本 `{revision}`"})
    result = {"status": "pending", "pr": pr["html_url"]}
    if not ref and not remove:
        result["_created"] = (pr.get("number"), branch, default, commit["sha"], [c["path"] for c in changes])
    return result
