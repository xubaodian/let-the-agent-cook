"""Authenticated, service-scoped extension API."""
import asyncio
import json

import httpx
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from agent_cook.extensions.mcp import inspect_tools
from agent_cook.extensions.packages import MAX_BYTES, github_archive, unpack


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skills: list[str] = Field(default_factory=list, max_length=512)
    plugins: list[str] = Field(default_factory=list, max_length=128)
    mcp_tools: list[str] = Field(default_factory=list, max_length=512)
    versions: dict[str, str] | None = None


class Probe(BaseModel):
    name: str
    revision: str
    confirmed: bool = False


def snapshot(manager, choice):
    if manager is None:
        raise HTTPException(409, "当前服务没有启用扩展管理。")
    try:
        return manager.snapshot(choice.model_dump(exclude_none=True))
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def mount(app, manager, store):
    def scope(project, session):
        with store.connection() as db:
            if session:
                row = db.execute("SELECT project_id FROM sessions WHERE id=?", (session,)).fetchone()
                if not row:
                    raise HTTPException(404, "找不到会话。")
                project = row["project_id"]
            if project and not db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
                raise HTTPException(404, "找不到项目。")
        return project, session

    @app.get("/v1/extensions")
    async def catalog(project: str = "", session: str = ""):
        return manager.public(*scope(project, session))

    @app.put("/v1/extensions")
    async def save(body: Choice | None = None, project: str = "", session: str = ""):
        project, session = scope(project, session)
        key = f"session/{session}" if session else f"project/{project}" if project else "global"
        scopes = manager.state.setdefault("scopes", {})
        if body is None:
            scopes.pop(key, None)
        else:
            scopes[key] = snapshot(manager, body)
        try:
            manager.save()
        except ValueError as error:
            raise HTTPException(409, "扩展设置已变化，请刷新后重新选择。") from error
        return manager.public(project, session)

    @app.post("/v1/extensions/test")
    async def test(body: Probe):
        name = body.name
        if name not in manager.servers or body.revision != manager.revision(name) or not body.confirmed:
            raise HTTPException(409, "请核对最新的服务配置并确认连接。")
        try:
            tools = await inspect_tools(manager.server(name))
        except Exception:
            raise HTTPException(502, "连接失败，请检查服务地址、凭据或命令依赖。") from None
        if name not in manager.servers or body.revision != manager.revision(name):
            raise HTTPException(409, "连接配置已变化。")
        manager.catalog_tools(name, tools)
        return {"tools": manager.state["tools"][name]}

    if not manager.local:
        return

    from agent_cook.extensions import versions

    @app.get("/v1/skills/versions")
    async def history():
        manager.reload()
        return versions.describe(manager)

    @app.get("/v1/skills/{name}/{version}/diff")
    async def diff(name:str,version:int):
        manager.reload()
        try:
            before=versions.active(manager,name)
            item=versions.get(manager,name,version)
            left=versions.files(manager,before)
            right=versions.files(manager,item)
            output=[]
            size=0
            for line in versions.diff(left,right):
                size+=len(line)+1
                if size>256000:
                    raise HTTPException(413,"差异过大，请使用本地 CLI 检查")
                output.append(line)
            return {"base":before["id"] if before else "", "id":item["id"],"text":"\n".join(output)}
        except (OSError,ValueError):
            raise HTTPException(404,"请检查版本") from None

    @app.post("/v1/skills/{name}/{version}/publish")
    async def publish(name:str,version:int,base:str,ident:str,action:str):
        manager.reload()
        try:
            active=versions.active(manager,name)
            if (active["id"] if active else "")!=base or versions.get(manager,name,version)["id"]!=ident:
                raise ValueError
            versions.publish(manager,name,version,action)
        except (OSError,ValueError):
            raise HTTPException(409,"版本发生变化，请重新核对") from None
        return {"ok":True}

    @app.post("/v1/extensions/install", status_code=201)
    async def install(request: Request, draft: bool=False, skill_only: bool=False):
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_BYTES * 2:
                raise HTTPException(413, "请上传较小的扩展。")
        try:
            body = json.loads(raw)
            source = body.get("github")
            files = await github_archive(source) if source else await asyncio.to_thread(unpack, body)
            if skill_only and ("SKILL.md" not in files or "plugin.json" in files or "mcp.json" in files):
                raise ValueError("请选择只含技能的文件夹或压缩包，根目录需要有 SKILL.md。")
            manager.reload()
            if draft:
                name,v=versions.propose(manager,files,source or "本机草稿")
                return {"name":name,"version":v}
            manager.install(files, source or "本机")
        except httpx.HTTPError:
            raise HTTPException(422, "请检查公开仓库地址与网络。") from None
        except (KeyError, ValueError, OSError, TypeError, AttributeError, RecursionError) as error:
            # Never echo raw input, local paths or a failed credentials payload.
            message = "请检查清单、名称、目录结构和文件格式。"
            if type(error) is ValueError and str(error).startswith(("请", "无法", "Skill 名称", "Plugin 名称", "MCP ", "每个包", "仓库", "ZIP ")):
                message = str(error)
            raise HTTPException(422, message) from None
        return {"installed": True}

    @app.delete("/v1/extensions/{ident}")
    async def remove(ident: str):
        with store.connection() as db:
            if db.execute("SELECT 1 FROM runs WHERE status IN ('running','queued')").fetchone():
                raise HTTPException(409, "请在当前任务完成后再移除扩展。")
        try:
            manager.remove(ident)
        except ValueError:
            raise HTTPException(409, "无法移除该扩展。") from None
        return {"removed": True}
