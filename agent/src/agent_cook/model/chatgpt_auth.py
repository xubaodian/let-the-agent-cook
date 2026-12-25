"""Sign in with ChatGPT for local clients. Only public account labels leave this module."""
import base64
import hashlib
import json
import secrets
import sqlite3
import ssl
import time
import webbrowser
from contextlib import closing, contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import httpx
import jwt

from agent_cook.settings import _write_private_json

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
DIRECT = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {DIRECT}"
NEW_CLIENT = "dynamic_agent_client"
INVALID_REFRESH = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                   "refresh_token_invalidated", "refresh_token_reused"}


class ChatGPTError(ValueError):
    """Safe to display. Never include credentials or raw provider responses."""


def _callback(url_params, known_client, timeout=180):
    state = url_params["state"]
    reply = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # The request target contains the authorization code.

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query, keep_blank_values=True)
            if (self.headers.get("Host") != host or url.path != "/auth/callback" or url.netloc
                    or any(len(values) != 1 for values in params.values())
                    or not secrets.compare_digest(params.get("state", [""])[0].encode(), state.encode())):
                self.send_error(400)
                return
            client = params.get("client_id", [known_client])[0]
            if "error" in params:
                reply["error"] = "ChatGPT 授权未完成。可重新登录或选择其他接入方式。"
            elif (not client or client == NEW_CLIENT or not client.isascii() or not client.isprintable()
                  or len(client) > 256 or (known_client and client != known_client) or not params.get("code", [""])[0]):
                reply["error"] = "ChatGPT 登录回调无效，请重新登录。"
            else:
                reply.update(client_id=client, code=params["code"][0])
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(reply.get("error", "请返回 Agent Cook 查看授权结果。").encode())

    class Loopback(HTTPServer):
        allow_reuse_address = False

        def get_request(self):
            sock, addr = super().get_request()
            sock.settimeout(3)
            return sock, addr

        def handle_error(self, request, client_address):
            pass

    with Loopback(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        redirect = f"http://{host}/auth/callback"
        query = urlencode(dict(url_params, redirect_uri=redirect))
        if not webbrowser.open(AUTHORIZE + "?" + query):
            raise ChatGPTError("ChatGPT 登录需要在本机打开默认浏览器。")
        deadline = time.monotonic() + timeout
        server.timeout = 0.5
        while not reply and time.monotonic() < deadline:
            server.handle_request()
    if not reply:
        raise ChatGPTError("ChatGPT 登录已超时，请重试。")
    if "error" in reply:
        raise ChatGPTError(reply["error"])
    return dict(reply, redirect_uri=redirect)


class _SigningKeys(jwt.PyJWKClient):
    def fetch_data(self):
        # Use the same CA bundle and proxy handling as the token exchange. The
        # system urllib CA paths may not exist in the frozen desktop runtime.
        for attempt in range(2):
            try:
                response = httpx.get(self.uri, timeout=10, follow_redirects=False)
                if response.status_code == 200:
                    return response.json()
                if attempt or response.status_code not in (502, 503, 504):
                    raise ChatGPTError(f"ChatGPT 验签公钥下载失败（HTTP {response.status_code}），请检查网络或代理。")
            except (httpx.HTTPError, OSError) as exc:
                cause = exc
                while cause is not None:
                    if isinstance(cause, ssl.SSLCertVerificationError):
                        raise ChatGPTError("无法验证 ChatGPT 公钥站点的证书（KEY_TLS），请检查代理和受信任证书。") from None
                    cause = cause.__cause__
                if attempt:
                    raise ChatGPTError("无法下载 ChatGPT 验签公钥（KEY_NETWORK），请检查网络或代理后重试。") from None
            if not attempt:
                time.sleep(0.4)


def signing_keys():
    return _SigningKeys(ISSUER + "/.well-known/jwks.json", cache_jwk_set=False)


def _identity(token, client_id, nonce):
    if not isinstance(token, str) or not token:
        raise ChatGPTError("ChatGPT 未返回身份凭据（ID_MISSING），请重新授权。")
    try:
        signing_key = signing_keys().get_signing_key_from_jwt(token)
        identity = jwt.decode(token, signing_key.key, algorithms=["RS256"], issuer=ISSUER,
                              audience=client_id, leeway=30,
                              options={"require": ["iss", "aud", "exp", "iat", "sub", "nonce"]})
        if not isinstance(identity["nonce"], str) or not secrets.compare_digest(identity["nonce"].encode(), nonce.encode()):
            raise ChatGPTError("登录请求不匹配（NONCE），请关闭旧授权页并重新登录。")
        if (identity.get("azp", client_id) != client_id or not identity["sub"]
                or not isinstance(identity["sub"], str)
                or (isinstance(identity["aud"], list) and len(identity["aud"]) > 1 and identity.get("azp") != client_id)):
            raise ChatGPTError("ChatGPT 返回的账号或应用不匹配（ACCOUNT），请重新登录。")
        return identity
    except ChatGPTError:
        raise
    except (jwt.ExpiredSignatureError, jwt.ImmatureSignatureError):
        raise ChatGPTError("ChatGPT 登录凭据已过期或尚未生效（CLOCK），请同步系统时间后重新登录。") from None
    except (jwt.InvalidAudienceError, jwt.InvalidIssuerError):
        raise ChatGPTError("ChatGPT 授权来源或客户端不匹配（ISSUER_AUD），请重新授权。") from None
    except (jwt.PyJWKClientError, jwt.PyJWKSetError):
        raise ChatGPTError("没有找到匹配的 ChatGPT 验签公钥（KEY_ID），请稍后重试。") from None
    except jwt.InvalidSignatureError:
        raise ChatGPTError("ChatGPT 身份签名无效（SIGNATURE），请重新登录。") from None
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise ChatGPTError("ChatGPT 身份凭据或公钥格式无效（ID_FORMAT），请重新登录。") from None


def _exchange(**form):
    try:
        response = httpx.post(TOKEN, data=dict(form, resource=RESOURCE), timeout=15, follow_redirects=False)
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
    except (httpx.HTTPError, ValueError):
        raise ChatGPTError("ChatGPT 授权服务暂时无法连接，请稍后重试。") from None
    if response.status_code != 200:
        code = data.get("error")
        if isinstance(code, dict):
            code = code.get("code")
        if form["grant_type"] == "refresh_token" and isinstance(code, str) and code in INVALID_REFRESH:
            return None
        raise ChatGPTError(f"ChatGPT 授权失败（HTTP {response.status_code}），请重试。")
    return data


def _credentials(data, previous=None):
    previous = previous or {}
    scopes = data.get("scope", " ".join(previous.get("scopes", [])))
    duration = data.get("expires_in")
    if (str(data.get("token_type", "Bearer")).lower() != "bearer" or not isinstance(scopes, str)
            or type(duration) is not int or duration <= 0
            or not isinstance(data.get("access_token"), str) or not data["access_token"]
            or not data["access_token"].isascii() or not data["access_token"].isprintable()):
        raise ChatGPTError("ChatGPT 返回的授权信息不完整，请重新登录。")
    refresh = data.get("refresh_token")
    if DIRECT in scopes.split() and (not isinstance(refresh, str) or not refresh):
        raise ChatGPTError("ChatGPT 未返回续期凭据，请重新登录并允许离线访问。")
    # Keep the original validated ID token as a reauthorization hint only.
    return {"access": data["access_token"], "refresh": refresh, "scopes": scopes.split(),
            "hint": previous.get("hint") or data.get("id_token"), "expires": time.time() + duration}


def _revoke(client_id, refresh):
    for attempt in range(2):
        if attempt:
            time.sleep(0.5)
        try:
            meta = httpx.get(ISSUER + "/.well-known/openid-configuration", timeout=5).raise_for_status().json()
            endpoint = meta.get("revocation_endpoint") if isinstance(meta, dict) else None
            if not isinstance(endpoint, str) or not endpoint.startswith(ISSUER + "/"):
                return False
            response = httpx.post(endpoint, data={"client_id": client_id, "token": refresh,
                                  "token_type_hint": "refresh_token"}, timeout=5, follow_redirects=False)
            if response.status_code < 500:
                return response.status_code == 200
        except (httpx.HTTPError, ValueError):
            continue
    return False


class Accounts:
    """Separate protected file, never serialized to agent-cook.json, traces or renderer IPC."""

    def __init__(self, directory: Path):
        self.path = directory / "chatgpt-sessions.json"

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"host": uuid4().urn, "accounts": {}}
        except ValueError:
            raise ChatGPTError("ChatGPT 本机凭据文件损坏，请检查文件。") from None

    @contextmanager
    def _lease(self):
        # Serialize rotating refresh tokens across the desktop bridge, service and CLI.
        self.path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        with closing(sqlite3.connect(self.path.with_suffix(".lock"), timeout=30)) as db:
            db.execute("BEGIN IMMEDIATE")
            yield self._read()

    def labels(self):
        return [{"id": slot, "label": f"{record['label']} · {slot[:6]}",
                 "connected": DIRECT in record.get("tokens", {}).get("scopes", []),
                 "signedIn": "tokens" in record}
                for slot, record in self._read()["accounts"].items()]

    def login(self, slot=""):
        with self._lease() as state:
            if not self.path.exists():
                _write_private_json(self.path, state)
            saved = state["accounts"].get(slot)
            if slot and not saved:
                raise ChatGPTError("ChatGPT 账号已变更，请重新选择。")
        verifier = secrets.token_urlsafe(64)
        params = dict(client_id=saved["client"] if saved else NEW_CLIENT, ext_agent_host_id=state["host"],
                      response_type="code", resource=RESOURCE, state=secrets.token_urlsafe(32),
                      nonce=secrets.token_urlsafe(32), scope=SCOPES, code_challenge_method="S256",
                      code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="))
        if not saved:
            params["agent_name_hint"] = "Agent Cook"
        elif tokens := saved.get("tokens"):
            if tokens.get("hint"):
                params["id_token_hint"] = tokens["hint"]
            if DIRECT not in tokens["scopes"]:
                params["prompt"] = "consent"
        grant = _callback(params, saved["client"] if saved else None)
        result = _exchange(grant_type="authorization_code", code_verifier=verifier, **grant)
        identity = _identity(result.get("id_token"), grant["client_id"], params["nonce"])
        if saved and identity["sub"] != saved["subject"]:
            raise ChatGPTError("ChatGPT 账号与所选身份不符，原登录未变更。")
        tokens = _credentials(result)
        with self._lease() as current:
            if current["host"] != state["host"] or (slot and current["accounts"].get(slot) != saved):
                raise ChatGPTError("ChatGPT 登录状态已变更，请重试。")
            if not slot:
                if any(a["client"] == grant["client_id"] for a in current["accounts"].values()):
                    raise ChatGPTError("ChatGPT 注册已存在，请选择已有账号重新授权。")
                slot = uuid4().hex
            current["accounts"][slot] = {"client": grant["client_id"], "subject": identity["sub"],
                                         "label": identity.get("email") or "ChatGPT", "tokens": tokens}
            _write_private_json(self.path, current)
        return slot

    def logout(self, slot):
        with self._lease() as state:
            record = state["accounts"].get(slot)
            if not record:
                raise ChatGPTError("ChatGPT 账号不存在。")
            tokens = record.pop("tokens", {})
            confirmed = not tokens.get("refresh") or _revoke(record["client"], tokens["refresh"])
            _write_private_json(self.path, state)
            return confirmed

    def access(self, slot):
        with self._lease() as state:
            record = state["accounts"].get(slot, {})
            previous = record.get("tokens", {})
            if DIRECT not in previous.get("scopes", []):
                raise ChatGPTError("ChatGPT 请重新登录并允许使用套餐。")
            if previous["expires"] > time.time() + 90:
                return previous["access"]
            data = _exchange(grant_type="refresh_token", client_id=record["client"], refresh_token=previous["refresh"])
            if data is None:
                record.pop("tokens")
                _write_private_json(self.path, state)
                raise ChatGPTError("ChatGPT 登录已失效，请在模型设置中重新登录。")
            tokens = record["tokens"] = _credentials(data, previous)
            _write_private_json(self.path, state)
            if DIRECT not in tokens["scopes"]:
                raise ChatGPTError("ChatGPT 未授权套餐用量，请重新授权。")
            return tokens["access"]


@dataclass(frozen=True)
class ChatGPTSession:
    directory: Path
    account: str

    def access(self):
        return Accounts(self.directory).access(self.account)
