"""Loads the category/fact catalog, presets and curated source list shipped with the app.

Besides the built-in categories under ``data/categories``, a profile can define its own
categories (``profile["custom_categories"]``). They are ordinary categories with ordinary
facts, so extraction, verification, scoring and the UI treat them the same way. The
normaliser here is the single place that decides what a valid custom category is; the web
API calls it when saving, and the pipeline calls it again when loading (a hand-edited
profile.toml must not be able to inject unknown ids or huge lists).
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources

from .models import KINDS

MAX_CUSTOM_CATEGORIES = 10
MAX_CUSTOM_FACTS = 20


@dataclass
class Fact:
    id: str
    q: str
    applies: list[str]
    default: int                   # stance used when the user has not chosen one
    hint: str = ""                # clarifies edge cases for the extractor and the checker


@dataclass
class Category:
    id: str
    name: str
    blurb: str
    link_keywords: list[str]
    search_terms: str
    facts: list[Fact] = field(default_factory=list)
    custom: bool = False           # defined by the user, not shipped with the app


def _data(*parts: str):
    return resources.files("plainsight").joinpath("data", *parts)


@lru_cache
def categories() -> dict[str, Category]:
    out: dict[str, Category] = {}
    for p in sorted(_data("categories").iterdir(), key=lambda x: x.name):
        if not p.name.endswith(".toml"):
            continue
        d = tomllib.loads(p.read_text())
        out[d["id"]] = Category(
            d["id"], d["name"], d["blurb"], d.get("link_keywords", []), d.get("search_terms", ""),
            [Fact(f["id"], f["q"], f["applies"], f.get("default", 0), f.get("hint", "")) for f in d["fact"]])
    return out


@lru_cache
def all_facts() -> dict[str, Fact]:
    return {f.id: f for c in categories().values() for f in c.facts}


@lru_cache
def presets() -> dict[str, dict]:
    return tomllib.loads(_data("presets", "presets.toml").read_text())


@lru_cache
def curated_sources() -> dict:
    return tomllib.loads(_data("sources", "curated.toml").read_text())


# ------------------------------------------------------------------ custom categories


def _slug(text, limit: int = 40) -> str:
    """Lowercase id-safe slug. Empty string if nothing usable is left."""
    s = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")
    return s[:limit].strip("_")


def clean_custom_categories(raw) -> list[dict]:
    """Return the canonical, safe form of a profile's custom categories (possibly empty).

    Rules, all enforced silently because this also runs on hand-edited TOML:
      * at most MAX_CUSTOM_CATEGORIES categories, at most MAX_CUSTOM_FACTS questions each;
      * category ids are slugs and may not shadow a built-in category;
      * fact ids are always ``custom.<category>.<slug>`` and unique across the catalog;
      * ``applies`` is limited to real subject kinds (default: all of them);
      * a category with no usable question is dropped.
    """
    if not isinstance(raw, list):
        return []
    builtin_cats = set(categories())
    builtin_facts = set(all_facts())
    out: list[dict] = []
    used_cats: set[str] = set()
    used_facts: set[str] = set()
    for item in raw:
        if len(out) >= MAX_CUSTOM_CATEGORIES:
            break
        if not isinstance(item, dict):
            continue
        cid = _slug(item.get("id") or item.get("name"), 32)
        if not cid or cid in builtin_cats or cid in used_cats:
            continue
        name = str(item.get("name") or cid.replace("_", " ").title()).strip()[:80] or cid
        raw_facts = item.get("facts")
        if not isinstance(raw_facts, list):
            continue
        prefix = f"custom.{cid}."
        facts: list[dict] = []
        for i, f in enumerate(raw_facts[:MAX_CUSTOM_FACTS]):
            if isinstance(f, str):
                f = {"q": f}
            if not isinstance(f, dict):
                continue
            q = str(f.get("q") or "").strip()[:300]
            if not q:
                continue
            fid = str(f.get("id") or f"q{i + 1}").strip()
            if fid.startswith(prefix):
                fid = fid[len(prefix):]
            fid = _slug(fid, 32) or f"q{i + 1}"
            full = prefix + fid
            while full in builtin_facts or full in used_facts:
                full += "_x"
            applies = [k for k in (f.get("applies") or list(KINDS)) if k in KINDS]
            try:
                default = max(-1, min(1, int(f.get("default", 0))))
            except (TypeError, ValueError):
                default = 0
            facts.append({"id": full, "q": q, "applies": applies or list(KINDS),
                          "default": default, "hint": str(f.get("hint") or "")[:300]})
        if not facts:
            continue
        keywords = item.get("link_keywords")
        if not isinstance(keywords, list):
            keywords = [w for w in re.split(r"[^a-z0-9]+", " ".join(name.lower().split())) if len(w) > 2]
        used_cats.add(cid)
        used_facts.update(x["id"] for x in facts)
        out.append({
            "id": cid,
            "name": name,
            "blurb": str(item.get("blurb") or "Your own category").strip()[:200],
            "search_terms": str(item.get("search_terms") or name).strip()[:200],
            "link_keywords": [str(k).strip().lower()[:40] for k in keywords[:12] if str(k).strip()],
            "facts": facts,
        })
    return out


def custom_categories(profile: dict | None) -> dict[str, Category]:
    """Parse a profile's custom categories into Category objects (empty on any problem)."""
    out: dict[str, Category] = {}
    for d in clean_custom_categories((profile or {}).get("custom_categories")):
        out[d["id"]] = Category(
            d["id"], d["name"], d["blurb"], d["link_keywords"], d["search_terms"],
            [Fact(f["id"], f["q"], f["applies"], f["default"], f["hint"]) for f in d["facts"]],
            custom=True)
    return out


def effective_categories(profile: dict | None) -> dict[str, Category]:
    """Built-in categories plus the profile's own. Custom ids can never shadow a built-in one."""
    out = dict(categories())
    for cid, cat in custom_categories(profile).items():
        if cid not in out:
            out[cid] = cat
    return out


def effective_facts(profile: dict | None) -> dict[str, Fact]:
    return {f.id: f for c in effective_categories(profile).values() for f in c.facts}
