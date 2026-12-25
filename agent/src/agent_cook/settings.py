import csv
import json
import os
import re
import sqlite3
import sys
from uuid import uuid4
from contextlib import closing, suppress
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from subprocess import SubprocessError, run
from tempfile import mkstemp

from jsonschema import Draft202012Validator, ValidationError

from agent_cook.model.catalog import MODEL_APIS, ModelCatalog

DATA = Path(__file__).parent / "data"
SERVICE = "Agent Cook"
ACCOUNT = "OpenRouter"
PROVIDERS = ("openrouter", "openai", "chatgpt")
CONFIG_FILE = "agent-cook.json"
_TEXT = {"type": ["string", "null"]}
_POSITIVE_INTEGER = {"type": "integer", "minimum": 1}


def _section(**properties: dict) -> dict:
    return {"type": "object", "properties": properties, "additionalProperties": False}


_CONFIG = Draft202012Validator(_section(
    provider={"enum": list(PROVIDERS)},
    chatgpt_account={"type": "string", "pattern": "^[a-f0-9]{32}$"},
    provider_models={"type": "object", "propertyNames": {"pattern": "^(openai|chatgpt-[a-f0-9]{32})$"}},
    credential_ids=_section(openrouter=_TEXT, openai=_TEXT, exa=_TEXT),
    api_keys=_section(openrouter=_TEXT, openai=_TEXT, exa=_TEXT, e2b=_TEXT),
    models={"type": "object"},
    openai_store={"type": "boolean"},
    response_continuation={"type": "boolean"},
    model_api={"enum": [*MODEL_APIS, None]},
    sandbox=_section(
        backend={"enum": ["native", "docker", "e2b", "none", None]},
        docker_image=_TEXT, e2b_template=_TEXT, network={"type": "boolean"},
    ),
    server=_section(
        token=_TEXT, host={"type": "string", "minLength": 1},
        port={"type": "integer", "minimum": 1, "maximum": 65535},
        data_dir=_TEXT, concurrency={"type": "integer", "minimum": 0},
    ),
    workspace_dir=_TEXT,
    run=_section(
        context_window=_POSITIVE_INTEGER, max_turns=_POSITIVE_INTEGER,
        # Accept older context window and task deadline fields in saved configurations.
        timeout={"type": "number", "exclusiveMinimum": 0},
    ),
))


class CredentialStoreError(ValueError):
    pass


def settings_directory() -> Path:
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or home / "AppData/Roaming") / SERVICE
    if sys.platform == "darwin":
        return home / "Library/Application Support" / SERVICE
    return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "agent-cook"


