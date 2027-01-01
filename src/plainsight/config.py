"""User config + profile on disk (platformdirs: ~/.config on Linux, %APPDATA% on Windows)."""
from __future__ import annotations

import json
import os
import re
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


OWNER = "me"                            # the owner's profile lives at the top level


def profile_path(slug: str | None = None) -> Path:
    """Where one person's values live. Anybody but the owner gets users/<slug>/profile.toml."""
    slug = slug or OWNER
    return PROFILE_PATH if slug == OWNER else CONFIG_DIR / "users" / slug / "profile.toml"


def history_dir(slug: str | None = None, base: Path | None = None) -> Path:
    """Per-person report history; the owner keeps the original directory."""
    slug = slug or OWNER
    root = base or HISTORY_DIR
    return root if slug == OWNER else root / slug


def load_profile(slug: str | None = None) -> dict:
    return _load(profile_path(slug), DEFAULT_PROFILE)


def save_profile(p: dict, slug: str | None = None) -> None:
    _save(profile_path(slug), p)


def resolve_key(section: dict, key: str = "api_key") -> str:
    env = section.get(key + "_env") or ""
    return (os.environ.get(env, "") if env else "") or section.get(key, "")


# The fields holding secrets, shared by the settings form, the JSON API and the MCP tools so
# that no surface can echo a stored key back to an agent or a browser.
SECRET_KEYS = {("llm", "api_key"), ("sources", "search_api_key"), ("sources", "fec_api_key"), ("verify", "api_key")}
# names only: the LLM registry itself lives in llm/ (which imports this module), so a test
# pins these to llm.PROVIDERS rather than importing it back here.
PROVIDER_NAMES = ("ollama", "openai", "anthropic")
MODES = ("curated", "custom", "open")
SEARCH = ("yahoo", "bing", "brave", "searxng", "none")


def mask_config(cfg: dict) -> dict:
    """Copy with every secret blanked, plus `<key>_set` so a form can tell 'stored' from 'empty'."""
    out = json.loads(json.dumps(cfg))
    for sec, key in SECRET_KEYS:
        out[sec][key + "_set"] = bool(cfg[sec].get(key))
        out[sec][key] = ""
    return out


def merge_config(cur: dict, new: dict) -> dict:
    """Apply a settings form to the saved config. Empty secret = keep; '__clear__' = remove.

    This is the only writer of a config dict: it clamps ints, normalises domain lists to bare
    hosts and rejects unknown providers/modes, so the web form and the MCP tools cannot drift.
    """
    cfg = json.loads(json.dumps(cur))
    for sec in ("llm", "sources", "alternatives", "verify"):
        for k, v in (new.get(sec) or {}).items():
            if k not in cfg[sec] or k.endswith("_set"):
                continue
            if (sec, k) in SECRET_KEYS:
                if v == "__clear__":
                    cfg[sec][k] = ""
                elif v:
                    cfg[sec][k] = str(v).strip()
                continue
            if isinstance(cfg[sec][k], bool):
                cfg[sec][k] = bool(v)
            elif isinstance(cfg[sec][k], int):
                cfg[sec][k] = max(0 if k == "concurrency" else 1, min(20, int(v)))
            elif isinstance(cfg[sec][k], list):
                items = v if isinstance(v, list) else str(v).splitlines()
                cfg[sec][k] = [normalise_domain(x) for x in items if str(x).strip()]
            else:
                cfg[sec][k] = str(v).strip()
    if cfg["llm"]["provider"] not in PROVIDER_NAMES:
        raise ValueError(f"unknown provider {cfg['llm']['provider']!r}")
    if cfg["verify"]["provider"] and cfg["verify"]["provider"] not in PROVIDER_NAMES:
        raise ValueError(f"unknown provider {cfg['verify']['provider']!r} for the checking AI")
    if cfg["sources"]["mode"] not in MODES:
        raise ValueError(f"unknown source mode {cfg['sources']['mode']!r}")
    if cfg["sources"]["search_provider"] not in SEARCH:
        raise ValueError(f"unknown search provider {cfg['sources']['search_provider']!r}")
    return cfg


def normalise_domain(value: str) -> str:
    """`https://www.Example.com/path` -> `example.com`: pasted URLs become bare hosts."""
    return re.sub(r"^https?://|/.*$", "", str(value).strip().lower()).removeprefix("www.")
