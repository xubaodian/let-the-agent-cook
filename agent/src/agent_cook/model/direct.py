"""Responses API for OpenAI project keys and authorized ChatGPT subscriptions."""
import asyncio
import json
import re
from dataclasses import replace

import httpx
from httpx_sse import SSEError, aconnect_sse

from agent_cook.core.types import AgentRunError
from agent_cook.model.continuation import Socket, fingerprint, previous
from agent_cook.model.catalog import REASONING_EFFORTS, is_gpt_image
from agent_cook.model.chatgpt_auth import ChatGPTError, ChatGPTSession, RESOURCE
from agent_cook.model.openrouter_responses import _decode_response, _encode_message, _OUTPUT_ITEMS
from agent_cook.retry import retry_transient


def _headers(key):
    return {"Authorization": f"Bearer {key}"}


def _problem(provider, data, status=None, request_id=None):
    name = "ChatGPT" if provider == "chatgpt" else "OpenAI"
    error = data.get("error", data) if isinstance(data, dict) else {}
    code = error.get("code") if isinstance(error, dict) else None
    if not isinstance(code, str) or not re.fullmatch("[a-z0-9_]{1,90}", code):
        code = ""
    if code == "subscription_sharing_usage_limit_exceeded":
        reason = "套餐或本应用已达到用量上限，请打开「管理用量」查看。"
    elif code in ("credit_balance_exhausted", "insufficient_quota"):
        reason = "请检查 API 组织的可用额度与用量限制。"
    elif code == "subscription_sharing_unsupported_capability":
        reason = "套餐暂不支持此模型、工具或参数，请检查模型和推理档位。"
    elif code == "subscription_sharing_user_not_eligible":
        reason = "当前账号或工作空间不支持在本应用中使用套餐。"
    elif status == 401:
        reason = "请重新登录并授权套餐用量。" if provider == "chatgpt" else "请检查 API Key。"
    elif status == 403:
        reason = "访问受限，请检查账号、地区和模型权限。"
    elif status == 429:
        reason = "请检查用量或稍后再试。"
    elif status in (400, 404):
        reason = "请检查模型、工具及推理档位是否受支持。"
    else:
        reason = "请求未完成，请稍后重试。"
    # Never render upstream free-form diagnostics, which can echo a secret.
    parts = [f"HTTP {status}" if status else "", code]
    if request_id and re.fullmatch("[a-zA-Z0-9_-]{1,96}", request_id):
        parts.append(request_id)
    detail = " · ".join(filter(None, parts))
    return f"{name} {reason}" + (f"（{detail}）" if detail else "")


def _json(response):
    try:
        return response.json()
    except ValueError:
        return {}


def discover_direct(provider, credential, *, images_only=False):
    plan = provider == "chatgpt"
    name = "ChatGPT" if plan else "OpenAI"
    key = credential.access() if plan else credential
    try:
        response = httpx.get(RESOURCE + "/models", headers=_headers(key), timeout=15, follow_redirects=False)
    except httpx.HTTPError:
        raise ValueError(f"{name} 连接失败，请检查网络并重试。") from None
    data = _json(response)
    if not response.is_success:
        raise ValueError(_problem(provider, data, response.status_code, response.headers.get("x-request-id")))
    rows = data.get("models" if plan else "data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError(f"{name} 模型列表格式异常，请重试。")
    chats, labels, efforts, images = [], {}, {}, set()
    for row in rows:
        if not isinstance(row, dict) or (plan and row.get("visibility") != "list"):
            continue
        model = row.get("slug" if plan else "id")
        if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,300}", model) or model in chats:
            continue
        if is_gpt_image(model):
            if not plan:
                images.add(model)
            continue
        if not plan and (not re.match(r"^(gpt-|o[1-9]|ft:)", model) or re.search(
                r"image|audio|realtime|transcribe|tts|embedding|moderation|search-preview|gpt-live", model)):
            continue
        chats.append(model)
        if plan and isinstance(row.get("display_name"), str):
            labels[model] = row["display_name"]
        levels = row.get("supported_reasoning_levels", row.get("supported_reasoning_efforts"))
        if levels is None and isinstance(row.get("reasoning"), dict):
            levels = row["reasoning"].get("supported_efforts")
        if isinstance(levels, list):
            values = [level.get("effort") if isinstance(level, dict) else level for level in levels]
            efforts[model] = [level for level in REASONING_EFFORTS if level in values]
    if images_only:
        return {"images": sorted(images, reverse=True)}
    if not chats:
        raise ValueError(f"{name} 未返回可用对话模型，请检查账号权限。")
    return {"chats": chats if plan else sorted(chats, reverse=True), "modelLabels": labels,
            "supportedEfforts": efforts, "images": sorted(images, reverse=True)}


def _input(messages, replay_key):
    for message in messages:
        if message.role == "system":
            yield {"role": "developer", "content": message.content or ""}
        elif message.role == "assistant" and message.provider_data.get(replay_key):
            yield from message.provider_data[replay_key]
        else:
            # Other providers' encrypted reasoning, IDs and namespace fields aren't portable.
            yield from _encode_message(replace(message, provider_data={}))


