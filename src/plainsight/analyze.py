"""Ask the model neutral fact questions about gathered documents; keep only verbatim-quoted answers."""
from __future__ import annotations

import re

from . import catalog
from .llm import LLM, LLMError
from .models import CONFIRMING, SELF_REPORT, Doc, Evidence, Finding, FactResult, Subject
from .analyze_rules import NEG
from .verify import Verifier
from .profile import stance

CHUNK = 9000

SYSTEM = (
    "You are a careful fact extractor. You read a document excerpt about a subject and answer yes/no questions about what "
    "the TEXT SAYS regarding that exact subject.\n"
    "- Use only the excerpt. Never use outside knowledge.\n"
    "- 'yes' = the excerpt clearly states it about THIS subject. 'no' = the excerpt explicitly states the opposite. "
    "'partial' = true only for some products, regions or conditions. 'not_mentioned' = not addressed (prefer this over guessing).\n"
    "- Do not answer from statements about OTHER companies, or about unrelated people's opinions.\n"
    "- 'quote' MUST be a verbatim snippet (max 40 words) copied exactly from the excerpt. Empty if not_mentioned."
)
ANSWERS = ["yes", "no", "partial", "not_mentioned"]


def _schema(facts) -> dict:
    item = {"type": "object", "properties": {"quote": {"type": "string"}, "answer": {"type": "string", "enum": ANSWERS}},
            "required": ["quote", "answer"]}
    return {"type": "object", "properties": {f["id"]: item for f in facts}, "required": [f["id"] for f in facts]}


def chunk_text(text: str, size: int = CHUNK) -> list[str]:
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        while len(p) > size:
            cut = p.rfind(". ", 0, size) + 1 or size
            if cur:
                out.append(cur); cur = ""
            out.append(p[:cut]); p = p[cut:].lstrip()
        if len(cur) + len(p) + 2 > size and cur:
            out.append(cur); cur = ""
        cur += ("\n\n" if cur else "") + p
    if cur.strip():
        out.append(cur)
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def quote_in_text(quote: str, text: str) -> bool:
    q, t = _norm(quote), _norm(text)
    if len(q) < 8:
        return False
    if q in t:
        return True
    w = q.split()
    if len(w) < 6:
        return False
    wins = [" ".join(w[i:i + 6]) for i in range(len(w) - 5)]
    return sum(1 for x in wins if x in t) / len(wins) >= 0.6


def _ask(llm: LLM, subject: Subject, doc: Doc, chunk: str, facts: list[dict]) -> dict:
    who = subject.name + (f" (a {subject.kind}" + (f" near {subject.near}" if subject.near else "") + ")")
    qs = "\n".join(f'- "{f["id"]}": {f["q"]}' + (f'  (Note: {f["hint"]})' if f.get("hint") else "") for f in facts)
    user = (f"Subject: {who}\nDocument: {doc.title} <{doc.url}>\n\n--- EXCERPT START ---\n{chunk}\n--- EXCERPT END ---\n\n"
            f"Answer each question about {subject.name} only. Return JSON keyed by id; give the quote first, then the answer.\n\n{qs}")
    return llm.complete_json(SYSTEM, user, _schema(facts))


def context_around(quote: str, text: str, width: int = 700) -> str:
    """The passage surrounding a quote (about `width` chars each side), so the checker sees what the quote is part of."""
    low, q = text.lower(), quote.lower().strip()
    i = low.find(q[:80]) if q else -1
    if i < 0:                                    # quote matched loosely: locate by its first few words
        words = q.split()
        i = low.find(" ".join(words[:4])) if len(words) >= 4 else -1
    if i < 0:
        return quote
    a, b = max(0, i - width), min(len(text), i + len(quote) + width)
    return ("..." if a else "") + text[a:b].strip() + ("..." if b < len(text) else "")


def add_findings(results: dict[str, FactResult], findings: list[Finding]) -> None:
    """Attach registry-computed answers to a category's results and recompute each affected fact's status."""
    for f in findings:
        r = results.get(f.fact_id)
        if r is None:
            continue
        r.evidence.append(Evidence(f.answer, f.quote, f.url, f.title, f.tier, "", checked=True, note=f.note, structured=True))
        r.status, r.answer = _status(r.evidence)


def _status(evs: list[Evidence]) -> tuple[str, str]:
    """Combine evidence -> (status, answer). Only vetted sources can confirm; community can only 'report'."""
    if not evs:
        return "unknown", "unknown"
    rank = {"yes": 2, "partial": 1, "no": 0}
    conf = [e for e in evs if e.tier in CONFIRMING]
    selfr = [e for e in evs if e.tier in SELF_REPORT]
    rest = [e for e in evs if e.tier not in CONFIRMING and e.tier not in SELF_REPORT]
    for group, status in ((conf, "confirmed"), (selfr, "self_reported")):
        if not group:
            continue
        answers = {e.answer for e in group}
        if "yes" in answers and "no" in answers:
            # a company's own legal doc outranks nothing here: genuine conflict -> disputed, shown to the user
            return "disputed", "unknown"
        if status == "self_reported" and conf == []:
            ans = "yes" if "yes" in answers else "partial" if "partial" in answers else "no"
            # self-reported denials ("we don't test on animals") count, but weighed lower by scoring
            if rest and {e.answer for e in rest} - {ans}:
                return "disputed", "unknown"
            return status, ans
        if status == "confirmed":
            ans = max(answers, key=lambda a: rank[a])
            if selfr and {e.answer for e in selfr} - {ans}:
                return "disputed", "unknown"      # independent source contradicts the company's claim
            return status, ans
    if rest:
        ans = max({e.answer for e in rest}, key=lambda a: rank[a])
        return "reported", ans                     # shown to the user, never scored
    return "unknown", "unknown"


def analyze_category(llm: LLM, subject: Subject, cat_id: str, docs: list[Doc], profile: dict,
                     extra: list[dict] | None = None, log=print, verifier: Verifier | None = None) -> dict[str, FactResult]:
    cat = catalog.effective_categories(profile)[cat_id]
    facts = [{"id": f.id, "q": f.q, "hint": f.hint} for f in cat.facts if subject.kind in f.applies and stance(profile, f.id) != 0]
    facts += extra or []
    results = {f["id"]: FactResult(f["id"], f["q"]) for f in facts}
    if not facts:
        return results
    fmap = {f["id"]: f for f in facts}
    cands: list[tuple[str, Evidence]] = []
    for d in docs:
        for ch in chunk_text(d.text):
            try:
                raw = _ask(llm, subject, d, ch, facts)
            except LLMError as e:
                log(f"  model error on {d.url}: {e}")
                continue
            for f in facts:
                item = raw.get(f["id"]) or {}
                ans, quote = item.get("answer", "not_mentioned"), (item.get("quote") or "").strip()
                if ans not in ("yes", "no", "partial") or not quote_in_text(quote, ch):
                    continue
                if ans == "no" and not NEG.search(quote):
                    continue
                r = results[f["id"]]
                if not any(e.url == d.url and e.answer == ans for e in r.evidence):
                    ev = Evidence(ans, quote, d.url, d.title, d.tier, context_around(quote, ch))
                    r.evidence.append(ev)
                    cands.append((f["id"], ev))
    if verifier and cands:
        _kept, rejected = verifier.run(subject, fmap, cands, log)
        for fid, ev in rejected:
            results[fid].evidence.remove(ev)
            results[fid].rejected.append(ev)
    for r in results.values():
        r.status, r.answer = _status(r.evidence)
    return results
