"""Private, one-request subprocess bridge. Never pass provider keys on the command line."""
import asyncio
import json
import os
import re
import sqlite3
import sys
from contextlib import redirect_stdout

from agent_cook.core.types import DEFAULT_MAX_MODEL_TURNS
from agent_cook.model.catalog import REASONING_EFFORTS, is_gpt_image, validate_image_model
from agent_cook.model.chatgpt_auth import Accounts, ChatGPTError, ChatGPTSession
from agent_cook.model.direct import discover_direct
from agent_cook.model.discovery import discover
from agent_cook.onboarding import _openrouter, connect_browser
from agent_cook.sandbox.interface import SandboxError
from agent_cook.sandbox.native.blender import check_blender, find_blender
from agent_cook.sandbox.native.factory import NativeSandboxFactory
from agent_cook.sandbox.native.office import office_executable, prepare_office
from agent_cook.sandbox.native.runtime import chromium_runtime, node_runtime, python_runtime
from agent_cook.settings import AgentConfig, saved_model

DESKTOP_API = 1


def status(config):
    catalog = config.catalog()
    legacy = config.provider == "openrouter"
    chat = os.environ.get(config.model_variable, "").strip() or catalog.chat.default or (saved_model() if legacy else None)
    image = (os.environ.get("OPENROUTER_IMAGE_MODEL", "").strip() if legacy else "") or catalog.image.default
    accounts = Accounts(config.path.parent).labels()
    sources = {p: config.key_with_source(p)[1] for p in ("openrouter", "openai", "exa")}
    selected = next((a for a in accounts if a["id"] == config.chatgpt_account), None)
    sources["chatgpt"] = selected["label"] if selected and selected["connected"] else None
    return {
        "protocol": DESKTOP_API, "eventBatches": True, "taskRecovery": True, "shared_connectors": True, "personal_local": True, "publish_oauth": True, "chat_publication": True, "ready": "port-v1", "path": str(config.path), "workspace": str(config.workspace()),
        "sources": sources, "provider": config.provider, "accounts": accounts, "account": config.chatgpt_account,
        "chat": chat or "", "image": image or "",
        "chats": list(catalog.chat.available), "images": list(catalog.image.available),
        "chatEfforts": catalog.chat_efforts, "continuation": config.response_continuation, "usageStats": True,
        "openaiStore": config.openai_store, "providerImages": True,
        "chatLocked": bool(os.getenv(config.model_variable)), "imageLocked": legacy and bool(os.getenv("OPENROUTER_IMAGE_MODEL")),
        "turns": config.run.get("max_turns", DEFAULT_MAX_MODEL_TURNS),
        "office": bool(office_executable()), "blender": bool(find_blender()), "extension_center": True,
    }


def catalog_edits(body, config):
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
        if kind == "image":
            for model in edits["add"]:
                validate_image_model(config.provider, model)
        variable = config.model_variable if kind == "chat" else "OPENROUTER_IMAGE_MODEL"
        if (kind == "image" and config.provider != "openrouter") or not os.getenv(variable):
            result[kind] = edits
    return result


