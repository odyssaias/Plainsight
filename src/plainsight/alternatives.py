"""Suggest alternatives to the thing that was checked.

Sources (each can be switched off in Settings):
  - alternativeto.net, through search-result titles and snippets only. The site itself serves a bot-challenge page to
    scripts, and we do not try to get around that.
  - general web search results ("alternatives to X"), read page by page.
Names must appear verbatim in the text the model was shown, so it cannot invent products.
"""
from __future__ import annotations

import re

from .analyze import _norm, chunk_text, quote_in_text
from .llm import LLM, LLMError
from .models import Alternative, Evidence, Subject
from .sources import http, search
from .sources.tiers import classify

SYSTEM = (
    "You extract product and service names from text about alternatives. You are given text that lists or discusses "
    "alternatives to a named subject. Return ONLY alternatives that the text explicitly names as an alternative, "
    "replacement or similar option to the subject. Never add names from your own knowledge. 'quote' must be a verbatim "
    "snippet (max 40 words) copied from the text that names the alternative. 'why' is a short phrase (max 20 words) "
    "using only facts stated in the text. Skip the subject itself, generic categories, and unrelated products."
)
SCHEMA = {"type": "object", "properties": {"alternatives": {"type": "array", "items": {
    "type": "object", "properties": {"name": {"type": "string"}, "quote": {"type": "string"}, "why": {"type": "string"}},
    "required": ["name", "quote", "why"]}}}, "required": ["alternatives"]}

GENERIC = {"alternative", "alternatives", "other", "others", "free", "paid", "open source", "app", "apps", "software",
           "tool", "tools", "platform", "service", "services", "windows", "mac", "linux", "android", "ios", "web"}


def _alternativeto_text(subject: Subject, cfg: dict) -> tuple[str, str] | None:
    """Titles+snippets of alternativeto.net search hits -> one pseudo-document."""
    lines, seen = [], set()
    for q in (f"{subject.name} alternatives", f"alternatives to {subject.name}", f"{subject.name} open source alternative"):
        for hit in search.search(q, cfg, n=6, site="alternativeto.net"):
            key = (hit["title"], hit["snippet"][:60])
            if key in seen or not (hit["snippet"] or hit["title"]):
                continue
            seen.add(key)
            lines.append(f"{hit['title']}. {hit['snippet']}".strip())
    text = "\n\n".join(lines)
    return ("https://alternativeto.net/", text) if len(text) > 200 else None


def _web_docs(subject: Subject, cfg: dict, max_pages: int = 3) -> list[tuple[str, str, str]]:
    out = []
    for hit in search.search(f"best alternatives to {subject.name}", cfg, n=8):
        host = hit["url"].split("/")[2] if "//" in hit["url"] else ""
        if "alternativeto.net" in host:
            continue
        tier = classify(hit["url"], subject, cfg)
        if tier == "community":                    # forum threads: not a basis for suggestions either
            continue
        got = http.fetch_page(hit["url"], max_chars=20000)
        if got:
            out.append((hit["url"], got[0] or hit["title"], got[1]))
        if len(out) >= max_pages:
            break
    return out


def _priorities(profile: dict) -> str:
    from . import catalog
    from .profile import care
    bits = [f"{c.name} ({care(profile, c.id)}/5)" for c in catalog.categories().values() if care(profile, c.id) >= 4]
    s = "Things the user cares most about: " + (", ".join(bits) if bits else "no strong priorities set") + "."
    if profile.get("instructions"):
        s += f" Their note: {profile['instructions'][:300]}"
    return s


def _extract(llm: LLM, subject: Subject, label: str, text: str, profile: dict) -> list[dict]:
    found = []
    for ch in chunk_text(text, 9000)[:3]:
        user = (f"Subject: {subject.name} ({subject.kind})\nSource: {label}\n{_priorities(profile)}\n\n"
                f"--- TEXT START ---\n{ch}\n--- TEXT END ---\n\nList the alternatives to {subject.name} named in the text, "
                "preferring ones the text describes in ways relevant to what the user cares about.")
        try:
            raw = llm.complete_json(SYSTEM, user, SCHEMA, max_tokens=1500)
        except LLMError:
            continue
        for a in raw.get("alternatives", []) or []:
            name, quote = str(a.get("name", "")).strip(), str(a.get("quote", "")).strip()
            if not name or len(name) > 60 or not quote_in_text(quote, ch):
                continue
            if _norm(name) not in _norm(ch):                         # the name itself must be in the text
                continue
            found.append({"name": name, "quote": quote, "why": str(a.get("why", "")).strip()[:160]})
    return found


def find(subject: Subject, cfg: dict, profile: dict, llm: LLM, log=print) -> tuple[list[Alternative], str]:
    a = cfg.get("alternatives", {})
    if not a.get("enabled"):
        return [], ""
    if subject.kind == "place":
        return [], "Alternatives aren't suggested for places."
    cap = int(a.get("max_results", 5))
    sources: list[tuple[str, str, str, str]] = []         # (url, label, tier, text)
    notes = []
    if a.get("use_alternativeto", True):
        got = _alternativeto_text(subject, cfg)
        if got:
            sources.append((got[0], "AlternativeTo search results", "reference", got[1]))
        else:
            notes.append("AlternativeTo returned nothing readable for this search.")
    if a.get("use_web_search", False):
        for url, title, text in _web_docs(subject, cfg):
            sources.append((url, title, classify(url, subject, cfg), text))
    if not sources:
        return [], (notes[0] if notes else "No alternative sources are switched on.")
    subj_norm = {_norm(subject.name), _norm(subject.parent or "")}
    agg: dict[str, Alternative] = {}
    for url, label, tier, text in sources:
        log(f"Looking for alternatives in {label[:60]}")
        for f in _extract(llm, subject, label, text, profile):
            key = _norm(f["name"])
            if not key or key in subj_norm or key in GENERIC or key.startswith(_norm(subject.name) + " "):
                continue
            alt = agg.setdefault(key, Alternative(f["name"], f["why"]))
            if not alt.why and f["why"]:
                alt.why = f["why"]
            if not any(e.url == url for e in alt.sources):
                alt.sources.append(Evidence("suggested", f["quote"], url, label, tier))
    ranked = sorted(agg.values(), key=lambda x: -len(x.sources))[:cap]
    if not ranked:
        notes.append("No alternatives were found in the text that was read.")
    return ranked, " ".join(notes)
