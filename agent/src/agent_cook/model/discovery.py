"""Model discovery for the desktop settings. Never return response bodies or keys on errors."""
import httpx

from agent_cook.model.catalog import REASONING_EFFORTS
from agent_cook.model.openrouter import OPENROUTER_BASE_URL


def _ids(payload, kind, efforts=None):
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise ValueError("OpenRouter 模型列表格式异常，请重试。")
    found = set()
    for model in data:
        if not isinstance(model, dict):
            continue
        name = model.get("id")
        if not isinstance(name, str) or not name or len(name) > 300 or any(c.isspace() for c in name):
            continue
        arch = model.get("architecture")
        outputs = arch.get("output_modalities") if isinstance(arch, dict) else None
        # The dedicated image catalog may omit architecture entirely.
        if outputs is not None and (not isinstance(outputs, list) or ("text" if kind == "chat" else "image") not in outputs):
            continue
        params = model.get("supported_parameters")
        if kind == "chat" and (not isinstance(params, (list, dict)) or "tools" not in params):
            continue
        found.add(name)
        if kind == "chat" and efforts is not None:
            # OpenRouter distinguishes null (any effort) from omitted (no selector).
            reasoning = model.get("reasoning")
            levels = reasoning.get("supported_efforts", []) if isinstance(reasoning, dict) else []
            efforts[name] = [level for level in REASONING_EFFORTS
                             if (levels is None and level != "max") or (isinstance(levels, list) and level in levels)]
    return sorted(found)


def discover(kind: str, key: str | None, *, efforts: dict[str, list[str]] | None = None) -> list[str]:
    if kind == "chat":
        paths = ["/models?output_modalities=text&supported_parameters=tools"]
    elif kind == "image":
        paths = ["/images/models", "/models?output_modalities=image"]
    else:
        raise ValueError("请指定正确的模型类型。")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    for path in paths:
        try:
            response = httpx.get(OPENROUTER_BASE_URL + path, headers=headers, timeout=12, follow_redirects=False)
        except httpx.TimeoutException:
            raise ValueError("OpenRouter 请求超时，请检查网络后重试。") from None
        except httpx.HTTPError:
            raise ValueError("OpenRouter 连接失败，请检查网络、代理和证书。") from None
        if response.status_code in (401, 403):
            raise ValueError("OpenRouter 拒绝访问，请检查密钥和模型权限。")
        if response.status_code == 429:
            raise ValueError("OpenRouter 请求过于频繁，请稍后重试。")
        if not response.is_success:
            if path != paths[-1]:
                continue
            raise ValueError(f"OpenRouter 获取模型失败（HTTP {response.status_code}），请重试。")
        try:
            models = _ids(response.json(), kind, efforts)
        except ValueError:
            if path != paths[-1]:
                continue
            raise ValueError("OpenRouter 模型列表格式异常，请重试。") from None
        if models:
            return models
    raise ValueError("OpenRouter 暂未返回可用模型，请稍后重试。")
