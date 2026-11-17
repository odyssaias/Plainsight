"""Fetch the subject's own pages (privacy/terms/sustainability/...). These are self-reported claims."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .. import catalog
from ..models import Doc, Subject
from . import http

LEGAL_PATHS = {
    "privacy": ["/privacy", "/privacy-policy", "/legal/privacy", "/legal/privacy-policy", "/privacy-notice", "/policies/privacy"],
    "terms": ["/terms", "/terms-of-service", "/terms-of-use", "/legal/terms", "/tos", "/policies/terms", "/eula"],
}
JUNK = ("cookie", "do not sell", "preferences", "settings", "login", "signin", "cart", "careers/search")


def home(subject: Subject) -> tuple[str, str] | None:
    if not subject.site:
        return None
    for base in (f"https://{subject.site}", f"https://www.{subject.site}"):
        try:
            r = http.client().get(base)
            if r.status_code == 200 and "html" in r.headers.get("content-type", ""):
                return str(r.url), r.text
        except httpx.HTTPError:
            continue
    return None


def _links(html: str, base: str, keywords: list[str], site: str, limit: int = 3) -> list[str]:
    scored = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        url = urljoin(base, href).split("#")[0]
        host = (urlparse(url).hostname or "").removeprefix("www.")
        if site and not (host == site or host.endswith("." + site)):
            continue
        blob = (a.get_text(" ", strip=True) + " " + urlparse(url).path).lower()
        if any(j in blob for j in JUNK):
            continue
        hits = sum(1 for k in keywords if k in blob)
        if hits:
            scored.append((hits, len(urlparse(url).path), url))
    scored.sort(key=lambda x: (-x[0], x[1]))
    seen, out = set(), []
    for _, _, u in scored:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out[:limit]


def legal_docs(subject: Subject, html_base: tuple[str, str] | None) -> list[Doc]:
    """Privacy policy + terms: legally binding, so tier=primary."""
    if not subject.site:
        return []
    docs = []
    base, html = html_base or (f"https://{subject.site}", "")
    for kind, kws in (("privacy", ["privacy"]), ("terms", ["terms of", "terms and", "terms &", "/terms", "user agreement", "eula"])):
        cands = _links(html, base, kws, subject.site, 3) if html else []
        cands += [f"https://{subject.site}{p}" for p in LEGAL_PATHS[kind]]
        best = None
        for u in cands[:8]:
            got = http.fetch_page(u)
            if got and (best is None or len(got[1]) > len(best[2])):
                best = (u, got[0], got[1])
                if len(got[1]) > 4000:
                    break
        if best:
            docs.append(Doc(best[0], best[1] or f"{subject.name} {kind}", best[2], "primary", f"official-{kind}"))
    return docs


def topic_pages(subject: Subject, cat_id: str, html_base: tuple[str, str] | None, limit: int = 2) -> list[Doc]:
    """The company's own pages on a topic (sustainability, careers, halal menu...). Tier=official (a claim)."""
    if not html_base or not subject.site:
        return []
    cat = catalog.categories()[cat_id]
    base, html = html_base
    out = []
    for u in _links(html, base, cat.link_keywords, subject.site, limit):
        got = http.fetch_page(u)
        if got:
            out.append(Doc(u, got[0], got[1], "official", "official-topic"))
    return out
