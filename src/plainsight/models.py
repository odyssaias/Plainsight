"""Core data types. Facts are neutral; values live in the profile."""
from __future__ import annotations

from dataclasses import dataclass, field

# How much we trust where a piece of evidence came from.
TIERS = ("primary", "official", "registry", "reference", "user", "news", "community", "unvetted")
# Tiers that can establish a fact on their own ("primary" = the company's own legal documents, which bind it).
CONFIRMING = {"primary", "registry", "reference", "user", "news"}
SELF_REPORT = {"official"}          # company marketing/sustainability pages: a claim, not proof
# everything else (community, unvetted) can only ever be "reported"

KINDS = ("company", "product", "service", "place", "person")


@dataclass
class Subject:
    name: str
    kind: str = "company"            # company | product | service | place | person
    site: str = ""                   # official domain, e.g. example.com
    near: str = ""                   # for places: "Salt Lake City, UT"
    parent: str = ""                 # parent company if known
    wikidata_id: str = ""
    cik: str = ""                   # SEC Central Index Key, from Wikidata (public companies only)
    parent_cik: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class Finding:
    """An answer a connector computed itself from structured registry data (no AI reading involved)."""
    fact_id: str
    answer: str                      # yes | no | partial
    quote: str                       # plain-language statement of exactly what the data shows
    url: str
    title: str
    tier: str = "registry"
    note: str = ""                   # method + caveats, shown to the user


@dataclass
class Doc:
    url: str
    title: str
    text: str
    tier: str = "unvetted"
    origin: str = ""                 # connector or "search" / "site"


@dataclass
class Evidence:
    answer: str                      # yes | no | partial
    quote: str
    url: str
    title: str
    tier: str
    context: str = ""                # the text around the quote, as the checker saw it
    checked: bool = False            # re-read in context by the verification pass and confirmed
    note: str = ""                   # what the checker said / changed
    structured: bool = False         # computed directly from registry data in code, not read out of text by an AI


@dataclass
class FactResult:
    fact_id: str
    question: str
    status: str = "unknown"          # confirmed | self_reported | reported | disputed | unknown
    answer: str = "unknown"          # yes | no | partial | unknown
    evidence: list[Evidence] = field(default_factory=list)
    rejected: list[Evidence] = field(default_factory=list)   # quotes the verification pass threw out (kept for transparency)


@dataclass
class Concern:
    fact_id: str
    question: str
    stance: int                      # -1 avoid, +1 prefer
    deal_breaker: bool
    outcome: str                     # hit | ok | unknown | disputed
    status: str
    answer: str


@dataclass
class CategoryReport:
    id: str
    name: str
    care: int
    score: int | None                # 0-100 fit, None if nothing scoreable
    coverage: float                  # share of relevant facts we could answer
    facts: list[FactResult] = field(default_factory=list)
    concerns: list[Concern] = field(default_factory=list)


@dataclass
class Alternative:
    name: str
    why: str                         # what the sources say about it (from the quote, not invented)
    sources: list[Evidence] = field(default_factory=list)   # where it was suggested (answer field unused)


@dataclass
class Report:
    subject: Subject
    overall: int | None
    verdict: str
    deal_breakers: list[Concern]
    categories: list[CategoryReport]
    summary: str = ""
    warnings: list[str] = field(default_factory=list)
    source_mode: str = "curated"
    model: str = ""
    alternatives: list[Alternative] = field(default_factory=list)
    alt_note: str = ""
    verification: dict = field(default_factory=dict)