def dispatch(body):
    action = body["action"]
    if action == "checkPublicKeys":
        # Packaging probe only. No login, token exchange or user configuration.
        from agent_cook.model.chatgpt_auth import signing_keys
        return {"rs256": any(k.algorithm_name == "RS256" for k in signing_keys().get_signing_keys())}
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
        elif stage == "blender":
            return asyncio.run(check_blender(NativeSandboxFactory()))
        elif stage == "office":
            prepare_office(desktop=True)
        else:
            raise ValueError("Unknown component")
        return {"ready": True}
    config = AgentConfig.load()
    if action == "status":
        return status(config)
    if action == "saveSearch":
        value = body.get("exa", "").strip()
        if os.getenv("EXA_API_KEY"):
            raise ValueError("环境变量已覆盖此密钥。")
        if not body.get("clearExa") and not re.fullmatch(r"[!-~]{1,4096}", value):
            raise ValueError("请检查密钥格式。")
        return status(config.update(keys={"exa": None if body.get("clearExa") else value},
                                    secure=True, catalog=config.catalog()))
    provider = body.get("provider", "openrouter")
    config = config.select(provider, body.get("account") if provider == "chatgpt" else None)
    if action == "profile":
        return status(config)
    if action in ("chatgptLogin", "chatgptLogout"):
        accounts = Accounts(config.path.parent)
        if action == "chatgptLogout":
            revoked = accounts.logout(config.chatgpt_account)
            return {**status(config), "revoked": revoked}
        slot = accounts.login(body.get("account", ""))
        return status(config.select("chatgpt", slot))
    if action not in ("browser", "test", "save", "models"):
        raise ValueError("Unknown desktop action")
    keys = {}
    if action == "browser":
        if provider != "openrouter":
            raise ValueError("请使用对应的登录入口。")
        keys["openrouter"] = connect_browser()
    else:
        for name in ("openrouter", "openai", "exa"):
            value = body.get(name, "").strip()
            if value and (len(value) > 4096 or not value.isascii() or not value.isprintable() or any(c.isspace() for c in value)):
                raise ValueError("请检查密钥格式。")
            if value:
                if name not in (provider, "exa"):
                    raise ValueError("请检查密钥与服务是否匹配。")
                keys[name] = value
    for name in keys:
        if os.getenv(name.upper() + "_API_KEY"):
            raise ValueError("环境变量已覆盖此密钥。")
    key = (ChatGPTSession(config.path.parent, config.chatgpt_account) if provider == "chatgpt"
           else keys.get(provider) or config.api_key(provider))
    if action == "models" and provider == "openrouter":
        kinds = [body["kind"]] if "kind" in body else ["chat", "image"]
        efforts = {} if body.get("includeReasoning") and "chat" in kinds else None
        result = {kind + "s": discover(kind, key, efforts=efforts) for kind in kinds}
        if efforts is not None:
            result["supportedEfforts"] = efforts
        return result
    if action == "models" and body.get("kind") == "image" and provider == "chatgpt":
        return {"images": []}
    if not key:
        raise ValueError("请先配置 OpenAI API Key。" if provider == "openai" else "请先配置 OpenRouter。")
    if action == "models" and body.get("kind") == "image":
        return discover_direct(provider, key, images_only=True)
    catalog = None
    if provider == "openrouter":
        if action != "save" or "openrouter" in keys:
            _openrouter("/key", key=key)
    elif action != "save" or provider == "chatgpt" or provider in keys:
        catalog = discover_direct(provider, key)
        if action == "models":
            return catalog
        if action == "save" and provider == "chatgpt" and body["chat"].strip() not in catalog["chats"]:
            raise ValueError("请选择该 ChatGPT 账号可用的模型。")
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
        if provider != "openrouter" and "/" in chat:
            raise ValueError("请填写 OpenAI 原始模型 ID，无需 openai/ 前缀。")
        if provider != "openrouter" and is_gpt_image(chat):
            raise ValueError("请选择对话模型，GPT Image 只能用于生图。")
        validate_image_model(provider, image)
        edits = catalog_edits(body, config)
        if provider == "openai":
            selected = set(edits.get("image", {}).get("add", []))
            if image and (image != config.catalog().image.default or provider in keys):
                selected.add(image)
            if selected:
                catalog = catalog or discover_direct(provider, key, images_only=True)
                if selected.difference(catalog["images"]):
                    raise ValueError("当前 OpenAI 项目未提供所选的 GPT Image 模型。请刷新图像列表或清除默认。")
        if provider != "openrouter" and type(body.get("continuation", True)) is not bool:
            raise ValueError("请检查对话续接设置。")
        if provider == "openai" and type(body.get("openaiStore", False)) is not bool:
            raise ValueError("请检查响应存储设置。")
        updates = dict(openai_store=body.get("openaiStore") if provider == "openai" else None,
                       response_continuation=body.get("continuation") if provider != "openrouter" else None,
                       activate=True, model=None if os.getenv(config.model_variable) else chat, effort_changes=efforts,
                       image_model=None if provider == "openrouter" and os.getenv("OPENROUTER_IMAGE_MODEL") else image,
                       max_turns=body["turns"], model_changes=edits)
        if body.get("clearExa") and not os.getenv("EXA_API_KEY"):
            keys["exa"] = None
    updated = config.update(keys=keys, secure=True, catalog=config.catalog(), **updates)
    return status(updated.select(provider))


def main():
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            raise ValueError("请分批保存模型列表。")
        body = json.loads(raw)
        with redirect_stdout(sys.stderr):
            result = dispatch(body)
    except (OSError, KeyError, ValueError, TypeError, SandboxError, sqlite3.Error) as error:
        message = "请检查配置文件或修复运行环境后重试。"
        if isinstance(error, ChatGPTError) or (isinstance(error, ValueError) and str(error).startswith(
                ("OpenRouter ", "OpenAI ", "ChatGPT ", "请", "环境变量", "Could not read"))):
            message = str(error)
        result = {"error": message}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=True).encode("ascii"))
    return 0
