"""Direct, structured lookups against open data sources. No web search needed."""
from __future__ import annotations

import re

import httpx

from ..models import Doc, Subject
from . import http

WP = "https://en.wikipedia.org/w/api.php"
WIKIDATA = "https://www.wikidata.org/w/api.php"


# ------------------------------------------------------------------ Wikidata helpers


def wikidata_search(name: str) -> str:
    """Best exact-label Wikidata item id for a name ('' if there is no exact match)."""
    try:
        d = http.get_json(WIKIDATA, {"action": "wbsearchentities", "search": name, "language": "en",
                                     "format": "json", "limit": 5, "type": "item"})
    except (httpx.HTTPError, ValueError):
        return ""
    want = re.sub(r"[^a-z0-9]", "", name.lower())
    for hit in d.get("search", []):
        if re.sub(r"[^a-z0-9]", "", str(hit.get("label") or "").lower()) == want:
            return str(hit["id"])
    return ""


def wikidata_entities(ids: list[str]) -> dict:
    try:
        return http.get_json(WIKIDATA, {"action": "wbgetentities", "ids": "|".join(ids), "props": "labels|claims",
                                        "languages": "en", "format": "json"}).get("entities", {})
    except (httpx.HTTPError, ValueError):
        return {}


def wikidata_labels(ids: list[str]) -> list[str]:
    ents = wikidata_entities(list(dict.fromkeys(ids))[:20])
    out = []
    for i in ids:
        lab = (ents.get(i) or {}).get("labels", {}).get("en", {}).get("value")
        if lab and lab not in out:
            out.append(lab)
    return out


def claim_ids(entity: dict, prop: str) -> list[str]:
    out = []
    for c in entity.get("claims", {}).get(prop, []) or []:
        v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(v, dict) and v.get("id"):
            out.append(str(v["id"]))
    return out


def wikipedia(subject: Subject, max_chars: int = 25000) -> Doc | None:
    """Best-matching Wikipedia article for the subject (also fills in wikidata id)."""
    try:
        q = subject.name + (" company" if subject.kind == "company" else "")
        s = http.get_json(WP, {"action": "query", "list": "search", "srsearch": q, "srlimit": 3, "format": "json"})
        hits = s["query"]["search"]
        if not hits:
            return None
        want = re.sub(r"[^a-z0-9]", "", subject.name.lower())
        best = next((h for h in hits if want in re.sub(r"[^a-z0-9]", "", h["title"].lower())), None)
        if best is None:
            return None
        d = http.get_json(WP, {"action": "query", "prop": "extracts|pageprops", "explaintext": 1, "exlimit": 1,
                               "titles": best["title"], "format": "json", "redirects": 1})
        page = next(iter(d["query"]["pages"].values()))
        text = (page.get("extract") or "")[:max_chars]
        if len(text) < 300:
            return None
        if not subject.wikidata_id:
            subject.wikidata_id = page.get("pageprops", {}).get("wikibase_item", "")
        return Doc("https://en.wikipedia.org/wiki/" + best["title"].replace(" ", "_"), best["title"] + " - Wikipedia",
                   text, "reference", "wikipedia")
    except (httpx.HTTPError, KeyError, StopIteration, ValueError):
        return None


def wikidata_facts(subject: Subject) -> str:
    """Ownership/website/country from Wikidata -> short plain-text note (used to fill subject.parent/site)."""
    if not subject.wikidata_id:
        subject.wikidata_id = wikidata_search(subject.name)   # exact label match only
    if not subject.wikidata_id:
        return ""
    try:
        d = http.get_json("https://www.wikidata.org/w/api.php", {
            "action": "wbgetentities", "ids": subject.wikidata_id, "props": "claims|descriptions",
            "languages": "en", "format": "json"})
        e = d["entities"][subject.wikidata_id]
        claims = e.get("claims", {})

        def first(prop):
            c = claims.get(prop)
            return c[0]["mainsnak"].get("datavalue", {}).get("value") if c else None
        site = first("P856")
        if site and not subject.site:
            subject.site = re.sub(r"^https?://(www\.)?", "", site).split("/")[0]
        cik = first("P5531")
        if isinstance(cik, str) and cik.strip().isdigit() and not subject.cik:
            subject.cik = cik.strip().zfill(10)
        parent = first("P749") or first("P127")
        if isinstance(parent, dict) and parent.get("id"):
            lab = http.get_json("https://www.wikidata.org/w/api.php", {
                "action": "wbgetentities", "ids": parent["id"], "props": "labels|claims", "languages": "en", "format": "json"})
            pe = lab["entities"][parent["id"]]
            subject.parent = pe["labels"]["en"]["value"]
            pc = pe.get("claims", {}).get("P5531")
            pv = pc[0]["mainsnak"].get("datavalue", {}).get("value") if pc else None
            if isinstance(pv, str) and pv.strip().isdigit():
                subject.parent_cik = pv.strip().zfill(10)
        return ""
    except (httpx.HTTPError, KeyError, ValueError):
        return ""


