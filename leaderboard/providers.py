"""
providers.py: find out which models an OpenAI-compatible endpoint offers and what each
can do, so a new model is picked up without anyone editing a list.

discover() lists the model ids. probe() sends three tiny requests per model:
  chat    "reply OK"                           -> can it hold a chat at all?
  json    reply with {"ok": true} as JSON      -> does structured output work?
  vision  an 8x8 red image, "what colour?"     -> can it read images?
Each probe allows 512 output tokens, because some models spend tokens before they answer. The result is cached in the leaderboard folder with the
date, and re-probed with --refresh.

Keys are read from a key file or an environment variable, kept in memory only, and
never printed or written.
"""
from __future__ import annotations

import base64
import json
import os
import struct
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class Provider:
    name: str
    base_url: str
    key_file: Optional[str] = None
    key_env: Optional[str] = None
    exclude: list[str] = field(default_factory=list)   # substrings, e.g. "embedding", "speech"
    template_kwargs: Optional[dict] = None

    def key(self) -> str:
        if self.key_file:
            p = Path(os.path.expanduser(self.key_file))
            if p.exists():
                return p.read_text(encoding="utf-8").strip()
        if self.key_env and os.environ.get(self.key_env):
            return os.environ[self.key_env]
        raise RuntimeError(f"no API key for provider {self.name!r} "
                           f"(key_file {self.key_file!r} or env {self.key_env!r})")

    def _req(self, path: str, payload: Optional[dict] = None, timeout: int = 120) -> dict:
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base_url.rstrip("/") + path, data=data,
                                     headers={"Authorization": f"Bearer {self.key()}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def discover(self) -> list[dict]:
        out = []
        for m in self._req("/models").get("data", []):
            if any(x in m["id"].lower() for x in self.exclude):
                continue
            out.append({"id": m["id"], "max_model_len": m.get("max_model_len")})
        return sorted(out, key=lambda m: m["id"])

    def chat(self, model: str, content, *, max_tokens: int = 64, json_mode: bool = False) -> tuple[str, float]:
        payload = {"model": model, "messages": [{"role": "user", "content": content}],
                   "temperature": 0, "max_tokens": max_tokens}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self.template_kwargs:
            payload["chat_template_kwargs"] = self.template_kwargs
        t0 = time.perf_counter()
        res = self._req("/chat/completions", payload)
        return (res["choices"][0]["message"].get("content") or "").strip(), time.perf_counter() - t0


def _red_png(n: int = 8) -> str:
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * n for _ in range(n))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return base64.b64encode(png).decode()


def probe(p: Provider, model: str) -> dict:
    caps = {"model": model, "chat": False, "json": False, "vision": False, "errors": {}}
    try:
        txt, s = p.chat(model, "Reply with the single word OK.", max_tokens=512)
        caps["chat"], caps["chat_seconds"] = "ok" in txt.lower(), round(s, 2)
    except Exception as e:
        caps["errors"]["chat"] = _err(e)
        return caps
    try:
        txt, _ = p.chat(model, 'Return exactly this JSON object: {"ok": true}', max_tokens=512, json_mode=True)
        caps["json"] = json.loads(txt[txt.find("{"):txt.rfind("}") + 1]).get("ok") is True
    except Exception as e:
        caps["errors"]["json"] = _err(e)
    try:
        img = [{"type": "text", "text": "What single colour fills this image? Answer with one word."},
               {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_red_png()}"}}]
        txt, _ = p.chat(model, img, max_tokens=512)
        caps["vision"] = "red" in txt.lower()
    except Exception as e:
        caps["errors"]["vision"] = _err(e)
    return caps


def _err(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    return type(e).__name__
