"""Anything that speaks the OpenAI chat API: OpenAI, OpenRouter, Groq, Together, LM Studio, vLLM, llama.cpp server..."""
from __future__ import annotations

import httpx

from .base import LLM, LLMError, parse_json_loose


class OpenAICompat(LLM):
    name = "openai"

    def __init__(self, model: str, base_url: str = "", api_key: str = "", **_):
        self.model = model
        self.base = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.key = api_key

    def _post(self, body: dict, headers: dict):
        r = httpx.post(f"{self.base}/chat/completions", json=body, headers=headers, timeout=300)
        if r.status_code == 400 and "response_format" in body:      # server rejects json_schema -> plain JSON mode -> prompt only
            body["response_format"] = {"type": "json_object"}
            r = httpx.post(f"{self.base}/chat/completions", json=body, headers=headers, timeout=300)
            if r.status_code == 400:
                body.pop("response_format")
                r = httpx.post(f"{self.base}/chat/completions", json=body, headers=headers, timeout=300)
        if r.status_code in (401, 403):
            raise LLMError(f"{self.base} rejected the API key ({r.status_code}).")
        r.raise_for_status()
        return r.json()["choices"][0]

    def _chat(self, system, user, json_mode: dict | None, max_tokens):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        body = {"model": self.model, "temperature": 0, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": json_mode, "strict": False}}
        try:
            choice = self._post(body, headers)
            text = choice["message"].get("content") or ""
            if choice.get("finish_reason") == "length" and (json_mode or not text.strip()):
                # Cut off by the token limit: a "thinking" model spent budget on hidden reasoning (or a JSON reply was
                # truncated). Ask it not to think (not every server knows the option) and give it more room either way.
                body["max_tokens"] = max(max_tokens * 4, 1200)
                try:
                    choice = self._post({**body, "reasoning_effort": "none"}, headers)
                except httpx.HTTPStatusError:
                    choice = self._post(body, headers)
                text = choice["message"].get("content") or ""
        except httpx.ConnectError:
            raise LLMError(f"Can't reach {self.base}.")
        except httpx.HTTPStatusError as e:
            raise LLMError(f"API error {e.response.status_code}: {e.response.text[:200]}")
        if not text.strip():
            raise LLMError("The model returned an empty reply (it may be using its whole budget on hidden reasoning).")
        return text

    def complete_json(self, system, user, schema, max_tokens=2000):
        return parse_json_loose(self._chat(system + "\nRespond with a single JSON object only.", user, schema, max_tokens))

    def complete_text(self, system, user, max_tokens=800):
        return self._chat(system, user, None, max_tokens)