class DirectResponses:
    def __init__(self, client: httpx.AsyncClient, credential: str | ChatGPTSession, efforts=None, *, continuation=False, store=False):
        self.client = client
        self.credential = credential
        self.efforts = efforts or {}
        self.plan = isinstance(credential, ChatGPTSession)
        self.provider = "chatgpt" if self.plan else "openai"
        self.store = bool(continuation and store and not self.plan)
        self.socket = Socket() if continuation and not self.store else None
        self.replay = "openai_responses" if not self.plan else "chatgpt_" + credential.account

    async def close(self):
        if self.socket:
            await self.socket.close()

    async def next_turn(self, *, model, messages, tools, web_enabled=False, on_text=None):
        if "/" in model:
            raise AgentRunError("请使用当前接入方式的模型 ID，或在模型设置中切换到 OpenRouter。")
        items = list(_input(messages, self.replay))
        body = {"model": model, "input": items, "store": self.store,
                "stream": True, "include": ["reasoning.encrypted_content"]}
        if effort := self.efforts.get(model):
            body["reasoning"] = {"effort": effort}
        functions = [{"type": "function", "name": t.name, "description": t.description,
                      "parameters": t.input_schema, "strict": False} for t in tools]
        if self.plan and functions:
            functions = [{"type": "namespace", "name": "cook", "description": "Agent Cook tools", "tools": functions}]
        if web_enabled:
            functions.append({"type": "web_search"})
        if functions:
            body["tools"] = functions

        def decode(data, transport):
            if data.get("status") != "completed":
                raise AgentRunError(_problem(self.provider, data))
            turn = _decode_response(data, web_enabled=web_enabled)
            saved = turn.message.provider_data.get(_OUTPUT_ITEMS)
            metadata = {self.replay: saved} if saved else {}
            rid = data.get("id")
            if self.store and isinstance(rid, str) and rid and saved:
                prefix = [*items, *saved]
                metadata["openai_chain"] = {"id": rid, "count": len(prefix),
                    "signature": fingerprint(self.credential, model, [rid, prefix])}
            usage = dict(turn.usage, provider=self.provider, transport=transport,
                         continued="previous_response_id" in body)
            return replace(turn, usage=usage, message=replace(turn.message, provider_data=metadata))

        socket = self.socket
        if socket and not socket.busy and not socket.disabled:
            socket.busy = True
            try:
                key = await asyncio.to_thread(self.credential.access) if self.plan else self.credential
                if await socket.open(_headers(key)):
                    if socket.last:
                        prior, offset = previous(messages, model, items, None, socket.last)
                        if prior:
                            body.update(previous_response_id=prior, input=list(_input(messages[offset:], self.replay)))
                    socket.last = None
                    attempt = {k:v for k,v in body.items() if k != "stream"}
                    data = await socket.generate(attempt, on_text, lambda d: _problem(self.provider, d))
                    if data is None:
                        body.pop("previous_response_id")
                        body["input"] = items
                        data = await socket.generate({k:v for k,v in body.items() if k != "stream"},
                                                     on_text, lambda d: _problem(self.provider, d))
                    turn = decode(data, "websocket")
                    if isinstance(data.get("id"), str) and data["id"]:
                        socket.last = ((*messages, turn.message), model, data["id"])
                    return turn
            except ChatGPTError as error:
                raise AgentRunError(str(error)) from None
            except BaseException:
                await socket.close()
                raise
            finally:
                socket.busy = False
        if self.store:
            prior, offset = previous(messages, model, items, self.credential, None)
            if prior:
                body.update(previous_response_id=prior, input=items[offset:])

        emitted = False

        async def request():
            nonlocal emitted
            key = await asyncio.to_thread(self.credential.access) if self.plan else self.credential
            try:
                async with aconnect_sse(self.client, "POST", RESOURCE + "/responses",
                                        headers=_headers(key), json=body) as events:
                    response = events.response
                    rid = response.headers.get("x-request-id")
                    if not response.is_success:
                        await response.aread()
                        if response.status_code in (502, 503, 504):
                            response.raise_for_status()
                        data = _json(response)
                        error = data.get("error", data) if isinstance(data, dict) else {}
                        if ("previous_response_id" in body and isinstance(error, dict)
                                and error.get("code") == "previous_response_not_found"):
                            return None
                        raise AgentRunError(_problem(self.provider, data, response.status_code, rid))
                    async for event in events.aiter_sse():
                        if not event.data or event.data == "[DONE]":
                            continue
                        item = event.json()
                        kind = item.get("type", event.event)
                        if kind == "response.output_text.delta":
                            emitted = True
                            if on_text:
                                on_text(item["delta"])
                        elif kind == "response.completed":
                            return decode(item["response"], "http")
                        elif kind in ("response.failed", "response.incomplete", "error"):
                            data = item.get("response", item)
                            if (not emitted and "previous_response_id" in body
                                    and (data.get("error") or data).get("code") == "previous_response_not_found"):
                                return None
                            raise AgentRunError(_problem(self.provider, data, request_id=rid))
            except (SSEError, json.JSONDecodeError, KeyError, TypeError):
                raise AgentRunError("OpenAI 返回的数据格式异常。") from None
            raise AgentRunError("OpenAI 响应中断，未收到完成事件。")

        try:
            result = await retry_transient(request, lambda e: not emitted and isinstance(
                e, (httpx.ConnectError, httpx.ConnectTimeout, httpx.HTTPStatusError)))
            if result is None:
                body.pop("previous_response_id")
                body["input"] = items
                return await request()
            return result
        except ChatGPTError as error:
            raise AgentRunError(str(error)) from None
        except httpx.HTTPStatusError as error:
            r = error.response
            raise AgentRunError(_problem(self.provider, _json(r), r.status_code, r.headers.get("x-request-id"))) from None
        except httpx.HTTPError:
            raise AgentRunError("OpenAI 连接失败，请检查网络后重试。") from None
