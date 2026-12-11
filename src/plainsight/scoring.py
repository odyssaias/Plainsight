"""Deterministic scoring: facts + profile -> fit score. No model involved."""
from __future__ import annotations

from . import catalog
from .models import CategoryReport, Concern, FactResult, Report, Subject
from .profile import care, stance

# How much each kind of evidence is trusted when it settles a fact.
STATUS_WEIGHT = {"confirmed": 1.0, "self_reported": 0.6, "disputed": 0.0, "reported": 0.0, "unknown": 0.0}
DEAL_BREAKER_WEIGHT = 3.0


def _outcome(st: int, answer: str) -> tuple[str, float]:
    """-> (outcome, fraction 0..1 of the fact's points earned)."""
    if answer in ("unknown", ""):
        return "unknown", 0.0
    if answer == "partial":
        return "partial", 0.5
    yes = answer == "yes"
    good = (yes and st > 0) or (not yes and st < 0)
    return ("ok", 1.0) if good else ("hit", 0.0)


def score_category(cat_id: str, results: dict[str, FactResult], profile: dict, subject: Subject,
                   custom: list[dict] | None = None) -> CategoryReport:
    cat = catalog.effective_categories(profile)[cat_id]
    relevant = [f for f in cat.facts if subject.kind in f.applies and stance(profile, f.id) != 0]
    rep = CategoryReport(cat.id, cat.name, care(profile, cat.id), None, 0.0)
    earned = possible = 0.0
    answered = 0
    for f in relevant:
        r = results.get(f.id) or FactResult(f.id, f.q)
        rep.facts.append(r)
        st = stance(profile, f.id)
        w = DEAL_BREAKER_WEIGHT if f.id in profile.get("deal_breakers", []) else 1.0
        score_status = r.status if r.status in STATUS_WEIGHT else "unknown"
        answer = r.answer if STATUS_WEIGHT[score_status] > 0 else "unknown"
        outcome, frac = _outcome(st, answer)
        if r.status == "disputed":
            outcome = "disputed"
        rep.concerns.append(Concern(f.id, f.q, st, f.id in profile.get("deal_breakers", []), outcome, r.status, r.answer))
        if outcome in ("ok", "hit", "partial"):
            tw = w * STATUS_WEIGHT[score_status]
            earned += tw * frac
            possible += tw
            answered += 1
    rep.coverage = answered / len(relevant) if relevant else 0.0
    rep.score = round(100 * earned / possible) if possible else None
    return rep


def verdict_for(score: int | None, coverage: float, breakers: list[Concern]) -> str:
    if breakers:
        return "Deal-breaker"
    if score is None:
        return "Not enough evidence"
    label = ("Strong fit" if score >= 80 else "Good fit" if score >= 65 else "Mixed" if score >= 45
             else "Poor fit" if score >= 25 else "Conflicts with your values")
    return label + (" (thin evidence)" if coverage < 0.4 else "")


def build_report(subject: Subject, per_cat: dict[str, dict[str, FactResult]], profile: dict,
                 source_mode: str, model: str, warnings: list[str] | None = None) -> Report:
    cats = []
    for cid in catalog.effective_categories(profile):
        if care(profile, cid) <= 0 or cid not in per_cat:
            continue
        cats.append(score_category(cid, per_cat[cid], profile, subject))
    num = sum(c.care * c.score for c in cats if c.score is not None)
    den = sum(c.care for c in cats if c.score is not None)
    overall = round(num / den) if den else None
    breakers = [k for c in cats for k in c.concerns if k.deal_breaker and k.outcome == "hit"]
    facts_total = sum(len(c.concerns) for c in cats)
    answered = sum(1 for c in cats for k in c.concerns if k.outcome in ("ok", "hit", "partial"))
    cov = answered / facts_total if facts_total else 0.0
    return Report(subject, overall, verdict_for(overall, cov, breakers), breakers, cats,
                  warnings=warnings or [], source_mode=source_mode, model=model)
