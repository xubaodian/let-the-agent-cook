"""Validated, immutable desktop imports. Never extract an archive by path."""
import base64
import json
import re
import shutil
import stat
from io import BytesIO
from urllib.parse import urlsplit
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

import httpx

from agent_cook.extensions.frontmatter import read_frontmatter
from agent_cook.extensions.mcp import MCP_SCHEMA, read_servers
from agent_cook.extensions.plugins import load_plugins
from agent_cook.extensions.skills import SkillCatalog
from agent_cook.local_files import PortablePaths
from agent_cook.sandbox.paths import portable_path
from agent_cook.settings import SERVICE, _keyring

MAX_BYTES = 16 * 1024 * 1024
MAX_FILES = 512


async def github_archive(url):
    match = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+)(?:/tree/([\w.-]+)(?:/(.*))?)?/?", url)
    if not match:
        raise ValueError("请填写公开 GitHub 仓库或目录地址。")
    owner, repo, ref, subpath = match.groups()
    if any(p in (".", "..") for p in (owner, repo, ref)):
        raise ValueError("GitHub 地址无效。")
    uri = f"https://codeload.github.com/{owner}/{repo}/zip/{ref or 'HEAD'}"
    content = bytearray()
    async with httpx.AsyncClient(timeout=25, follow_redirects=False) as client:
        async with client.stream("GET", uri) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes(65536):
                content.extend(chunk)
                if len(content) > MAX_BYTES:
                    raise ValueError("仓库过大，请下载后导入单个目录。")
    return archive(bytes(content), subpath or "")


def archive(data, subpath=""):
    if len(data) > MAX_BYTES:
        raise ValueError("ZIP 最大 16 MiB。")
    try:
        with ZipFile(BytesIO(data)) as zipped:
            entries = [f for f in zipped.infolist() if not f.is_dir() and not f.filename.startswith("__MACOSX/")]
            if not entries or len(entries) > 10000:
                raise ValueError("请检查 ZIP 文件数量。")
            top = entries[0].filename.split("/")[0] + "/"
            prefix = top if all(f.filename.startswith(top) for f in entries) else ""
            if subpath:
                prefix += portable_path(subpath) + "/"
            files = {}
            size = 0
            for item in entries:
                path = portable_path(item.filename)
                if not path.startswith(prefix):
                    continue
                name = path[len(prefix):]
                size += item.file_size
                if (name in files or stat.S_ISLNK(item.external_attr >> 16) or size > MAX_BYTES
                        or len(files) >= MAX_FILES or item.flag_bits & 1):
                    raise ValueError("请移除重复文件、链接或加密内容，并检查包大小。")
                files[name] = zipped.read(item)
            return files
    except (BadZipFile, NotImplementedError, RuntimeError) as error:
        raise ValueError("请提供有效的 ZIP 文件。") from error


def unpack(body):
    if "zip" in body:
        return archive(base64.b64decode(body["zip"], validate=True))
    if "markdown" in body:
        return {"SKILL.md": body["markdown"].encode("utf8")}
    if "mcpServers" in body:
        return {"mcp.json": json.dumps({"$schema": MCP_SCHEMA, "mcpServers": body["mcpServers"]}).encode()}
    return {p: base64.b64decode(b, validate=True) for p, b in body["files"].items()}


def remove_secret(key):
    if key:
        try:
            _keyring().delete_password(SERVICE, key)
        except Exception:
            pass


def stage(root, files):
    if not files or len(files) > MAX_FILES or sum(map(len, files.values())) > MAX_BYTES:
        raise ValueError("每个包最多 512 个文件，共 16 MiB。")
    kind = "plugins" if "plugin.json" in files else "skills" if "SKILL.md" in files else "mcp"
    if kind == "mcp" and set(files) != {"mcp.json"}:
        raise ValueError("请直接选择包含 SKILL.md 或 plugin.json 的目录。")
    ident = uuid4().hex
    target = root / "packages" / ident
    target.mkdir(parents=True, mode=0o700)
    key = None
    try:
        folder = target
        if kind == "skills":
            name = read_frontmatter(BytesIO(files["SKILL.md"])).get("name")
            if not isinstance(name, str) or not re.fullmatch("[a-z0-9-]{1,64}", name):
                raise ValueError("请检查 Skill 的 name。")
            folder = target / portable_path(name)
        secrets = {}
        if "mcp.json" in files:
            config = json.loads(files["mcp.json"])
            servers = read_servers(target, config)
            if not servers:
                raise ValueError("请至少配置一个 MCP 服务。")
            for server in servers:
                if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", server.name):
                    raise ValueError("MCP 名称仅支持字母、数字、点、下划线和连字符。")
                if server.config["type"] == "streamable-http":
                    endpoint = urlsplit(server.config["url"])
                    if endpoint.query or endpoint.fragment or (
                        endpoint.scheme != "https" and endpoint.hostname not in ("localhost", "127.0.0.1", "::1")
                    ):
                        raise ValueError("MCP 请使用 HTTPS 或本机地址，凭据请放入 headers。")
                for field in ("env", "headers"):
                    if server.config.get(field):
                        secrets[server.name] = {field: server.config.pop(field)}
            files["mcp.json"] = json.dumps({"$schema": MCP_SCHEMA, "mcpServers": config["mcpServers"]}).encode()
        paths = PortablePaths()
        for rel, content in files.items():
            if portable_path(rel) != rel or any(part in (".git", ".env") for part in rel.split("/")):
                raise ValueError("请检查包内路径，移除 .git 和 .env。")
            paths.add(rel)
            file = folder / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        if kind == "plugins":
            plugin, = load_plugins((target,))
            name = plugin.name
            if plugin.skills_dir:
                SkillCatalog((plugin.skills_dir,))
        elif kind == "skills":
            SkillCatalog((target,), (name,))
        else:
            name = servers[0].name
        if secrets:
            key = "mcp-" + ident
            try:
                _keyring().set_password(SERVICE, key, json.dumps(secrets))
            except Exception as exc:
                raise ValueError("无法保存 MCP 凭据，请先解锁系统凭据库。") from exc
        return {"id": ident, "name": name, "kind": kind, "key": key}
    except Exception:
        remove_secret(key)
        shutil.rmtree(target, ignore_errors=True)
        raise
