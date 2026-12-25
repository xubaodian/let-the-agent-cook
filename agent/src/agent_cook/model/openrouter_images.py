from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import partial
from math import isfinite
from typing import TYPE_CHECKING

from agent_cook.model.client import ModelCallTimeout, model_call_deadline
from agent_cook.retry import retry_transient
from agent_cook.model.images import GeneratedImage, ImageGenerationError, decode_image

if TYPE_CHECKING:
    from openai import APIStatusError, AsyncOpenAI


class OpenRouterImageGenerator:
    def __init__(self, client: "AsyncOpenAI", model: str) -> None:
        # A retry can bill for another generation if the first response was lost.
        self._client = client.with_options(max_retries=0)
        self.model = model

    async def generate(
        self, prompt: str, *, aspect_ratio: str | None = None, resolution: str | None = None
    ) -> GeneratedImage:
        from openai import APIConnectionError, APIStatusError, APITimeoutError

        body = {"model": self.model, "prompt": prompt}
        if aspect_ratio is not None:
            body["aspect_ratio"] = aspect_ratio
        if resolution is not None:
            body["resolution"] = resolution

        try:
            async with model_call_deadline():
                response = await retry_transient(
                    partial(self._client.post, "/images", cast_to=object, body=body),
                    lambda error: isinstance(error, APIStatusError) and error.status_code == 429,
                    retry_after=_retry_after,
                )
        except (APITimeoutError, ModelCallTimeout) as error:
            raise ImageGenerationError("OpenRouter image generation timed out.") from error
        except APIConnectionError as error:
            raise ImageGenerationError("Could not reach OpenRouter for image generation.") from error
        except APIStatusError as error:
            raise ImageGenerationError(
                f"OpenRouter image generation failed (HTTP {error.status_code}). "
                "Check the configured image model and its supported options."
            ) from error
        return decode_image(response, "OpenRouter")


def _retry_after(error: "APIStatusError") -> float:
    value = error.response.headers.get("Retry-After")
    if value is None:
        return 0
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return 0
    return seconds if isfinite(seconds) else 0
