from __future__ import annotations

import json

import httpx

from .base import LLM, LLMError, parse_json_loose


class Ollama(LLM):
    name = "ollama"

    def __init__(self, model: str, base_url: str = "", num_ctx: int = 8192, **_):
        self.model = model
        self.base = (base_url or "http://localhost:11434").rstrip("/")
        self.num_ctx = num_ctx

    def _chat(self, system: str, user: str, fmt, max_tokens: int) -> str:
        body = {"model": self.model, "stream": False, "think": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": max_tokens, "seed": 7}}
        if fmt:
            body["format"] = fmt
        try:
            r = httpx.post(f"{self.base}/api/chat", json=body, timeout=600)
            r.raise_for_status()
        except httpx.ConnectError:
            raise LLMError(f"Can't reach Ollama at {self.base}. Is it running (`ollama serve`)?")
        except httpx.HTTPStatusError as e:
            raise LLMError(f"Ollama error {e.response.status_code}: {e.response.text[:200]}")
        return r.json()["message"]["content"]

    def complete_json(self, system, user, schema, max_tokens=2000):
        return parse_json_loose(self._chat(system, user, schema, max_tokens))

    def complete_text(self, system, user, max_tokens=800):
        return self._chat(system, user, None, max_tokens)
