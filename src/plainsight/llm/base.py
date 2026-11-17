from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod


class LLMError(RuntimeError):
    pass


class LLM(ABC):
    name = "llm"
    model = ""

    @abstractmethod
    def complete_json(self, system: str, user: str, schema: dict, max_tokens: int = 2000) -> dict:
        """Return a dict matching `schema`. Implementations use native structured output when available."""

    @abstractmethod
    def complete_text(self, system: str, user: str, max_tokens: int = 800) -> str: ...

    def check(self) -> str:
        """Cheap connectivity test. Returns a human-readable status or raises LLMError."""
        out = self.complete_text("Reply with the single word: ok", "ping", max_tokens=8)
        return f"{self.name}:{self.model} responded: {out.strip()[:40]!r}"


def parse_json_loose(text: str) -> dict:
    """Models without strict structured output wrap JSON in prose/fences; dig it out."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    i, j = text.find("{"), text.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(text[i:j + 1])
        except json.JSONDecodeError:
            pass
    raise LLMError(f"model did not return valid JSON: {text[:200]!r}")