def tosdr(subject: Subject) -> list[Doc]:
    """ToS;DR: human-reviewed points about a service's terms and privacy practices."""
    if not (subject.site or subject.name):
        return []
    try:
        q = subject.site or subject.name
        res = http.get_json("https://api.tosdr.org/search/v4/", {"query": q})
        services = res.get("parameters", {}).get("services", [])
        want = (subject.site or "").lower()
        svc = None
        for s in services:
            if want and any(u.lower() == want or want.endswith("." + u.lower()) or u.lower().endswith("." + want)
                            for u in s.get("urls", [])):
                svc = s
                break
        if svc is None and not want and services:
            svc = services[0]
        if svc is None:
            return []
        raw = http.get_json("https://api.tosdr.org/service/v3/", {"id": svc["id"]})
        d = raw.get("parameters", raw)
        lines = [f"ToS;DR review of {d.get('name')}. Overall grade: {d.get('rating')}."]
        for p in d.get("points", []):
            if p.get("status") != "approved":
                continue
            c = p.get("case", {})
            lines.append(f"[{c.get('classification', '?')}] {c.get('title') or p.get('title')}")
        if len(lines) < 3:
            return []
        return [Doc(f"https://tosdr.org/en/service/{d.get('id')}", f"ToS;DR: {d.get('name')}", "\n".join(lines),
                    "reference", "tosdr")]
    except (httpx.HTTPError, KeyError, ValueError):
        return []


def osm_place(subject: Subject) -> list[Doc]:
    """OpenStreetMap tags (diet:halal, diet:vegan, ...) for a named place near a location."""
    if subject.kind != "place" or not subject.near:
        return []
    try:
        g = http.get_json("https://nominatim.openstreetmap.org/search", {
            "q": f"{subject.name}, {subject.near}", "format": "jsonv2", "addressdetails": 0,
            "extratags": 1, "namedetails": 0, "limit": 3})
        out = []
        for hit in g[:3]:
            tags = hit.get("extratags") or {}
            interesting = {k: v for k, v in tags.items()
                           if k.startswith(("diet:", "cuisine", "smoking", "wheelchair", "outdoor_seating", "internet_access",
                                            "opening_hours", "website", "brand", "operator", "religion", "denomination",
                                            "alcohol", "amenity", "toilets", "kids", "changing_table"))}
            if not interesting:
                continue
            body = (f"OpenStreetMap record: {hit.get('display_name')}\n"
                    + "\n".join(f"{k} = {v}" for k, v in interesting.items()))
            out.append(Doc(f"https://www.openstreetmap.org/{hit.get('osm_type')}/{hit.get('osm_id')}",
                           f"OpenStreetMap: {hit.get('name') or subject.name}", body, "registry", "osm"))
        return out
    except (httpx.HTTPError, KeyError, ValueError):
        return []


def open_food_facts(subject: Subject) -> list[Doc]:
    if subject.kind != "product":
        return []
    try:
        d = http.get_json("https://world.openfoodfacts.org/cgi/search.pl", {
            "search_terms": subject.name, "search_simple": 1, "json": 1, "page_size": 2,
            "fields": "code,product_name,brands,labels,ingredients_text,ingredients_analysis_tags,allergens,quantity"})
        out = []
        for p in d.get("products", [])[:2]:
            body = "\n".join(f"{k}: {v}" for k, v in p.items() if v)
            if len(body) > 60:
                out.append(Doc(f"https://world.openfoodfacts.org/product/{p.get('code')}",
                               f"Open Food Facts: {p.get('product_name')}", body, "reference", "openfoodfacts"))
        return out
    except (httpx.HTTPError, KeyError, ValueError):
        return []


CRW = "https://consumerrights.wiki/api.php"


def consumer_rights_wiki(subject: Subject, max_pages: int = 4, max_chars: int = 25000) -> list[Doc]:
    """Consumer Rights Wiki (CC BY-SA): documented consumer-hostile practices, per company/product and per incident."""
    if subject.kind == "place" or not subject.name.strip():
        return []
    try:
        res = http.get_json(CRW, {"action": "query", "list": "search", "srsearch": f'intitle:"{subject.name}"',
                                  "srnamespace": 0, "srlimit": 12, "format": "json"})
        want = re.sub(r"[^a-z0-9 ]", "", subject.name.lower()).split()
        hits = []
        for h in res.get("query", {}).get("search", []):
            title_toks = re.sub(r"[^a-z0-9 ]", " ", h["title"].lower()).split()
            if want and all(w in title_toks for w in want):
                exact = re.sub(r"[^a-z0-9]", "", h["title"].lower()) == re.sub(r"[^a-z0-9]", "", subject.name.lower())
                hits.append((0 if exact else 1, -h.get("size", 0), h["title"]))
        hits.sort()
        out = []
        for _, _, title in hits[:max_pages]:
            d = http.get_json(CRW, {"action": "query", "prop": "extracts", "explaintext": 1, "exlimit": 1,
                                    "titles": title, "format": "json", "redirects": 1})
            page = next(iter(d["query"]["pages"].values()))
            text = (page.get("extract") or "")[:max_chars]
            if len(text) > 300:
                out.append(Doc("https://consumerrights.wiki/w/" + title.replace(" ", "_"),
                               f"{title} - Consumer Rights Wiki", text, "reference", "consumerrights.wiki"))
        return out
    except (httpx.HTTPError, KeyError, StopIteration, ValueError):
        return []
