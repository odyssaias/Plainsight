"""Decide how much a URL is allowed to prove."""
from __future__ import annotations

from urllib.parse import urlparse

from .. import catalog
from ..models import Subject


def host_of(url: str) -> str:
    h = (urlparse(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def _match(host: str, domain: str) -> bool:
    domain = domain.lower().lstrip(".")
    return host == domain or host.endswith("." + domain)


def disabled_sites(cfg: dict) -> list[str]:
    return [d.lower().strip() for d in cfg["sources"].get("disabled_sites", []) if d.strip()]


def is_off(domain: str, cfg: dict) -> bool:
    """True if the user switched this source (or a parent domain of it) off."""
    return any(_match(domain.lower(), d) for d in disabled_sites(cfg))


def classify(url: str, subject: Subject, cfg: dict) -> str:
    h = host_of(url)
    if not h:
        return "unvetted"
    if subject.site and _match(h, host_of("//" + subject.site) or subject.site):
        return "official"
    for d in cfg["sources"].get("custom_sites", []):
        if _match(h, d):
            return "user"
    if any(_match(h, d) for d in disabled_sites(cfg)):
        return "unvetted"                 # switched off: can be read in open mode but can never confirm anything
    cur = catalog.curated_sources()
    for s in cur["site"]:
        if _match(h, s["domain"]):
            return s["tier"]
    if h.endswith((".gov", ".gov.uk", ".europa.eu", ".gc.ca", ".gov.au")) or ".gov." in h:
        return "registry"
    if h.endswith((".edu", ".ac.uk")):
        return "reference"
    if any(_match(h, d) for d in cur["community"]["domains"]):
        return "community"
    return "unvetted"


def allowed(tier: str, mode: str) -> bool:
    """Which tiers may be read at all in each source mode."""
    if mode == "open":
        return True
    if mode == "custom":
        return tier in ("user", "official", "primary")
    return tier in ("primary", "official", "registry", "reference", "news", "user")   # curated


HANDLED_BY_CONNECTOR = {"wikipedia.org", "consumerrights.wiki", "openbeautyfacts.org", "sec.gov", "fec.gov"}     # fetched directly, not via search


def category_domains(cat_id: str, cfg: dict) -> list[str]:
    """Domains to search for a category, most specific (explicit category match) first."""
    mode = cfg["sources"]["mode"]
    user = list(cfg["sources"].get("custom_sites", []))
    if mode == "custom" and not cfg["sources"].get("add_to_curated", True):
        return user
    specific, generic = [], []
    for s in catalog.curated_sources()["site"]:
        if s["domain"] in HANDLED_BY_CONNECTOR or is_off(s["domain"], cfg):
            continue
        if cat_id in s["cats"]:
            specific.append(s["domain"])
        elif "*" in s["cats"]:
            generic.append(s["domain"])
    return user + specific + generic
