"""Credentials for the embedded loopback service, scoped to its data directory."""
import hashlib
import json

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from agent_cook.settings import SERVICE, _keyring, write_private_file


class GoogleClient(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_id: str = Field(min_length=1, max_length=512, pattern=r"^[a-zA-Z0-9._-]+$")
    secret: SecretStr


class GitHubToken(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: SecretStr


def credential(field):
    value = field.get_secret_value().strip()
    if not value or len(value) > 2048 or not value.isascii() or not value.isprintable() or " " in value:
        raise HTTPException(422, "请检查凭据格式。")
    return value


class DesktopConnections:
    def __init__(self, directory):
        self.account = "personal-" + hashlib.sha256(str(directory.resolve()).encode()).hexdigest()
        self.marker = directory / "desktop-credentials"
        self.data = {}
        self.locked = False
        self.persisted = False
        if self.marker.exists():
            try:
                self.data = json.loads(_keyring().get_password(SERVICE, self.account) or "{}")
                self.persisted = True
            except Exception:
                self.locked = True

    def update(self, **changes):
        if self.locked:
            raise HTTPException(409, "请先解锁系统凭据库，再重启本机助理。")
        data = {k: v for k, v in {**self.data, **changes}.items() if v}
        try:
            # The marker contains no credentials. Never silently resurrect a removed credential.
            if not self.marker.exists():
                write_private_file(self.marker, b"v1")
            vault = _keyring()
            if data:
                vault.set_password(SERVICE, self.account, json.dumps(data))
            elif self.persisted:
                vault.delete_password(SERVICE, self.account)
            self.persisted = bool(data)
        except Exception:
            if self.persisted:
                raise HTTPException(409, "无法更新系统凭据库，原配置仍然有效。") from None
            self.marker.unlink(missing_ok=True)
        self.data = data
        if not data:
            self.marker.unlink(missing_ok=True)
