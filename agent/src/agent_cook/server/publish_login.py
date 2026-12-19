"""Desktop OAuth via the official CLIs. Bind a specific gh login or an isolated Wrangler profile."""
import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit

from agent_cook.settings import write_private_file

GITHUB = "github"
CLOUDFLARE = "cloudflare"
TIMEOUT = 600
CODE = r"([A-Za-z0-9]{3,12}-?[A-Za-z0-9]{3,12})\b"


@dataclass
class Prompt:
    url: str = ""
    code: str = ""

    def parse(self, provider, output):
        plain = re.sub(r"\x1b\[[0-9;]*m", "", output)
        if provider == GITHUB:
            match = re.search(r"one-time code:\s*" + CODE, plain)
            if match:
                self.url, self.code = "https://github.com/login/device", match[1]
        else:
            match = re.search(r"please visit:\s*(https://dash\.cloudflare\.com/[\w./-]+)"
                              r"\s*and enter the code:\s*" + CODE, plain)
            if match and urlsplit(match[1]).hostname == "dash.cloudflare.com":
                self.code = match[2]
                self.url = match[1] + "?" + urlencode({"user_code": self.code})


@dataclass(frozen=True)
class Session:
    token: str = field(repr=False)
    profile: str = field(repr=False)


def command(provider):
    root = Path(os.getenv("AGENT_COOK_OAUTH_TOOLS", ""))
    node = Path(os.getenv("AGENT_COOK_OAUTH_NODE", ""))
    if provider == GITHUB:
        cmd = [root / ("gh.exe" if sys.platform == "win32" else "gh")]
    elif provider == CLOUDFLARE:
        cmd = [node, root / "node-argv.cjs", root / "node_modules/wrangler/wrangler-dist/cli.js"]
    else:
        raise ValueError("不支持的登录平台。")
    if not all(p.is_absolute() and p.is_file() for p in cmd):
        raise ValueError("缺少官方登录工具，请更新桌面版或改用手动配置。")
    return [node, "--require", *cmd[1:]] if provider == CLOUDFLARE else cmd


def environment(home: Path, provider=CLOUDFLARE):
    # Do not inherit GH_TOKEN, CF tokens, proxies, path overrides, Node hooks or model secrets.
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "LANG", "LC_ALL", "SYSTEMDRIVE")
           if key in os.environ}
    env.update({key: str(home) for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                           "TMP", "TEMP", "TMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")})
    env.update(GH_CONFIG_DIR=str(home / "gh"), NO_COLOR="1", GH_PROMPT_DISABLED="1",
               GH_NO_UPDATE_NOTIFIER="1", GH_NO_EXTENSION_UPDATE_NOTIFIER="1", GH_TELEMETRY="0",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(home / "gitconfig"), ELECTRON_RUN_AS_NODE="1",
               CLOUDFLARE_AUTH_USE_KEYRING="false", WRANGLER_SEND_METRICS="false",
               WRANGLER_LOG_SANITIZE="true", WRANGLER_LOG_PATH=str(home / "log"))
    if provider == GITHUB:
        # gh uses shared system keyring entries even with a custom config directory.
        # Use its normal credential management, without modifying git protocol or helpers.
        env.pop("GH_CONFIG_DIR")
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME",
                    "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "GH_CONFIG_DIR"):
            if key in os.environ:
                env[key] = os.environ[key]
            else:
                env.pop(key, None)
    if sys.platform != "win32":
        env["PATH"] = "/usr/bin:/bin"
    return env


async def run(provider, home, args, prompt=None):
    child = await asyncio.create_subprocess_exec(
        *command(provider), *args, cwd=home, env=environment(home, provider), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT if prompt else asyncio.subprocess.DEVNULL,
        **({"creationflags": 0x08000000} if sys.platform == "win32" else {}),
    )
    output = bytearray()
    try:
        while part := await child.stdout.read(4096):
            output.extend(part)
            if len(output) > 65536:
                raise ValueError("登录工具输出异常，请重试。")
            if prompt and not prompt.url:
                prompt.parse(provider, output.decode("utf-8", "replace"))
        if await child.wait():
            raise ValueError("授权未完成或已经过期，请重新连接并在浏览器中确认。")
        return output.decode("utf-8").strip()
    finally:
        if child.returncode is None:
            try:
                child.kill()
            except ProcessLookupError:
                pass
            await child.wait()


async def authorize(provider, prompt=None, profile=None):
    """Obtain a short-lived credential, resolving gh by the login the user approved."""
    with TemporaryDirectory(prefix="agent-cook-login-") as directory:
        home = Path(directory)
        if not profile and prompt is None:
            raise ValueError("请重新发起授权。")
        if provider == GITHUB:
            if not profile:
                output = await run(provider, home, ["auth", "login", "--web", "--hostname", "github.com",
                                                    "--skip-ssh-key", "--clipboard=false"], prompt)
                match = re.search(r"Logged in as ([a-zA-Z0-9_-]{1,100})\s*$", output, re.MULTILINE)
                if not prompt.url or not match:
                    raise ValueError("未收到有效的 GitHub 授权。")
                profile = match[1]
            fetch = ["auth", "token", "--hostname", "github.com", "--user", profile]
        else:
            path = home / ".wrangler" / "config" / "default.toml"
            path.parent.mkdir(mode=0o700, parents=True)
            if profile:
                write_private_file(path, profile.encode())
            else:
                await run(provider, home, ["login", "--device", "--browser=false", "--scopes",
                                           "account:read", "workers_scripts:write"], prompt)
                if not prompt.url or not path.is_file():
                    raise ValueError("未收到有效的 Cloudflare 授权。")
            fetch = ["auth", "token", "--json"]
        async with asyncio.timeout(35):
            result = await run(provider, home, fetch)
        if provider == CLOUDFLARE:
            data = json.loads(result)
            if data.get("type") != "oauth":
                raise ValueError("请使用 Cloudflare 官方登录。")
            result = data.get("token", "")
            profile = path.read_text(encoding="utf-8")
        if not isinstance(result, str) or not re.fullmatch(r"[\x21-\x7e]{1,8192}", result):
            raise ValueError("未获取有效的登录状态。")
        return Session(result, profile)
