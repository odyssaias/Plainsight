"""Loads the category/fact catalog, presets and curated source list shipped with the app."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources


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
