"""One catalog per service. A turn only ever resolves names from this catalog."""
import json
import sqlite3
from contextlib import closing
import shutil
from dataclasses import replace
from hashlib import sha256

from agent_cook.extensions.mcp import read_servers
from agent_cook.extensions.packages import remove_secret, stage
from agent_cook.extensions.plugins import bundled_plugins, load_plugins
from agent_cook.extensions.skills import SkillCatalog
from agent_cook.settings import SERVICE, _keyring, write_private_file


def selection(skills=(), plugins=(), tools=()):
    return {"skills": sorted(set(skills)), "plugins": sorted(set(plugins)), "mcp_tools": sorted(set(tools))}


class ExtensionManager:
    def __init__(self, root, options, *, local=False):
        self.root, self.options, self.local = root, options, local
        self.file = root / "registry.json"
        self.raw = self.file.read_bytes() if self.file.exists() else b"{}"
        self.state = json.loads(self.raw)
        self.refresh()

    def refresh(self):
        self.skills = self.options["skills"]
        self.plugins = {p.name: p for p in (bundled_plugins() if self.local else self.options["plugins"])}
        self.servers, self.owner, self.secrets, self.private, self.versions = {}, {}, {}, {}, {}
        standalone, skill_roots, plugin_roots = [], [], []
        entries = self.state.get("packages", []) if self.local else []
        for item in entries:
            root = self.root / "packages" / item["id"]
            if item["kind"] == "skills":
                skill_roots.append(root)
            elif item["kind"] == "plugins":
                plugin_roots.append(root)
            else:
                standalone.extend(read_servers(root, json.loads((root / "mcp.json").read_text("utf8"))))
            self.versions[item["kind"] + "/" + item["name"]] = item["id"]
        if skill_roots:
            custom = SkillCatalog(tuple(skill_roots))
            if set(custom.names) & set(self.skills.names):
                raise ValueError("Skill 名称与内置包冲突。")
            self.skills = SkillCatalog(tuple(skill_roots), include_bundled=True)
        for plugin in load_plugins(tuple(plugin_roots)):
            if plugin.name in self.plugins:
                raise ValueError("Plugin 名称冲突。")
            self.plugins[plugin.name] = plugin
        self.permissions = self.options["mcp_tools"]
        for plugin in self.plugins.values():
            if plugin.skills_dir and self.local:
                self.private[plugin.name] = SkillCatalog((plugin.skills_dir,)).names
            for server in plugin.mcp_servers:
                if self.local or (self.permissions is None and plugin.connect_mcp_by_default) or any(
                    t.startswith(server.name + "/") for t in self.permissions or ()
                ):
                    self.register(server, plugin.name)
        for server in standalone:
            self.register(server, None)
        for item in entries:
            for name, server in self.servers.items():
                if server.root == (self.root / "packages" / item["id"]).resolve():
                    self.versions["mcp/" + name] = item["id"]
                    if item["key"]:
                        self.secrets[name] = item["key"]
        self.initial = selection(self.options["skills"].names if self.options["skills"] else (),
                                 (p.name for p in self.options["plugins"]), self.permissions or ())

    def register(self, server, owner):
        if server.name in self.servers or "/" in server.name:
            raise ValueError("MCP 服务名冲突或包含斜线。")
        self.servers[server.name], self.owner[server.name] = server, owner

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(self.root/"registry.lock.sqlite3")) as lease:
            lease.execute("BEGIN IMMEDIATE")
            self.reload(conflict=True)
            raw = json.dumps(self.state, ensure_ascii=False).encode()
            write_private_file(self.file, raw)
            self.raw = raw

    def reload(self, conflict=False):
        raw = self.file.read_bytes() if self.file.exists() else b"{}"
        if self.raw != raw:
            self.raw = raw
            self.state = json.loads(raw)
            self.refresh()
            if conflict:
                raise ValueError("扩展已被其他进程修改，请刷新")

    def defaults(self, project=None, session=None):
        self.reload()
        scopes = self.state.get("scopes", {})
        for key in (f"session/{session}" if session else "", f"project/{project}" if project else "", "global"):
            if key and key in scopes:
                return scopes[key], key
        return self.initial, "global"

    def public(self, project=None, session=None):
        current, scope = self.defaults(project, session)
        servers = []
        for name, s in self.servers.items():
            cfg = s.config
            launch = [cfg["command"], *cfg.get("args", [])] if cfg["type"] == "stdio" else [cfg["url"].split("?")[0]]
            servers.append({"name": name, "plugin": self.owner[name], "type": cfg["type"],
                            "package": self.versions.get("mcp/" + name) if self.local else None,
                            "target": json.dumps(launch, ensure_ascii=False) if self.local else "部署端配置",
                            "tools": [tool for tool in self.state.get("tools", {}).get(name, [])
                                      if self.permissions is None or name + "/" + tool in self.permissions],
                            "revision": self.revision(name)})
        return {
            "local": self.local, "scope": scope, "selection": current, "initial": self.initial,
            "skills": self.skills.names if self.skills else [],
            "plugins": [{"name": p.name, "description": p.description, "skills": p.skill_refs,
                         "provided": self.private.get(p.name, ()), "hooks": len(p.hooks),
                         "agents": [a.name for a in p.subagents]} for p in self.plugins.values()],
            "servers": servers, "packages": [{k: v for k, v in item.items() if k != "key"}
                                           for item in self.state.get("packages", []) if self.local],
        }

    def revision(self, name):
        cfg = self.servers[name].config
        return sha256((self.versions.get("mcp/" + name, "") + json.dumps(cfg, sort_keys=True)).encode()).hexdigest()

    def server(self, name):
        server = self.servers[name]
        if name not in self.secrets:
            return server
        try:
            config = json.loads(_keyring().get_password(SERVICE, self.secrets[name]))
            return replace(server, config={**server.config, **config.get(name, {})})
        except Exception:
            raise ValueError("无法读取 MCP 凭据，请检查系统密钥库。") from None

    def catalog_tools(self, name, tools):
        self.state.setdefault("tools", {})[name] = sorted({
            tool for tool in tools if self.permissions is None or name + "/" + tool in self.permissions
        })
        self.save()

    def install(self, files, source):
        if not self.local:
            raise ValueError("远程扩展由部署端安装。")
        item = stage(self.root, files)
        item["source"] = source
        packages = self.state.setdefault("packages", [])
        packages.append(item)
        try:
            if item["kind"] == "skills" and self.state.get("skill_history", {}).get(item["name"]):
                raise ValueError("请通过版本审批安装同名的 Skill。")
            self.refresh()
            self.save()
        except Exception:
            packages.pop()
            remove_secret(item["key"])
            shutil.rmtree(self.root / "packages" / item["id"], ignore_errors=True)
            self.refresh()
            raise

    def remove(self, ident):
        if not self.local:
            raise ValueError("远程扩展由部署端管理。")
        packages = self.state.get("packages", [])
        item = next((item for item in packages if item["id"] == ident), None)
        if not item:
            raise ValueError("无法移除内置扩展。")
        removed = {name for name in self.servers if self.versions.get("mcp/" + name) == ident}
        for name in removed:
            self.state.get("tools", {}).pop(name, None)
        for values in self.state.get("scopes", {}).values():
            if item["kind"] in ("skills", "plugins") and item["name"] in values[item["kind"]]:
                values[item["kind"]].remove(item["name"])
            values["versions"] = {key: rev for key, rev in values.get("versions", {}).items()
                                  if rev != ident and key not in {"mcp/" + name for name in removed}}
            values["mcp_tools"] = [t for t in values["mcp_tools"] if t.partition("/")[0] not in removed]
        prior = self.state.get("skill_history",{}).pop(item["name"],[]) if item["kind"]=="skills" else []
        packages.remove(item)
        self.save()
        self.refresh()
        for entry in prior:
            shutil.rmtree(self.root/"packages"/entry["id"], ignore_errors=True)
        remove_secret(item["key"])
        shutil.rmtree(self.root / "packages" / ident, ignore_errors=True)

    def snapshot(self, values):
        skills, plugins, tools = (values[k] for k in ("skills", "plugins", "mcp_tools"))
        if set(plugins) - self.plugins.keys() or set(skills) - set(self.skills.names if self.skills else ()):
            raise ValueError("扩展已移除或不在可选范围内，请重新选择。")
        for p in plugins:
            if set(self.plugins[p].skill_refs) - set(skills) - set(self.private.get(p, ())):
                raise ValueError("请勾选 Plugin 所需的 Skill。")
        for ref in tools:
            server, _, tool = ref.partition("/")
            if server not in self.servers or (self.owner[server] and self.owner[server] not in plugins):
                raise ValueError("请先启用该 MCP 依赖的 Plugin。")
            if self.permissions is not None and ref not in self.permissions:
                raise ValueError("工具超出服务授权范围。")
            if tool not in self.state.get("tools", {}).get(server, []) and ref not in self.initial["mcp_tools"]:
                raise ValueError("请重新检测 MCP 工具。")
        result = selection(skills, plugins, tools)
        refs = [f"skills/{s}" for s in skills] + [f"plugins/{p}" for p in plugins]
        versions = {key: self.versions[key] for key in refs if key in self.versions}
        for ref in tools:
            name = ref.partition("/")[0]
            versions["mcp/" + name] = self.revision(name)
        return {**result, "versions": versions}

    def resolve(self, values):
        snap = self.snapshot(values)
        if "versions" in values and values["versions"] != snap["versions"]:
            raise ValueError("扩展版本变化，请重新确认授权。")
        chosen = tuple(self.plugins[p] for p in snap["plugins"])
        plugins = tuple(replace(p, mcp_servers=()) for p in chosen)
        if len({a.name for p in plugins for a in p.subagents}) != sum(len(p.subagents) for p in plugins):
            raise ValueError("所选 Plugin 包含同名子助理。")
        if self.local:
            roots = [self.root / "packages" / p["id"] for p in self.state.get("packages", []) if p["kind"] == "skills"]
            roots.extend(p.skills_dir for p in plugins if p.skills_dir)
            private = [s for p in plugins for s in self.private.get(p.name, ())]
            if len(set(private)) != len(private) or set(private) & set(self.skills.names):
                raise ValueError("Plugin 中的 Skill 与已有 Skill 同名。")
            skills = SkillCatalog(tuple(roots), tuple(snap["skills"] + private), include_bundled=True)
        else:
            skills = self.skills.subset(snap["skills"]) if self.skills else None
        tools = tuple(snap["mcp_tools"])
        servers = tuple(self.server(name) for name in sorted({t.partition("/")[0] for t in tools}))
        return dict(skills=skills, plugins=plugins, mcp_tools=tools, mcp_servers=servers,
                    extension_versions=snap["versions"])
