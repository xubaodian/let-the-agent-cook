"""Shared output checks for one generated workspace image."""
import base64
from dataclasses import dataclass

from agent_cook.model.openrouter import token_usage
from agent_cook.sandbox.limits import MAX_FILE_BYTES


class ImageGenerationError(RuntimeError):
    """The provider could not return a usable image."""


@dataclass(frozen=True, slots=True)
class GeneratedImage:
    content: bytes
    media_type: str
    extension: str
    usage: dict


def decode_image(response: object, provider: str) -> GeneratedImage:
    images = response.get("data") if isinstance(response, dict) else None
    if not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], dict):
        raise ImageGenerationError(f"{provider} did not return a single image.")
    encoded = images[0].get("b64_json")
    if not isinstance(encoded, str) or not encoded:
        raise ImageGenerationError(f"{provider} did not return image data.")

    size_error = "The generated image exceeds the workspace file limit. Try a lower resolution."
    if len(encoded) > 4 * ((MAX_FILE_BYTES + 2) // 3):
        raise ImageGenerationError(size_error)
    try:
        content = base64.b64decode(encoded, validate=True)
    except ValueError as error:
        raise ImageGenerationError(f"{provider} returned invalid base64 image data.") from error
    if len(content) > MAX_FILE_BYTES:
        raise ImageGenerationError(size_error)

    usage = dict(token_usage(response.get("usage")), provider=provider.lower(), api="images")
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return GeneratedImage(content, "image/png", ".png", usage)
    if content.startswith(b"\xff\xd8\xff"):
        return GeneratedImage(content, "image/jpeg", ".jpg", usage)
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return GeneratedImage(content, "image/webp", ".webp", usage)
    raise ImageGenerationError(f"{provider} returned an unsupported image format. Expected PNG, JPEG, or WebP.")
