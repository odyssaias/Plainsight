from __future__ import annotations

import httpx

from .base import LLM, LLMError, parse_json_loose


class Anthropic(LLM):
    name = "anthropic"

    def __init__(self, model: str, base_url: str = "", api_key: str = "", **_):
        self.model = model
        self.base = (base_url or "https://api.anthropic.com").rstrip("/")
        self.key = api_key

    def _msg(self, system, user, max_tokens):
        if not self.key:
            raise LLMError("No Anthropic API key set (config llm.api_key or llm.api_key_env).")
        try:
            r = httpx.post(f"{self.base}/v1/messages", timeout=300,
                           headers={"x-api-key": self.key, "anthropic-version": "2023-06-01"},
                           json={"model": self.model, "max_tokens": max_tokens, "temperature": 0,
                                 "system": system, "messages": [{"role": "user", "content": user}]})
            if r.status_code in (401, 403):
                raise LLMError("Anthropic rejected the API key.")
            r.raise_for_status()
        except httpx.ConnectError:
            raise LLMError(f"Can't reach {self.base}.")
        except httpx.HTTPStatusError as e:
            raise LLMError(f"Anthropic error {e.response.status_code}: {e.response.text[:200]}")
        return "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")

    def complete_json(self, system, user, schema, max_tokens=2000):
        return parse_json_loose(self._msg(system + "\nRespond with a single JSON object only, no prose.", user, max_tokens))

    def complete_text(self, system, user, max_tokens=800):
        return self._msg(system, user, max_tokens)
