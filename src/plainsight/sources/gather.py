"""Collect evidence documents for one category of one subject, honoring the user's source mode."""
from __future__ import annotations

from .. import catalog
from ..models import Doc, Subject
from . import connectors, official, search
from .tiers import allowed, category_domains, classify, is_off

# Categories whose answers live mostly in the company's own legal documents
LEGAL_CATS = {"privacy", "security", "consumer_rights", "ai_usage", "parental"}
CRW_CATS = {"consumer_rights", "privacy", "security", "ai_usage"}


class Gatherer:
    """One per subject: caches the homepage + legal docs + Wikipedia so categories share them."""

    def __init__(self, subject: Subject, cfg: dict, log=print, profile: dict | None = None):
        self.s, self.cfg, self.log = subject, cfg, log
        self.profile = profile or {}
        self.mode = cfg["sources"]["mode"]
        self._wiki = self._legal = self._home = None
        self._shared_done = False

    def on(self, domain: str) -> bool:
        return not is_off(domain, self.cfg)

    def curated_on(self) -> bool:
        return self.mode != "custom" or self.cfg["sources"].get("add_to_curated", True)

    def prepare(self):
        """Resolve identity (wikidata -> official site / parent) and fetch shared documents."""
        s = self.s
        wiki = connectors.wikipedia(s) if self.curated_on() and self.on("wikipedia.org") else None
        self._wiki = wiki
        connectors.wikidata_facts(s)
        if s.kind in ("company", "product", "service", "person") and s.site:
            self._home = official.home(s)
            self._legal = official.legal_docs(s, self._home)
            self.log(f"Official site: {s.site}" + (f"  (parent: {s.parent})" if s.parent else ""))
        self._shared_done = True

    def docs_for(self, cat_id: str) -> list[Doc]:
        s, cfg = self.s, self.cfg
        cap = int(cfg["sources"].get("max_docs_per_category", 6))
        docs: list[Doc] = []
        seen: set[str] = set()

        def add(d: Doc):
            if d.url in seen:
                return
            if not allowed(d.tier, self.mode) and d.origin != "official-topic":
                return
            seen.add(d.url)
            docs.append(d)

        # 1) structured / open-data connectors (curated + open modes)
        if self.curated_on():
            if cat_id in LEGAL_CATS and self.on("tosdr.org"):
                for d in connectors.tosdr(s):
                    add(d)
            if cat_id in CRW_CATS and self.on("consumerrights.wiki"):
                for d in connectors.consumer_rights_wiki(s):
                    add(d)
            if cat_id in ("animal_rights", "religious", "environment") or cat_id == "parental":
                for d in connectors.open_food_facts(s):
                    add(d)
            if cat_id in ("religious", "animal_rights", "parental", "privacy"):
                for d in connectors.osm_place(s):
                    add(d)
            if self._wiki:
                add(self._wiki)

        # 2) the subject's own documents
        if cat_id in LEGAL_CATS:
            for d in self._legal or []:
                add(d)
        for d in official.topic_pages(s, cat_id, self._home):
            add(d)

        # 3) searched sources
        cat = catalog.effective_categories(self.profile)[cat_id]
        base_q = f'{s.name} {cat.search_terms}'
        if s.kind == "place" and s.near:
            base_q = f"{s.name} {s.near} {cat.search_terms}"
        n_search = 0
        if self.mode in ("curated", "custom"):
            for dom in category_domains(cat_id, cfg)[:8]:
                if len(docs) >= cap + 4 or n_search >= 8:
                    break
                n_search += 1
                for hit in search.search(base_q, cfg, n=2, site=dom):
                    if not _relevant(hit, s):
                        continue
                    tier = classify(hit["url"], s, cfg)
                    if not allowed(tier, self.mode):
                        continue
                    from . import http
                    got = http.fetch_page(hit["url"])
                    if got:
                        add(Doc(hit["url"], got[0] or hit["title"], got[1], tier, "search"))
        else:  # open: general search, then tier whatever comes back (community stays "reported" only)
            for hit in search.search(base_q, cfg, n=8):
                if not _relevant(hit, s):
                    continue
                tier = classify(hit["url"], s, cfg)
                from . import http
                got = http.fetch_page(hit["url"])
                if got:
                    add(Doc(hit["url"], got[0] or hit["title"], got[1], tier, "search"))
        return docs[: cap + 4]


def _relevant(hit: dict, s: Subject) -> bool:
    blob = (hit["title"] + " " + hit["snippet"] + " " + hit["url"]).lower()
    toks = [t for t in s.name.lower().replace("&", " ").split() if len(t) > 2]
    return bool(toks) and all(t in blob for t in toks[:2])
