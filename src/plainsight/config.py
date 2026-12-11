"""User config + profile on disk (platformdirs: ~/.config on Linux, %APPDATA% on Windows)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

import tomli_w
from platformdirs import user_cache_dir, user_config_dir, user_data_dir

APP = "plainsight"
CONFIG_DIR = Path(os.environ.get("PLAINSIGHT_HOME") or user_config_dir(APP))
CACHE_DIR = Path(os.environ.get("PLAINSIGHT_CACHE") or user_cache_dir(APP))
CONFIG_PATH = CONFIG_DIR / "config.toml"
PROFILE_PATH = CONFIG_DIR / "profile.toml"
HISTORY_DIR = (CONFIG_DIR if os.environ.get("PLAINSIGHT_HOME") else Path(user_data_dir(APP))) / "history"

DEFAULT_CONFIG = {
    "llm": {
        "provider": "ollama",          # ollama | openai | anthropic
        "model": "qwen3:8b-q4_K_M",
        "base_url": "",                 # blank = provider default; set for LM Studio, OpenRouter, vLLM, ...
        "api_key": "",                  # or use api_key_env
        "api_key_env": "",              # e.g. "OPENAI_API_KEY": read the key from this env var
    },
    "sources": {
        "mode": "curated",              # curated | custom | open
        "custom_sites": [],             # used by mode=custom (and added to curated if add_to_curated)
        "add_to_curated": True,
        "search_provider": "yahoo",     # yahoo | bing | brave | searxng | none
        "search_api_key": "",
        "search_api_key_env": "",
        "searxng_url": "http://localhost:8080",
        "max_docs_per_category": 6,
        # curated sources the user has switched off (any domain; subdomains included)
        "disabled_sites": ["crueltyfree.peta.org"],
        "fec_api_key": "",              # free key from https://api.data.gov/signup (the shared demo key runs out almost at once)
        "fec_api_key_env": "",
        "contact_email": "",            # SEC requires a real contact in the User-Agent for filings downloads; blank = SEC skipped
    },
    "verify": {
        "enabled": True,                # re-read every extracted quote in context and keep only ones that truly answer
        "provider": "", "model": "",    # blank = use the same AI as extraction; set both to use a different one
        "base_url": "", "api_key": "", "api_key_env": "",
        "concurrency": 0,               # parallel checks; 0 = auto (1 for Ollama, 4 for cloud APIs)
    },
    "alternatives": {
        "enabled": False,               # master switch: suggest alternatives to whatever was checked
        "use_alternativeto": True,      # look at alternativeto.net (via search; the site blocks scripts)
        "use_web_search": False,        # also read general web search results for "alternatives to X"
        "max_results": 5,
    },
}

DEFAULT_PROFILE = {
    "care": {},                         # category id -> 0..5   (missing = 3)
    "stances": {},                      # fact id -> -1 avoid | 0 ignore | +1 prefer
    "deal_breakers": [],                # fact ids; a hit caps the verdict
    "custom_questions": [],             # [{q, stance, deal_breaker}] free-form yes/no checks
    "custom_categories": [],            # [{id, name, blurb, search_terms, link_keywords, facts:[{id,q,applies,default,hint}]}]
    "instructions": "",                 # free text, used when writing the summary
    "presets": [],
    "preset_log": {},                   # what each applied preset changed, so it can be undone
}


def _merge(base: dict, over: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _load(path: Path, default: dict) -> dict:
    if path.exists():
        with open(path, "rb") as f:
            return _merge(default, tomllib.load(f))
    return _merge(default, {})


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        tomli_w.dump(data, f)
    if "key" in path.name or path.name == "config.toml":
        try:
            path.chmod(0o600)
        except OSError:
            pass


def load_config() -> dict:
    return _load(CONFIG_PATH, DEFAULT_CONFIG)


def save_config(cfg: dict) -> None:
    _save(CONFIG_PATH, cfg)


def load_profile() -> dict:
    return _load(PROFILE_PATH, DEFAULT_PROFILE)


def save_profile(p: dict) -> None:
    _save(PROFILE_PATH, p)


def resolve_key(section: dict, key: str = "api_key") -> str:
    env = section.get(key + "_env") or ""
    return (os.environ.get(env, "") if env else "") or section.get(key, "")
