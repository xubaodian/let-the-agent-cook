"""Private, one-request subprocess bridge. Never pass provider keys on the command line."""
import asyncio
import json
import os
import sys
from contextlib import redirect_stdout

from agent_cook.core.types import DEFAULT_MAX_MODEL_TURNS
from agent_cook.model.catalog import REASONING_EFFORTS
from agent_cook.model.discovery import discover
from agent_cook.onboarding import _openrouter, connect_browser
from agent_cook.sandbox.interface import SandboxError
from agent_cook.sandbox.native.factory import NativeSandboxFactory
from agent_cook.sandbox.native.office import office_executable, prepare_office
from agent_cook.sandbox.native.runtime import chromium_runtime, node_runtime, python_runtime
from agent_cook.settings import AgentConfig, model_catalog, saved_model

DESKTOP_API = 1


def status(config):
    catalog = config.models or model_catalog(None)
    chat = os.environ.get("OPENROUTER_MODEL", "").strip() or catalog.chat.default or saved_model()
    image = os.environ.get("OPENROUTER_IMAGE_MODEL", "").strip() or catalog.image.default
    return {
        "protocol": DESKTOP_API, "personal_local": True, "publish_oauth": True, "chat_publication": True, "ready": "port-v1", "path": str(config.path), "workspace": str(config.workspace()),
        "sources": {p: config.key_with_source(p)[1] for p in ("openrouter", "exa")},
        "chat": chat or "", "image": image or "",
        "chats": list(catalog.chat.available), "images": list(catalog.image.available),
        "chatEfforts": catalog.chat_efforts,
        "chatLocked": bool(os.getenv("OPENROUTER_MODEL")), "imageLocked": bool(os.getenv("OPENROUTER_IMAGE_MODEL")),
        "turns": config.run.get("max_turns", DEFAULT_MAX_MODEL_TURNS),
        "office": bool(office_executable()), "extension_center": True,
    }


def catalog_edits(body):
    changes = body.get("modelChanges", {})
    if not isinstance(changes, dict) or changes.keys() - {"chat", "image"}:
        raise ValueError("请检查模型列表。")
    result = {}
    for kind, edits in changes.items():
        if not isinstance(edits, dict) or edits.keys() != {"add", "remove"}:
            raise ValueError("请检查模型列表。")
        for names in edits.values():
            if not isinstance(names, list) or any(
                not isinstance(name, str) or not 1 <= len(name) <= 300 or not name.isprintable()
                or any(c.isspace() for c in name) for name in names
            ):
                raise ValueError("请检查模型 ID，不能包含空白字符。")
        variable = "OPENROUTER_MODEL" if kind == "chat" else "OPENROUTER_IMAGE_MODEL"
        if not os.getenv(variable):
            result[kind] = edits
    return result


def dispatch(body):
    action = body["action"]
    if action == "prepare":
        stage = body["component"]
        if stage == "sandbox":
            asyncio.run(NativeSandboxFactory().probe())
        elif stage == "python":
            asyncio.run(python_runtime())
        elif stage == "node":
            node_runtime()
        elif stage == "chromium":
            python, _ = asyncio.run(python_runtime())
            asyncio.run(chromium_runtime(python))
        elif stage == "office":
            prepare_office(desktop=True)
        else:
            raise ValueError("Unknown component")
        return {"ready": True}
    config = AgentConfig.load()
    if action == "status":
        return status(config)
    if action not in ("browser", "test", "save", "models"):
        raise ValueError("Unknown desktop action")
    keys = {}
    if action == "browser":
        keys["openrouter"] = connect_browser()
    else:
        for provider in ("openrouter", "exa"):
            value = body.get(provider, "").strip()
            if value and (len(value) > 4096 or not value.isascii() or not value.isprintable() or any(c.isspace() for c in value)):
                raise ValueError("请检查密钥格式。")
            if value:
                keys[provider] = value
    for name in keys:
        if os.getenv(name.upper() + "_API_KEY"):
            raise ValueError("环境变量已覆盖此密钥。")
    key = keys.get("openrouter") or config.api_key("openrouter")
    if action == "models":
        kinds = [body["kind"]] if "kind" in body else ["chat", "image"]
        efforts = {} if body.get("includeReasoning") and "chat" in kinds else None
        result = {kind + "s": discover(kind, key, efforts=efforts) for kind in kinds}
        if efforts is not None:
            result["supportedEfforts"] = efforts
        return result
    if not key:
        raise ValueError("请先配置 OpenRouter。")
    if action != "save" or "openrouter" in keys:
        _openrouter("/key", key=key)
    if action == "test":
        return {"ok": True}
    updates = {}
    if action == "save":
        chat, image = body["chat"].strip(), body.get("image", "").strip()
        if not chat or any(c.isspace() for c in chat + image) or max(len(chat), len(image)) > 300:
            raise ValueError("请填写有效的模型 ID。")
        if type(body["turns"]) is not int or not 1 <= body["turns"] <= 10000:
            raise ValueError("请检查轮次上限。")
        efforts = body.get("effortChanges", {})
        if not isinstance(efforts, dict) or any(value not in ("default", *REASONING_EFFORTS) for value in efforts.values()):
            raise ValueError("请检查推理档位。")
        updates = dict(model=None if os.getenv("OPENROUTER_MODEL") else chat, effort_changes=efforts,
                       image_model=None if os.getenv("OPENROUTER_IMAGE_MODEL") else image,
                       max_turns=body["turns"], model_changes=catalog_edits(body))
        if body.get("clearExa") and not os.getenv("EXA_API_KEY"):
            keys["exa"] = None
    updated = config.update(keys=keys, secure=True, catalog=config.models or model_catalog(None), **updates)
    return status(updated)


def main():
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            raise ValueError("请分批保存模型列表。")
        body = json.loads(raw)
        with redirect_stdout(sys.stderr):
            result = dispatch(body)
    except (OSError, KeyError, ValueError, TypeError, SandboxError) as error:
        message = "请检查配置文件或修复运行环境后重试。"
        if isinstance(error, ValueError) and str(error).startswith(("OpenRouter ", "请", "环境变量", "Could not read")):
            message = str(error)
        result = {"error": message}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=True).encode("ascii"))
    return 0
