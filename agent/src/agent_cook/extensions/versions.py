"""Skill snapshots. Publishing replaces a registry entry, never files in a live mount."""
import argparse
import asyncio
import difflib
import json
import shutil
from copy import copy, deepcopy
from hashlib import sha256
from pathlib import Path

import httpx

from agent_cook.extensions.packages import archive, github_archive, stage, MAX_BYTES, MAX_FILES
from agent_cook.extensions.skills import SkillCatalog
from agent_cook.local_files import LocalTree


def read_tree(root):
    tree=LocalTree(root)
    entries,limited=tree.entries(".",recursive=True,scan_limit=MAX_FILES*2)
    if limited:
        raise ValueError("目录太大")
    remaining=MAX_BYTES
    result={}
    for path,kind in entries:
        if kind=="file":
            result[path]=tree.read_bytes(path,remaining)
            remaining-=len(result[path])
    return result


def source(path):
    if path.startswith("https://"):
        return asyncio.run(github_archive(path))
    root=Path(path).expanduser()
    if root.is_dir():
        return read_tree(root)
    if root.stat().st_size>MAX_BYTES:
        raise ValueError("文件太大")
    return archive(root.read_bytes()) if path.endswith(".zip") else {"SKILL.md":root.read_bytes()}


def active(m,name):
    return next((x for x in m.state.get("packages",[]) if x["kind"]=="skills" and x["name"]==name),None)


def history(m,name):
    items=list(m.state.get("skill_history",{}).get(name,[]))
    current=active(m,name)
    if current and not items:
        items=[current]
    return items


def describe(m):
    names={x["name"] for x in m.state.get("packages",[]) if x["kind"]=="skills"}
    names.update(m.state.get("skill_history",{}))
    return {name:[{"version":i,"id":r["id"],"source":r["source"],
                   "state":"active" if r["id"]==m.versions.get("skills/"+name) else r.get("state","old")}
                  for i,r in enumerate(history(m,name),1)] for name in sorted(names)}


def files(m,item):
    return read_tree(m.root/"packages"/item["id"]/item["name"]) if item else {}


def diff(left,right):
    for path in sorted(set(left)|set(right)):
        if left.get(path)==right.get(path):
            continue
        yield "=== "+path
        def lines(contents):
            if contents is None:
                return []
            if len(contents)>128000 or b"\x00" in contents:
                return ["[binary or large: sha256 "+sha256(contents).hexdigest()+"]"]
            try:
                return contents.decode().splitlines(keepends=True)
            except UnicodeError:
                return ["[binary: sha256 "+sha256(contents).hexdigest()+"]"]
        yield from difflib.unified_diff(lines(left.get(path)),lines(right.get(path)),
                                        fromfile="a/"+path,tofile="b/"+path,lineterm="")


def fingerprint(data):
    return sha256(json.dumps({k:sha256(v).hexdigest() for k,v in data.items()},sort_keys=True).encode()).hexdigest()


def propose(m,data,src,expected=None):
    if not m.local or "SKILL.md" not in data or {"plugin.json","mcp.json"}&data.keys():
        raise ValueError("只接受独立 Skill")
    item=stage(m.root,data)
    previous,original=deepcopy(m.state),m.raw
    try:
        name=item["name"]
        if expected and (name!=expected or not active(m,name)):
            raise ValueError("更新需要同名的已安装 Skill")
        if name in m.skills.names and not active(m,name):
            raise ValueError("请为内置技能使用新的派生名称")
        items=history(m,name)
        if len(items)>=100:
            raise ValueError("已达到单项版本上限")
        sha=fingerprint(data)
        if any(i.get("hash")==sha and i.get("state")=="pending" for i in items):
            raise ValueError("已有相同草稿")
        item.update(source=src,state="pending",hash=sha)
        m.state.setdefault("skill_history",{})[name]=items+[item]
        m.save()
        return name,len(items)+1
    except Exception:
        if m.raw==original:
            m.state=previous
        shutil.rmtree(m.root/"packages"/item["id"],ignore_errors=True)
        raise


def get(m,name,v):
    versions=history(m,name)
    if not 1<=v<=len(versions):
        raise ValueError("版本不存在")
    return versions[v-1]