@dataclass(frozen=True, slots=True)
class AgentConfig:
    path: Path
    models: ModelCatalog | None = None
    model_api: str | None = None
    credential_ids: dict = field(default_factory=dict, repr=False)
    api_keys: dict = field(default_factory=dict, repr=False)
    sandbox: dict = field(default_factory=dict)
    server: dict = field(default_factory=dict, repr=False)
    run: dict = field(default_factory=dict)
    workspace_dir: str | None = None
    provider: str = "openrouter"
    chatgpt_account: str = ""
    openai_store: bool = False
    response_continuation: bool = True
    provider_models: dict[str, ModelCatalog] = field(default_factory=dict)

    def select(self, provider: str, account: str | None = None) -> "AgentConfig":
        if provider not in PROVIDERS:
            raise ValueError("请选择有效的模型服务。")
        return replace(self, provider=provider, chatgpt_account=self.chatgpt_account if account is None else account)

    @property
    def profile(self):
        return f"chatgpt-{self.chatgpt_account}" if self.provider == "chatgpt" else self.provider

    def catalog(self) -> ModelCatalog:
        if self.provider == "openrouter":
            return self.models or model_catalog(None)
        return self.provider_models.get(self.profile, ModelCatalog()).for_provider(self.provider)

    @property
    def model_variable(self):
        return self.provider.upper() + "_MODEL"

    @classmethod
    def load(cls, path: Path | None = None) -> "AgentConfig":
        location = (path if path is not None else settings_directory() / CONFIG_FILE).resolve()
        return cls._parse(location, _read_config(location, missing_ok=path is None))

    @classmethod
    def _parse(cls, path: Path, data: dict) -> "AgentConfig":
        try:
            _CONFIG.validate(data)
        except ValidationError as error:
            raise ValueError(f"Invalid configuration at {error.json_path} in '{path}'.") from None
        options = dict(data)
        options["provider_models"] = {name: ModelCatalog.parse(value)
                                      for name, value in data.get("provider_models", {}).items()}
        if "models" in data:
            try:
                options["models"] = ModelCatalog.parse(data["models"])
            except ValueError as error:
                raise ValueError(f"Invalid models in '{path}'. {error}") from None
        return cls(path, **options)

    def ensure(self, catalog: ModelCatalog) -> "AgentConfig":
        return self if self.path.is_file() else self.update(catalog=catalog)

    def update(
        self, *, keys: dict[str, str] | None = None, model: str | None = None, catalog: ModelCatalog,
        image_model: str | None = None, secure: bool = False, max_turns: int | None = None,
        model_changes: dict[str, dict[str, list[str]]] | None = None,
        effort_changes: dict[str, str] | None = None,
        activate: bool = False, openai_store: bool | None = None, response_continuation: bool | None = None,
    ) -> "AgentConfig":
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Serialize changes from different CLI processes before reading the latest JSON.
        with closing(sqlite3.connect(path.with_name(f".{path.name}.lock"), timeout=5)) as lease:
            lease.execute("BEGIN IMMEDIATE")
            exists = path.is_file()
            data = _read_config(path, missing_ok=True)
            self._parse(path, data)
            if not exists:
                data["api_keys"] = {"openrouter": None, "exa": None}
                data["models"] = _catalog_data(catalog if self.provider == "openrouter" else self.models or ModelCatalog())
                if model is None and self.provider == "openrouter":
                    with suppress(ValueError):
                        model = saved_model()
            if activate:
                data["provider"] = self.provider
                if self.provider == "chatgpt":
                    data["chatgpt_account"] = self.chatgpt_account
            if openai_store is not None:
                data["openai_store"] = openai_store
            if response_continuation is not None:
                data["response_continuation"] = response_continuation
            if max_turns is not None:
                data.setdefault("run", {})["max_turns"] = max_turns
            # Only the original OpenRouter catalog uses the legacy top-level "models".
            catalogs, profile = data, "models"
            if self.provider != "openrouter" and (model_changes or effort_changes or model is not None or image_model is not None):
                catalogs, profile = data.setdefault("provider_models", {}), self.profile
            # Apply only the edits made in the desktop UI, preserving unrelated CLI additions.
            if model_changes:
                models = catalogs.setdefault(profile, _catalog_data(catalog))
                for group, edits in model_changes.items():
                    choices = models.setdefault(group, {"available": []})
                    removed = set(edits["remove"])
                    choices["available"] = list(dict.fromkeys(
                        name for name in [*choices["available"], *edits["add"]] if name not in removed
                    ))
                    if group == "chat":
                        for name in removed:
                            models.get("chat_apis", {}).pop(name, None)
                            models.get("chat_efforts", {}).pop(name, None)
            if image_model is not None:
                models = catalogs.setdefault(profile, _catalog_data(catalog))
                images = models.setdefault("image", {"available": []})
                if image_model and image_model not in images["available"]:
                    images["available"].append(image_model)
                images["default"] = image_model or None
            if model is not None:
                if profile not in catalogs:
                    catalogs[profile] = _catalog_data(catalog)
                chat = catalogs[profile]["chat"]
                if model not in chat["available"]:
                    chat["available"].append(model)
                chat["default"] = model
            if effort_changes:
                models = catalogs.setdefault(profile, _catalog_data(catalog))
                efforts = models.setdefault("chat_efforts", {})
                for name, value in effort_changes.items():
                    if value == "default":
                        efforts.pop(name, None)
                    else:
                        efforts[name] = value
            if profile in catalogs and not catalogs[profile].get("chat_efforts"):
                catalogs[profile].pop("chat_efforts", None)
            self._parse(path, data)
            previous = dict(data.get("credential_ids", {}))
            created = []
            try:
                for provider, key in (keys or {}).items():
                    ref = None
                    if secure and key and provider in ("openrouter", "openai", "exa"):
                        try:
                            account = f"{provider}-{uuid4().hex}"
                            _keyring().set_password(SERVICE, account, key)
                            created.append(account)
                            if _keyring().get_password(SERVICE, account) == key:
                                ref = account
                        except Exception:
                            # A headless Linux installation may not have a secret service.
                            pass
                    if ref:
                        data.setdefault("credential_ids", {})[provider] = ref
                    else:
                        data.get("credential_ids", {}).pop(provider, None)
                    data.setdefault("api_keys", {})[provider] = None if ref else key
                updated = self._parse(path, data)
                if activate or not exists or keys or model_changes or effort_changes or any(x is not None for x in (model, image_model, max_turns)):
                    _write_private_json(path, data)
            except Exception:
                for ref in created:
                    with suppress(Exception):
                        _keyring().delete_password(SERVICE, ref)
                raise
            for ref in [*created, *previous.values()]:
                if (ref and re.fullmatch(r"(openrouter|openai|exa)-[a-f0-9]{32}", ref)
                        and ref not in updated.credential_ids.values()):
                    with suppress(Exception):
                        _keyring().delete_password(SERVICE, ref)
        return updated

    def api_key(self, provider: str) -> str | None:
        return self.key_with_source(provider)[0]

    def key_with_source(self, provider: str) -> tuple[str | None, str | None]:
        variable = f"{provider.upper()}_API_KEY"
        if key := os.environ.get(variable, "").strip():
            return key, variable
        if key := (self.api_keys.get(provider) or "").strip():
            return key, self.path.name
        if account := self.credential_ids.get(provider):
            if re.fullmatch(re.escape(provider) + "-[0-9a-f]{32}", account):
                with suppress(Exception):
                    if key := _keyring().get_password(SERVICE, account):
                        return key, "system credential store"
            return None, None
        if provider == "openrouter":
            try:
                if key := stored_key():
                    return key, "legacy system credential store"
            except CredentialStoreError:
                pass
        return None, None

    @property
    def e2b_template(self) -> str:
        return os.environ.get("E2B_TEMPLATE", "").strip() or (self.sandbox.get("e2b_template") or "").strip()

    def workspace(self) -> Path:
        override = os.environ.get("AGENT_COOK_WORKSPACE", "").strip() or (self.workspace_dir or "").strip()
        if override:
            return (self.path.parent / Path(override).expanduser()).resolve()
        return Path.home() / "Agent Cook" / "workspace"


