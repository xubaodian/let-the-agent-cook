"""Small synchronous SDK for an Agent Cook service owned by the caller."""
from typing import Any
from uuid import uuid4
import re

import httpx


class AgentCook:
    """Read the same connected apps as the desktop. No third-party tokens are exported."""

    def __init__(self, base_url: str, token: str, *, transport: httpx.BaseTransport | None = None):
        url = httpx.URL(base_url)
        loopback = url.host in ("127.0.0.1", "::1", "localhost")
        if (not url.host or url.userinfo or url.query or url.fragment or
                not (url.scheme == "https" or loopback and url.scheme == "http")):
            raise ValueError("Use an HTTPS or loopback Agent Cook service URL.")
        if not token or not token.strip():
            raise ValueError("Provide an Agent Cook service token.")
        self._http = httpx.Client(base_url=base_url.rstrip("/") + "/v1/", timeout=65, transport=transport,
                                  headers={"Authorization": "Bearer " + token}, follow_redirects=False, trust_env=False)

    def connectors(self) -> dict[str, str]:
        return self._http.get("connectors").raise_for_status().json()["sources"]

    def read(self, source: str, query: str = "", *, limit: int = 8) -> list[dict[str, Any]]:
        args = {"source": source, "query": query, "limit": limit}
        return self._http.post("connectors/read", json=args).raise_for_status().json()["items"]

    def models(self) -> dict[str, Any]:
        return self._http.get("models").raise_for_status().json()

    def usage(self, *, session_id: str = "", since: str = "") -> list[dict[str, Any]]:
        """Measured token counters by model and route. Use an ISO timestamp with timezone."""
        params = {"session": session_id, "since": since}
        return self._http.get("usage", params=params).raise_for_status().json()

    def session(self, name: str, *, project_id: str | None = None) -> str:
        data = {"name": name, "project_id": project_id}
        return self._http.post("sessions", json=data).raise_for_status().json()["id"]

    def submit(self, task: str, *, session_id: str, model: str | None = None,
               image_model: str | None = None, disable_image: bool = False,
               reasoning_effort: str | None = None, request_id: str | None = None) -> dict[str, Any]:
        """Start a task. Reuse request_id to retry the same submission safely."""
        data = {"session_id": session_id, "task": task, "model": model, "reasoning_effort": reasoning_effort}
        if disable_image and image_model is not None:
            raise ValueError("Cannot select and disable image generation at the same time.")
        if image_model is not None:
            data["image_model"] = image_model
        if disable_image:
            data["disable_image"] = True
        headers = {"Idempotency-Key": request_id or uuid4().hex}
        return self._http.post("runs", json=data, headers=headers).raise_for_status().json()

    def run(self, run_id: str) -> dict[str, Any]:
        if not re.fullmatch("[a-zA-Z0-9_-]+", run_id):
            raise ValueError("Invalid run ID.")
        return self._http.get("runs/" + run_id).raise_for_status().json()

    def close(self):
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
