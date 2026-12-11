"""subject -> evidence -> neutral facts -> scored against the profile -> report."""
from __future__ import annotations

import json
from dataclasses import asdict

from . import catalog
from .analyze import add_findings, analyze_category
from .config import load_config, load_profile
from .llm import LLM, LLMError, make_llm, make_verify_llm
from .verify import Verifier
from .models import CategoryReport, Concern, FactResult, Report, Subject
from .profile import care, stance
from .scoring import STATUS_WEIGHT, build_report
from .sources.gather import Gatherer
from .sources import registries
from .sources import http

SUMMARY_SYSTEM = (
    "You write short, neutral summaries for a values-checking tool. Use ONLY the findings provided. Never add facts. "
    "Never moralize or state your own opinion; describe how the findings line up with the user's stated priorities. "
    "Only call something a deal-breaker if it appears in the 'Deal-breakers hit' line; otherwise describe it as a conflict or a match. "
    "Do not state capabilities or facts that are not in the findings. Say plainly when evidence is thin or disputed. 4-6 sentences, plain text."
)


def _summary(llm: LLM, rep: Report, profile: dict) -> str:
    lines = []
    for c in rep.categories:
        for k in c.concerns:
            if k.outcome in ("hit", "ok", "partial", "disputed"):
                lines.append(f"- [{c.name}] {k.question} -> {k.answer} ({k.status}) => {k.outcome}")
    if not lines:
        return "Not enough sourced evidence was found to say how this lines up with your priorities."
    user = (f"Subject: {rep.subject.name} ({rep.subject.kind})\nOverall fit: {rep.overall}/100 - {rep.verdict}\n"
            f"Deal-breakers hit: {'; '.join(d.question for d in rep.deal_breakers) or 'none'}\n"
            f"User instructions: {profile.get('instructions') or '(none)'}\nFindings:\n" + "\n".join(lines[:40]))
    try:
        return llm.complete_text(SUMMARY_SYSTEM, user, 500).strip()
    except Exception:
        return ""


def _custom(rep: Report, results: dict[str, FactResult], profile: dict) -> None:
    qs = profile.get("custom_questions", [])
    if not qs:
        return
    cat = CategoryReport("custom", "Your own questions", 5, None, 0.0)
    earned = poss = 0.0
    for i, q in enumerate(qs):
        r = results.get(f"custom.{i}") or FactResult(f"custom.{i}", q["q"])
        cat.facts.append(r)
        st = int(q.get("stance", -1))
        db = bool(q.get("deal_breaker"))
        w = 3.0 if db else 1.0
        wt = STATUS_WEIGHT.get(r.status, 0.0)
        ans = r.answer if wt > 0 else "unknown"
        if r.status == "disputed":
            out = "disputed"
        elif ans == "unknown":
            out = "unknown"
        else:
            good = (ans == "yes" and st > 0) or (ans == "no" and st < 0)
            out = "partial" if ans == "partial" else "ok" if good else "hit"
            earned += w * wt * (0.5 if out == "partial" else 1.0 if out == "ok" else 0.0)
            poss += w * wt
        c = Concern(r.fact_id, q["q"], st, db, out, r.status, r.answer)
        cat.concerns.append(c)
        if db and out == "hit":
            rep.deal_breakers.append(c)
    cat.coverage = sum(1 for c in cat.concerns if c.outcome in ("ok", "hit", "partial")) / len(qs)
    cat.score = round(100 * earned / poss) if poss else None
    rep.categories.append(cat)
    if rep.deal_breakers:
        rep.verdict = "Deal-breaker"


def relevant_facts(cat_id: str, subject: Subject, profile: dict) -> list:
    return [f for f in catalog.effective_categories(profile)[cat_id].facts
            if subject.kind in f.applies and stance(profile, f.id) != 0]


