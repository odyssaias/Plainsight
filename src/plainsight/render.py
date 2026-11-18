from __future__ import annotations

from .models import Report

MARK = {"ok": "+", "hit": "-", "partial": "~", "unknown": "?", "disputed": "!"}
STAT = {"confirmed": "confirmed", "self_reported": "company says", "reported": "UNVERIFIED report",
        "disputed": "sources disagree", "unknown": "no evidence"}


def text(rep: Report, evidence: dict | None = None, verbose: bool = False) -> str:
    s = rep.subject
    head = f"{s.name}" + (f" ({s.kind})" if s.kind else "") + (f" - owned by {s.parent}" if s.parent else "")
    out = [head, "=" * 70,
           f"Fit with your values: {rep.overall if rep.overall is not None else 'n/a'}/100   {rep.verdict}",
           f"Sources: {rep.source_mode} mode | model: {rep.model}"]
    if rep.deal_breakers:
        out.append("\nDEAL-BREAKERS HIT:")
        out += [f"  ! {d.question}" for d in rep.deal_breakers]
    if rep.summary:
        out += ["", rep.summary]
    for c in rep.categories:
        sc = f"{c.score}/100" if c.score is not None else "n/a"
        out.append(f"\n{c.name:<32} fit {sc:<8} care {c.care}/5   evidence coverage {round(c.coverage * 100)}%")
        for k in c.concerns:
            if k.outcome == "unknown" and not verbose:
                continue
            out.append(f"  [{MARK[k.outcome]}] {k.question}  ->  {k.answer} ({STAT.get(k.status, k.status)})")
            for f in c.facts:
                if f.fact_id == k.fact_id:
                    for e in f.evidence[:2]:
                        out.append(f'        "{e.quote[:150]}"' + ("  [computed from registry data]" if e.structured else ""))
                        out.append(f"        - {e.title[:60]} [{e.tier}] {e.url}")
    if rep.alternatives or rep.alt_note:
        out.append("\nALTERNATIVES (suggestions named in sources; not scored)")
        for a in rep.alternatives:
            out.append(f"  * {a.name}: {a.why}")
            for e in a.sources[:2]:
                out.append(f"      [{e.tier}] {e.title[:50]} {e.url}")
        if rep.alt_note:
            out.append(f"  note: {rep.alt_note}")
    v = rep.verification
    if v:
        out.append(f"\nDouble-check ({v.get('model')}): {v.get('checked', 0)} quotes checked, {v.get('rejected', 0)} removed as not answering the question, "
                   f"{v.get('flipped', 0)} reversed, {v.get('adjusted', 0)} downgraded to partial.")
    out.append("\n[+] fits you  [-] conflicts  [~] partly  [!] sources disagree  [?] no evidence found (hidden unless --verbose)")
    for w in rep.warnings:
        out.append(f"note: {w}")
    out.append("\nUNVERIFIED reports come from forums/social media: shown for context, never counted in the score.")
    return "\n".join(out)
