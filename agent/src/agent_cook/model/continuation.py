"""Per-connection Responses continuations. Never retry an ambiguous generation."""
import hashlib
import hmac
import json
import logging

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException
from websockets.protocol import State

from agent_cook.core.types import AgentRunError


class _DirectSocket(connect):
    def process_redirect(self, exc):
        return exc  # Never forward the Authorization header to a redirect.


def fingerprint(key, model, items):
    # Bind to both the credential and exact replayable prefix. No API key or
    # unsalted key fingerprint enters history.
    payload = json.dumps([model, items], sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key.encode(), payload, hashlib.sha256).hexdigest()


def previous(messages, model, items, credential, last):
    """Require a matching prefix, including policy, checkpoints and tool output."""
    for message in reversed(messages):
        if message.role != "assistant":
            continue
        if last is not None:
            prefix, prior_model, prior_id = last
            if (message is prefix[-1] and model == prior_model and len(messages) > len(prefix)
                    and tuple(messages[:len(prefix)]) == prefix):
                return prior_id, len(prefix)
            break
        saved = message.provider_data.get("openai_chain")
        if isinstance(saved, dict):
            n, rid = saved.get("count"), saved.get("id")
            if (type(n) is int and 0 < n < len(items) and isinstance(rid, str) and rid
                    and saved.get("signature") == fingerprint(credential, model, [rid, items[:n]])):
                return rid, n
        break
    return None, 0


class Socket:
    def __init__(self):
        self.connection = None
        self.last = None
        self.busy = False
        self.disabled = False

    async def close(self):
        conn, self.connection, self.last = self.connection, None, None
        if conn is not None:
            await conn.close()

    async def open(self, headers):
        if self.connection is not None and self.connection.state is State.OPEN:
            return True
        await self.close()
        try:
            self.connection = await _DirectSocket(
                "wss://api.openai.com/v1/responses", additional_headers=headers,
                ssl=httpx.create_ssl_context(), open_timeout=6, close_timeout=2,
                max_size=32 * 1024**2, logger=logging.Logger("cook.responses", level=logging.CRITICAL),
            )
            return True
        except (WebSocketException, OSError, ValueError, ImportError):
            self.disabled = True
            return False  # No request submitted yet. Use HTTP on the same account.

    async def generate(self, body, emit, problem):
        conn = self.connection
        emitted = False
        try:
            await conn.send(json.dumps({"type":"response.create", **body}))
            while True:
                item = json.loads(await conn.recv())
                kind = item["type"]
                if kind == "response.output_text.delta":
                    emitted = True
                    if emit:
                        emit(item["delta"])
                elif kind == "response.completed":
                    return item["response"]
                elif kind in ("response.failed", "response.incomplete", "error"):
                    data = item.get("response", item)
                    error = data.get("error") or data
                    if not emitted and error.get("code") == "previous_response_not_found" and "previous_response_id" in body:
                        return None
                    raise AgentRunError(problem(data))
        except (OSError, WebSocketException, ValueError, KeyError, TypeError, AttributeError):
            raise AgentRunError("Responses 连接中断，未重复发送请求。请重试或在模型设置中关闭增量续接。") from None
