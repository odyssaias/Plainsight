"""Certifier lists and certification-label databases, queried directly.

Two kinds of source, both structured rather than "a page the AI reads":

  * Open Food Facts labels: volunteer-entered certification tags on products
    (organic, Fairtrade, FSC, halal, kosher, vegan). Good coverage for food.
  * ENERGY STAR's certified-model index (US EPA/DOE): actually certified models,
    keyed by brand and model name.

Rules are the same as every other connector: report only what the record actually
shows, put the method and its limits in the note, never turn "not found" into "no".
"""
from __future__ import annotations

import re

import httpx

from ..models import Finding, Subject
from . import http

OFF = "https://world.openfoodfacts.org"
ES_DATASET = "https://data.energystar.gov/resource/8wj2-sec8.json"
ES_WHERE_LIMIT = 40          # brand-name matches fetched before local filtering; keeps the query cheap

# Label tags that a recognized certifier issues. Volunteer-entered in Open Food Facts.
ENV_LABELS = {
    "organic": ("en:organic", "en:eu-organic", "en:usda-organic"),
    "fair trade": ("en:fair-trade", "en:fairtrade-international", "en:fairtrade"),
    "sustainable forestry": ("en:fsc", "en:fsc-mix", "en:pefc", "en:rainforest-alliance"),
    "responsible farming": ("en:utz-certified",),
}
HALAL_LABELS = ("en:halal",)
KOSHER_LABELS = ("en:kosher",)
VEGAN_LABELS = ("en:vegan", "en:vegan-society", "en:vegan-society-approved")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _tokens(text: str) -> list[str]:
    return [t for t in re.sub(r"[^a-z0-9 ]", " ", text.lower()).split() if t]


def _brand_match(candidate: str, name: str) -> bool:
    """Same rule used elsewhere: every token of the subject name appears in the record's name."""
    want, got = _tokens(name), set(_tokens(candidate))
    return bool(want) and all(t in got for t in want)


def _off_products(subject: Subject, page_size: int = 100) -> list[dict]:
    slug = _slug(subject.name)
    if not slug:
        return []
    d = http.get_json(f"{OFF}/api/v2/search", {
        "brands_tags": slug, "page_size": page_size,
        "fields": "code,product_name,brands,labels_tags"})
    return [p for p in d.get("products", []) if isinstance(p, dict)]


def _labels_of(products: list[dict]) -> list[set[str]]:
    return [{str(t).lower() for t in (p.get("labels_tags") or [])} for p in products]


def _count(labels: list[set[str]], wanted: tuple[str, ...]) -> int:
    return sum(1 for tags in labels if any(w in tags for w in wanted))


def label_findings(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    """Certification labels on this brand's products in Open Food Facts."""
    want = {"env.certified", "rel.halal_certified", "rel.kosher_certified", "an.vegan_options"} & active
    if not want or subject.kind not in ("company", "product"):
        return [], []
    try:
        products = _off_products(subject)
    except (httpx.HTTPError, ValueError):
        return [], []
    if not products:
        return [], []
    labels = _labels_of(products)
    n = len(products)
    brand = f'"{subject.name}"'
    url = f"{OFF}/brand/{_slug(subject.name)}"
    note = ("From Open Food Facts, an open volunteer-edited products database: labels are entered by contributors from "
            "packaging and are not checked against the certifier. A brand's absence from a label list is not read as 'no'.")
    out: list[Finding] = []
    if "env.certified" in want:
        hits = {kind: _count(labels, tags) for kind, tags in ENV_LABELS.items()}
        hits = {k: v for k, v in hits.items() if v}
        if hits:
            detail = ", ".join(f"{v} {k}" for k, v in sorted(hits.items(), key=lambda kv: -kv[1]))
            out.append(Finding("env.certified", "yes",
                               f"Open Food Facts lists {n} products from the brand {brand}; contributors tagged "
                               f"{sum(hits.values())} label entries with a recognized certification ({detail}).",
                               url, "Open Food Facts certification labels", "reference", note))
    if "rel.halal_certified" in want:
        c = _count(labels, HALAL_LABELS)
        if c:
            out.append(Finding("rel.halal_certified", "yes",
                               f"Open Food Facts lists {n} products from the brand {brand}; contributors tagged {c} of them halal.",
                               url, "Open Food Facts halal labels", "reference", note))
    if "rel.kosher_certified" in want:
        c = _count(labels, KOSHER_LABELS)
        if c:
            out.append(Finding("rel.kosher_certified", "yes",
                               f"Open Food Facts lists {n} products from the brand {brand}; contributors tagged {c} of them kosher.",
                               url, "Open Food Facts kosher labels", "reference", note))
    if "an.vegan_options" in want:
        c = _count(labels, VEGAN_LABELS)
        if c:
            out.append(Finding("an.vegan_options", "yes",
                               f"Open Food Facts lists {n} products from the brand {brand}; contributors tagged {c} of them vegan.",
                               url, "Open Food Facts vegan labels", "reference", note))
    return out, []


def energy_star(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    """ENERGY STAR certified-model index: models certified under this brand (and, for products, this model name)."""
    if "env.certified" not in active or subject.kind not in ("company", "product"):
        return [], []
    name = subject.name.strip()
    if len(name) < 2:
        return [], []
    escaped = name.lower().replace("'", "''")
    where = f"lower(brand_name) like '%{escaped}%'"
    if subject.kind == "product":
        where += (f" OR lower(model_name) like '%{escaped}%'"
                  f" OR lower(model_number) like '%{escaped}%'")
    try:
        rows = http.get_json(ES_DATASET, {
            "$where": where,
            "$select": "brand_name,model_name,model_number,product_category",
            "$limit": ES_WHERE_LIMIT}, timeout=40)
    except (httpx.HTTPError, ValueError):
        return [], []
    if not isinstance(rows, list):
        return [], []
    if subject.kind == "product":
        mine = [r for r in rows if _brand_match(
            " ".join(str(r.get(k) or "") for k in ("brand_name", "model_name", "model_number")), name)]
    else:
        mine = [r for r in rows if _brand_match(str(r.get("brand_name") or ""), name)]
    if not mine:
        return [], []
    cats = sorted({str(r.get("product_category") or "").strip() for r in mine if r.get("product_category")})
    brand_names = sorted({str(r.get("brand_name") or "").strip() for r in mine if r.get("brand_name")})
    detail = f" in {', '.join(cats[:4])}" if cats else ""
    return [Finding("env.certified", "yes",
                    f"ENERGY STAR's certified-model index lists {len(mine)} certified model"
                    f"{'s' if len(mine) != 1 else ''}{detail} under the brand name "
                    f"{', '.join(brand_names[:2]) or name}.",
                    "https://www.energystar.gov/productfinder/", "ENERGY STAR certified models", "registry",
                    "From the ENERGY STAR certified-model dataset (US EPA/DOE). Only product categories that ENERGY STAR "
                    "certifies are covered, so absence is not evidence of missing certification.")], []
