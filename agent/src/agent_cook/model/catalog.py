import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

_MODEL_ID = {"type": "string", "minLength": 1, "not": {"pattern": r"\s"}}
MODEL_APIS = ("chat_completions", "responses")
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
_CHOICES = {
    "type": "object",
    "required": ["available"],
    "properties": {
        "default": {"oneOf": [_MODEL_ID, {"type": "null"}]},
        "available": {"type": "array", "items": _MODEL_ID, "uniqueItems": True},
    },
    "additionalProperties": False,
}
_CATALOG = Draft202012Validator({
    "type": "object",
    "required": ["chat"],
    "properties": {
        "chat": _CHOICES, "image": _CHOICES,
        "chat_apis": {
            "type": "object", "propertyNames": _MODEL_ID,
            "additionalProperties": {"enum": list(MODEL_APIS)},
        },
        "chat_efforts": {
            "type": "object", "propertyNames": _MODEL_ID,
            "additionalProperties": {"enum": list(REASONING_EFFORTS)},
        },
    },
    "additionalProperties": False,
})


def is_gpt_image(model: str) -> bool:
    """OpenAI project IDs only. In particular, never convert an OpenRouter slug."""
    return bool(re.fullmatch(r"gpt-image-[0-9]+(?:\.[0-9]+)?(?:-[a-z0-9]+)*", model))


def validate_image_model(provider: str, model: str | None) -> None:
    if model and provider == "chatgpt":
        raise ValueError("ChatGPT 套餐暂不支持在此生图。请切换到 OpenAI API 或 OpenRouter。")
    if model and provider == "openai" and not is_gpt_image(model):
        raise ValueError("请从当前 OpenAI 项目选择 GPT Image 模型，不能使用 OpenRouter 模型 ID。")


@dataclass(frozen=True, slots=True)
class ModelChoices:
    available: tuple[str, ...] = ()
    default: str | None = None


@dataclass(frozen=True, slots=True)
class ModelCatalog:
    chat: ModelChoices = ModelChoices()
    image: ModelChoices = ModelChoices()
    chat_apis: dict[str, str] = field(default_factory=dict)
    chat_efforts: dict[str, str] = field(default_factory=dict)

    def for_provider(self, provider: str) -> "ModelCatalog":
        # Older direct profiles could reference separately billed OpenRouter models.
        # Ignore them on load without changing the user's OpenRouter configuration.
        if provider == "chatgpt":
            return replace(self, image=ModelChoices())
        if provider == "openai":
            choices = tuple(m for m in self.image.available if is_gpt_image(m))
            return replace(self, image=ModelChoices(choices, self.image.default if self.image.default in choices else None))
        return self

    @classmethod
    def load(cls, path: Path) -> "ModelCatalog":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ValueError(f"Invalid model catalog JSON at line {error.lineno} in {path}.") from error
        return cls.parse(data)

    @classmethod
    def parse(cls, data: dict) -> "ModelCatalog":
        try:
            _CATALOG.validate(data)
        except ValidationError as error:
            raise ValueError(f"Invalid model catalog at {error.json_path}: {error.message}") from error

        groups = {}
        for group in ("chat", "image"):
            if group not in data:
                continue
            options = data[group]
            default = options.get("default")
            available = tuple(options["available"])
            if default is not None and default not in available:
                raise ValueError(f"Add the default {group} model '{default}' to {group}.available.")
            groups[group] = ModelChoices(available=available, default=default)
        apis = data.get("chat_apis", {})
        if missing := apis.keys() - set(groups["chat"].available):
            raise ValueError(f"Add {', '.join(sorted(missing))} to chat.available before selecting their API.")
        efforts = data.get("chat_efforts", {})
        if missing := efforts.keys() - set(groups["chat"].available):
            raise ValueError(f"Add {', '.join(sorted(missing))} to chat.available before selecting reasoning effort.")
        return cls(**groups, chat_apis=apis, chat_efforts=efforts)
