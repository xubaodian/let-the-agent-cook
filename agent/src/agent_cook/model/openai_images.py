"""Generate one image using the same OpenAI project as the active text model."""
import math
import re

import httpx

from agent_cook.model.catalog import validate_image_model
from agent_cook.model.chatgpt_auth import RESOURCE
from agent_cook.model.client import MODEL_CALL_TIMEOUT_SECONDS, ModelCallTimeout, model_call_deadline
from agent_cook.model.direct import _headers, _json, _problem
from agent_cook.model.images import GeneratedImage, ImageGenerationError, decode_image


def image_size(model: str, aspect: str | None, resolution: str | None) -> str:
    if aspect in (None, "auto") and not resolution:
        return "auto"
    width, height = map(int, (aspect if aspect and aspect != "auto" else "1:1").split(":"))
    if re.match(r"gpt-image-1(?:[.-]|$)", model):
        # First-generation GPT Image supports only three fixed sizes.
        if width == height:
            return "1024x1024"
        return "1536x1024" if width > height else "1024x1536"

    ratio = max(width, height) / min(width, height)
    if ratio > 3:
        raise ImageGenerationError("GPT Image supports aspect ratios between 1:3 and 3:1.")
    # Keep both edges divisible by 16 within the GPT Image 2 pixel budget.
    target = {"512": 512, "768": 768, "1K": 1024, "1.5K": 1536, "2K": 2048, "4K": 3840}
    edge = target.get(resolution, 1024 if ratio == 1 else 1536)
    min_area, max_area = 655360 // 16**2, 8294400 // 16**2
    lower = math.ceil(math.sqrt(min_area * ratio))
    upper = min(3840 // 16, math.floor(math.sqrt(max_area * ratio)))
    long = min(upper, max(round(edge / 16), lower))
    short = max(math.ceil(long / 3), math.ceil(min_area / long), min(round(long / ratio), max_area // long))
    if width < height:
        long, short = short, long
    return f"{long * 16}x{short * 16}"


class OpenAIImageGenerator:
    def __init__(self, client: httpx.AsyncClient, key: str, model: str):
        validate_image_model("openai", model)
        self._client = client
        self._key = key
        self.model = model

    async def generate(
        self, prompt: str, *, aspect_ratio: str | None = None, resolution: str | None = None
    ) -> GeneratedImage:
        body = {"model": self.model, "prompt": prompt, "n": 1,
                "size": image_size(self.model, aspect_ratio, resolution)}
        try:
            # A lost response might already have been billed. Never replay this POST.
            async with model_call_deadline():
                response = await self._client.post(
                    RESOURCE + "/images/generations", headers=_headers(self._key), json=body,
                    timeout=httpx.Timeout(MODEL_CALL_TIMEOUT_SECONDS, connect=5), follow_redirects=False,
                )
        except (httpx.TimeoutException, ModelCallTimeout):
            raise ImageGenerationError("OpenAI 生图超时，可能已计费，未自动重试。") from None
        except httpx.HTTPError:
            raise ImageGenerationError("OpenAI 生图连接中断，未自动重试。") from None
        data = _json(response)
        if not response.is_success:
            reason = _problem("openai", data, response.status_code, response.headers.get("x-request-id"))
            raise ImageGenerationError("生成图片失败。" + reason)
        return decode_image(data, "OpenAI")