def _read_config(path: Path, *, missing_ok: bool) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if missing_ok:
            return {}
        raise
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON at line {error.lineno} in '{path}'.") from None


def _catalog_data(catalog: ModelCatalog) -> dict:
    data = asdict(catalog)
    for group in ("chat", "image"):
        data[group]["available"] = list(data[group]["available"])
    return data


def restrict_windows_file(path: Path) -> None:
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    options = {"check": True, "capture_output": True, "text": True, "errors": "replace", "timeout": 10}
    try:
        identity = run([system / "whoami.exe", "/user", "/fo", "csv", "/nh"], **options)
        user = next(csv.reader(identity.stdout.splitlines()), [])
        if len(user) != 2 or not re.fullmatch(r"S-1-[0-9-]+", user[1]):
            raise OSError("Could not identify the current Windows user.")
        run([system / "icacls.exe", path, "/inheritance:r", "/grant:r", f"*{user[1]}:F"], **options)
    except SubprocessError as error:
        raise OSError("Could not restrict the configuration to the current Windows user.") from error


def _write_private_json(path: Path, data: dict) -> None:
    write_private_file(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def write_private_file(path: Path, content: bytes, *, executable: bool = False) -> None:
    descriptor, filename = mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(filename)
    os.close(descriptor)
    try:
        if sys.platform == "win32":
            restrict_windows_file(temporary)
        elif executable:
            temporary.chmod(0o700)
        temporary.write_bytes(content)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def model_catalog(path: Path | None) -> ModelCatalog:
    if path is not None:
        return ModelCatalog.load(path)
    for candidate in (settings_directory() / "models.json", DATA / "models.json"):
        if candidate.is_file():
            return ModelCatalog.load(candidate)
    return ModelCatalog()


def release_image() -> str | None:
    path = DATA / "release.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))["sandbox_image"]


def saved_model() -> str | None:
    path = settings_directory() / "settings.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"Check the model settings in '{path}'.") from error
    if not isinstance(data, dict) or not isinstance(model := data.get("model"), str) or not model.strip():
        raise ValueError(f"Choose a valid model ID in '{path}'.")
    return model.strip()


def _keyring():
    # Select the OS store explicitly so a plaintext backend cannot be chosen by keyring configuration.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    else:
        from keyring.backends.SecretService import Keyring
    return Keyring()


def stored_key() -> str | None:
    try:
        return _keyring().get_password(SERVICE, ACCOUNT)
    except Exception as error:
        raise CredentialStoreError("Could not read the OS credential store.") from error