def check(subject: Subject, cfg: dict | None = None, profile: dict | None = None, llm: LLM | None = None,
          log=print, progress=None) -> Report:
    cfg = cfg or load_config()
    profile = profile or load_profile()
    llm = llm or make_llm(cfg)
    verifier = None
    vnote = ""
    if cfg.get("verify", {}).get("enabled", True):
        try:
            vllm = make_verify_llm(cfg)
            verifier = Verifier(vllm, (int(cfg["verify"].get("concurrency") or 0) or None))
        except LLMError as e:
            vnote = f"Quote double-checking was skipped: {e}"
    g = Gatherer(subject, cfg, log, profile)
    log(f"Identifying {subject.name}...")
    g.prepare()
    cats_all = catalog.effective_categories(profile)
    cats = [cid for cid in cats_all if care(profile, cid) > 0 and relevant_facts(cid, subject, profile)]
    if not cats and not profile.get("custom_questions"):
        raise RuntimeError(f"Your profile has nothing to check for a {subject.kind}: every question that applies to "
                           f"a {subject.kind} is set to 'ignore', or its category is set to 0. Adjust the Profile tab.")
    findings: list = []
    if g.curated_on():
        active = {f.id for cid in cats for f in relevant_facts(cid, subject, profile)}
        log("Checking registry data")
        findings, reg_notes = registries.run_all(subject, cfg, active, enabled=g.on, log=log)
        warnings_pre = reg_notes
    else:
        warnings_pre = []
    per_cat: dict[str, dict[str, FactResult]] = {}
    pooled = []
    warnings: list[str] = list(warnings_pre)
    for i, cid in enumerate(cats):
        if progress:
            progress(i, len(cats) + 2, cats_all[cid].name)
        log(f"[{i + 1}/{len(cats)}] {cats_all[cid].name}: gathering sources")
        docs = g.docs_for(cid)
        pooled.extend(docs)
        if not docs and not any(f.fact_id in {x.id for x in cats_all[cid].facts} for f in findings):
            warnings.append(f"No sources found for {cats_all[cid].name}.")
        log(f"    {len(docs)} sources; reading")
        per_cat[cid] = analyze_category(llm, subject, cid, docs, profile, log=log, verifier=verifier)
        mine = [f for f in findings if f.fact_id in per_cat[cid]]
        if mine:
            add_findings(per_cat[cid], mine)
    rep = build_report(subject, per_cat, profile, cfg["sources"]["mode"], f"{llm.name}:{llm.model}", warnings)
    qs = profile.get("custom_questions", [])
    if qs:
        log("Checking your custom questions")
        extra = [{"id": f"custom.{i}", "q": q["q"]} for i, q in enumerate(qs)]
        uniq = {d.url: d for d in pooled}
        res = analyze_category(llm, subject, "privacy", list(uniq.values())[:10], {"stances": {}, **profile}, extra=extra, log=log, verifier=verifier)
        _custom(rep, {k: v for k, v in res.items() if k.startswith("custom.")}, profile)
    if verifier:
        rep.verification = verifier.summary()
        if verifier.dead:
            rep.warnings.append("The AI that double-checks quotes stopped responding partway through, so some answers were not checked.")
        elif rep.verification.get("unchecked"):
            rep.warnings.append(f"{rep.verification['unchecked']} quotes could not be double-checked.")
    elif vnote:
        rep.warnings.append(vnote)
    else:
        rep.warnings.append("Quote double-checking is switched off, so loosely related quotes may be counted.")
    if rep.subject.parent and rep.subject.parent.lower() != rep.subject.name.lower():
        rep.warnings.append(f"Owned by {rep.subject.parent}; parent-company practices are not scored unless found in sources.")
    if cfg.get("alternatives", {}).get("enabled"):
        if progress:
            progress(len(cats), len(cats) + 2, "Looking for alternatives")
        from . import alternatives
        try:
            rep.alternatives, rep.alt_note = alternatives.find(subject, cfg, profile, llm, log)
        except Exception as e:                        # alternatives are a bonus; never lose the main result
            rep.alt_note = f"Couldn't look for alternatives: {e}"
    if progress:
        progress(len(cats) + 1, len(cats) + 2, "Writing summary")
    rep.summary = _summary(llm, rep, profile)
    if progress:
        progress(len(cats) + 2, len(cats) + 2, "Done")
    return rep


def to_dict(rep: Report) -> dict:
    return asdict(rep)
