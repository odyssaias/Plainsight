from __future__ import annotations

from ..config import resolve_key
from .anthropic import Anthropic
from .base import LLM, LLMError
from .ollama import Ollama
from .openai_compat import OpenAICompat

PROVIDERS = {"ollama": Ollama, "openai": OpenAICompat, "anthropic": Anthropic}


def make_llm(cfg: dict) -> LLM:
    c = cfg["llm"]
    prov = c.get("provider", "ollama")
    if prov not in PROVIDERS:
        raise LLMError(f"unknown provider '{prov}' (choose: {', '.join(PROVIDERS)})")
    return PROVIDERS[prov](model=c["model"], base_url=c.get("base_url", ""), api_key=resolve_key(c))


def make_verify_llm(cfg: dict) -> LLM:
    """The AI used for the quote-checking pass: the main one unless the user picked a different one."""
    v, m = cfg.get("verify", {}), cfg["llm"]
    prov, model = v.get("provider") or "", v.get("model") or ""
    if not prov and not model:
        return make_llm(cfg)
    prov = prov or m["provider"]
    if prov not in PROVIDERS:
        raise LLMError(f"unknown provider '{prov}' for the checking AI")
    same = prov == m["provider"]
    model = model or (m["model"] if same else "")
    if not model:
        raise LLMError("Choose a model for the checking AI.")
    base = v.get("base_url") or (m.get("base_url", "") if same else "")
    key = resolve_key(v) or (resolve_key(m) if same else "")
    return PROVIDERS[prov](model=model, base_url=base, api_key=key)


__all__ = ["LLM", "LLMError", "make_llm", "make_verify_llm", "PROVIDERS"]