def publish(m,name,v,action):
    item=get(m,name,v)
    if action not in ("approve","rollback","reject") or (item.get("state")=="pending")!=(action!="rollback"):
        raise ValueError("请核对版本状态")
    if item.get("state")=="rejected":
        raise ValueError("已拒绝该版本")
    if item.get("hash") and item["hash"]!=fingerprint(files(m,item)):
        raise ValueError("快照内容已变化")
    previous,original=deepcopy(m.state),m.raw
    try:
        if action=="reject":
            item["state"]="rejected"
        else:
            current=active(m,name)
            if current:
                m.state["packages"].remove(current)
            item["state"]="old"
            m.state.setdefault("packages",[]).append(item)
            key="skills/"+name
            for values in m.state.get("scopes",{}).values():
                if key in values.get("versions",{}):
                    values["versions"][key]=item["id"]
            m.refresh()
        m.save()
    except Exception:
        if m.raw==original:
            m.state=previous
            m.refresh()
        raise


def pinned(m,values):
    """Resolve an already queued run against previously approved immutable snapshots."""
    snapshot=copy(m)
    snapshot.state=deepcopy(m.state)
    for idx,pkg in enumerate(snapshot.state.get("packages",[])):
        if pkg["kind"]!="skills":
            continue
        name=pkg["name"]
        ident=values.get("versions",{}).get("skills/"+name)
        if ident and ident!=pkg["id"]:
            prior=next((r for r in history(m,name) if r["id"]==ident and
                        r.get("state","old")=="old"),None)
            if not prior:
                raise ValueError("已撤销技能授权")
            snapshot.state["packages"][idx]=prior
    snapshot.refresh()
    return snapshot.resolve(values)


def main(argv):
    from agent_cook.settings import AgentConfig
    from agent_cook.extensions.manager import ExtensionManager
    parser=argparse.ArgumentParser(prog="agent-cook skill")
    parser.add_argument("--config",type=Path)
    commands=parser.add_subparsers(dest="op",required=True)
    for command,params in {"list":[],"install":["path"],"propose":["path"],"update":["name","path"],
            "history":["name"],"enable":["name"],"disable":["name"],"diff":["name","base","version"],"rollback":["name","version"],
            "approve":["name","version"],"reject":["name","version"],"remove":["name"]}.items():
        arg=commands.add_parser(command)
        for key in params:
            arg.add_argument(key)
    a=parser.parse_args(argv)
    try:
        root=AgentConfig.load(a.config).path.parent/"extensions"
        m=ExtensionManager(root,{"plugins":(),"skills":SkillCatalog((),include_bundled=True),"mcp_tools":None},local=True)
        def version(s):
            return int(s.removeprefix("v"))
        if a.op=="list":
            print(json.dumps({"installed":m.skills.names,"versions":describe(m)},ensure_ascii=False,indent=2))
        elif a.op=="history":
            print(json.dumps(describe(m).get(a.name,[]),ensure_ascii=False,indent=2))
        elif a.op in ("install","propose","update"):
            data=source(a.path)
            if a.op=="install":
                if "SKILL.md" not in data or {"plugin.json","mcp.json"}&data.keys():
                    raise ValueError("请选择独立 Skill")
                m.install(data,"CLI")
                print("已安装。请在扩展中心选择，或用 enable 启用。")
            else:
                name,v=propose(m,data,"CLI",getattr(a,"name",None))
                print(f"待审批 {name} v{v}")
        elif a.op=="diff":
            before=files(m,get(m,a.name,version(a.base))) if version(a.base) else {}
            print("\n".join(diff(before,files(m,get(m,a.name,version(a.version))))))
        elif a.op in ("enable","disable"):
            if not active(m,a.name):
                raise ValueError("没有已安装的自定义版本")
            values=deepcopy(m.defaults()[0])
            names=set(values["skills"])
            if a.op=="enable":
                names.add(a.name)
            else:
                names.discard(a.name)
            values["skills"]=sorted(names)
            m.state.setdefault("scopes",{})["global"]=m.snapshot(values)
            m.save()
        elif a.op=="remove":
            item=active(m,a.name)
            if not item:
                raise ValueError("没有可移除的版本")
            m.remove(item["id"])
        else:
            publish(m,a.name,version(a.version),a.op)
        return 0
    except (OSError,ValueError,httpx.HTTPError) as e:
        print("Skill 操作失败",e,file=sys.stderr)
        return 1
