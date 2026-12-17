"""
models.py — choose a model backend by name, with remote calls guarded.

Profiles live in config/model_profiles.json. Each names a kind (openai | ollama
| none), a base URL and a model per role:

    text     describe / classify a document from its extracted text
    vision   describe an image
    judge    second opinion on the files the first pass was unsure about

The pipeline asks for a role, never a model. Swapping Lumen's gemma for a local
Qwen is a change to the JSON, not to code.

Two guards:
  * a profile marked "remote": true is refused unless the caller passes
    allow_remote=True (the CLI's --allow-remote). A run cannot reach an outside
    endpoint because someone forgot which profile was default.
  * API keys are read from key_file when the backend is built and live only in
    the backend object. They are never logged, returned or written.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from . import serving

PROFILES = Path(__file__).resolve().parents[2] / "config" / "model_profiles.json"


class RemoteNotAllowed(RuntimeError):
    pass


def load_profiles(path: str | Path | None = None) -> dict:
    """AW_MODEL_PROFILES points at another profiles file (the model leaderboard uses it
    to try a candidate model without touching config/model_profiles.json)."""
    path = path or os.environ.get("AW_MODEL_PROFILES") or PROFILES
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


class OpenAICompatBackend(serving.VLLMBackend):
    """
    Any OpenAI-compatible chat endpoint: vLLM on the server, Lumen, LLM Hub.

    Differs from VLLMBackend only in how structured output is requested
    (guided_json is a vLLM extension other servers reject) and in passing
    chat_template_kwargs, which is how thinking is switched off on Lumen.
    """
    kind = "openai"

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.structured = cfg.get("structured_output", "guided_json")
        self.template_kwargs = cfg.get("chat_template_kwargs")

    def _raw(self, tier, system, user, image_b64, schema):
        content: Any = user
        if image_b64:
            content = [{"type": "text", "text": user},
                       {"type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}}]
        payload: dict[str, Any] = {
            "model": tier.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": content}],
            "temperature": tier.temperature,
            "max_tokens": tier.num_predict,
        }
        if self.template_kwargs:
            payload["chat_template_kwargs"] = self.template_kwargs
        if schema:
            if self.structured == "guided_json":
                payload["guided_json"] = schema
                payload["response_format"] = {"type": "json_object"}
            elif self.structured == "response_format":
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "result", "schema": schema}}
        res = serving._post(f"{self.base}/chat/completions", payload,
                            headers={"Authorization": f"Bearer {self.key}"})
        return res["choices"][0]["message"]["content"] or ""


class Models:
    """One backend per role, built lazily, all sharing one profile."""

    def __init__(self, profile_name: str = "offline", *, allow_remote: bool = False,
                 profiles: Optional[dict] = None):
        profiles = profiles or load_profiles()
        if profile_name not in profiles:
            raise ValueError(f"unknown model profile {profile_name!r}; "
                             f"choose from {sorted(profiles)}")
        self.name = profile_name
        self.profile = profiles[profile_name]
        if self.profile.get("remote") and not allow_remote:
            raise RemoteNotAllowed(
                f"profile {profile_name!r} sends content to a remote endpoint "
                f"({self.profile.get('base_url')}). Pass --allow-remote to confirm, "
                f"and only for material cleared for that service.")
        self._backends: dict[str, serving.Backend] = {}

    @property
    def offline(self) -> bool:
        return self.profile.get("kind") == "none" or not self.profile.get("roles")

    def has(self, role: str) -> bool:
        return not self.offline and bool((self.profile.get("roles") or {}).get(role, {}).get("model"))

    def _key(self) -> str:
        kf = self.profile.get("key_file")
        if kf:
            p = Path(os.path.expanduser(kf))
            if p.exists():
                return p.read_text(encoding="utf-8").strip()
        env = self.profile.get("key_env")
        if env and os.environ.get(env):
            return os.environ[env]
        return "not-needed"

    def backend(self, role: str) -> serving.Backend:
        if role in self._backends:
            return self._backends[role]
        if not self.has(role):
            b = serving.NoBackend({})
        else:
            r = self.profile["roles"][role]
            cfg = {"base_url": self.profile.get("base_url"),
                   "tier1": {"model": r["model"], "num_predict": r.get("num_predict", 700)},
                   "structured_output": self.profile.get("structured_output", "guided_json"),
                   "chat_template_kwargs": self.profile.get("chat_template_kwargs")}
            kind = self.profile.get("kind")
            if kind == "openai":
                cfg["api_key"] = self._key()
                b = OpenAICompatBackend(cfg)
            elif kind == "ollama":
                b = serving.OllamaBackend(cfg)
            else:
                b = serving.NoBackend({})
        self._backends[role] = b
        return b

    def describe(self) -> dict:
        """What this run will use, safe to write into a report (no keys)."""
        return {"profile": self.name, "kind": self.profile.get("kind"),
                "remote": bool(self.profile.get("remote")),
                "base_url": self.profile.get("base_url"),
                "roles": {k: v.get("model") for k, v in (self.profile.get("roles") or {}).items()}}

    def report(self) -> dict:
        return {role: b.report() for role, b in self._backends.items()}
