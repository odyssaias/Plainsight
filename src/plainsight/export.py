"""Export a saved report to Markdown, plain text or PDF.

All three read the same block list, so the formats cannot drift apart: `blocks()` is the
single description of a report's content, and each writer only decides how to lay it out.
The PDF writer is plain Helvetica with no third-party dependency (`_pdf.py`).

Nothing leaves the machine: this is the report the user is already looking at.
"""
from __future__ import annotations

import re
import textwrap
import time

from . import __version__
from . import _pdf

FORMATS = ("md", "txt", "pdf")
MIME = {"md": "text/markdown; charset=utf-8", "txt": "text/plain; charset=utf-8", "pdf": "application/pdf"}

# outcome -> marker per surface. The PDF is cp1252-only, so it gets ASCII markers.
_MD_MARK = {"ok": "✓", "hit": "✗", "partial": "~", "disputed": "!", "unknown": "?", "plain": "·"}
_PDF_MARK = {"ok": "+", "hit": "-", "partial": "~", "disputed": "!", "unknown": "?", "plain": "·"}
_LABEL = {"ok": "fits you", "hit": "conflicts", "partial": "partly", "disputed": "sources disagree",
          "unknown": "no evidence", "plain": ""}
STATUS = {"confirmed": "confirmed", "self_reported": "company says", "reported": "unverified report",
          "disputed": "sources disagree", "unknown": "no evidence"}
TIER = {"primary": "official legal doc", "official": "company site", "registry": "regulator / certifier",
        "reference": "reference", "news": "news", "user": "your source", "community": "forum / social",
        "unvetted": "unvetted"}
EXPLAIN = ("\"Fit\" is how well the sourced facts line up with the settings of the person who ran this "
           "check. It is not a judgement of the subject. Unknown questions lower coverage, never the score.")


def _when(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else time.strftime("%Y-%m-%d %H:%M")


def blocks(rep: dict, saved_at: float | None = None) -> list[tuple]:
    """The report, format-independent."""
    s = rep.get("subject") or {}
    b: list[tuple] = [("title", s.get("name") or "Report")]
    ident = [str(s.get("kind") or "")]
    if s.get("parent"):
        ident.append(f"owned by {s['parent']}")
    if s.get("near"):
        ident.append(s["near"])
    if s.get("site"):
        ident.append(s["site"])
    b.append(("sub", " · ".join(x for x in ident if x)))
    overall = rep.get("overall")
    b.append(("score", f"{overall}/100" if overall is not None else "n/a", rep.get("verdict") or ""))
    b.append(("meta", f"{_when(saved_at)} · {rep.get('source_mode') or '?'} sources · "
                      f"{rep.get('model') or 'unknown model'} · plainsight {__version__}"))
    breakers = rep.get("deal_breakers") or []
    if breakers:
        b.append(("h2", "Deal-breakers hit"))
        b += [("fact", "hit", d.get("question", ""), "") for d in breakers]
    if rep.get("summary"):
        b += [("h2", "Summary"), ("para", rep["summary"])]
    for c in rep.get("categories") or []:
        score = c.get("score")
        b.append(("rule",))
        b.append(("h2", f"{c.get('name')} — fit {score}/100" if score is not None
                  else f"{c.get('name')} — no scoreable answers"))
        b.append(("meta", f"care {c.get('care', 0)}/5 · evidence found for "
                          f"{round(100 * (c.get('coverage') or 0))}% of questions"))
        facts = {f.get("fact_id"): f for f in c.get("facts") or []}
        known, unknown = [], []
        for k in c.get("concerns") or []:
            (unknown if k.get("outcome") == "unknown" else known).append(k)
        for k in known:
            f = facts.get(k.get("fact_id")) or {}
            answer = k.get("answer") or ""
            detail = " · ".join(x for x in (answer if answer != "unknown" else "",
                                            STATUS.get(k.get("status"), k.get("status") or "")) if x)
            b.append(("fact", k.get("outcome") or "plain", k.get("question", ""), detail,
                      bool(k.get("deal_breaker"))))
            for e in (f.get("evidence") or [])[:3]:
                b.append(("quote", e.get("quote") or ""))
                b.append(("source", e.get("tier") or "", e.get("title") or "", e.get("url") or "",
                          bool(e.get("checked")), bool(e.get("structured"))))
                if e.get("note"):
                    b.append(("evnote", e["note"]))
            rejected = f.get("rejected") or []
            if rejected:
                b.append(("h3", f"{len(rejected)} quote(s) removed by the double-check"))
                for e in rejected:
                    b.append(("quote", e.get("quote") or ""))
                    b.append(("source", e.get("tier") or "", e.get("title") or "", e.get("url") or "", False, False))
                    b.append(("evnote", e.get("note") or "Does not answer this question."))
        if not known:
            b.append(("note", "No sourced answers for this category's questions."))
        if unknown:
            b.append(("meta", f"{len(unknown)} question(s) with no evidence found:"))
            b += [("fact", "unknown", k.get("question", ""), "") for k in unknown]
    alts = rep.get("alternatives") or []
    if alts or rep.get("alt_note"):
        b.append(("rule",))
        b.append(("h2", "Alternatives"))
        b.append(("meta", "Named in the sources above. Suggestions only: not scored or vetted."))
        for a in alts:
            b.append(("fact", "plain", a.get("name", ""), a.get("why") or ""))
            for e in (a.get("sources") or [])[:3]:
                b.append(("source", e.get("tier") or "", e.get("title") or "", e.get("url") or "", False, False))
        if rep.get("alt_note"):
            b.append(("note", rep["alt_note"]))
    v = rep.get("verification") or {}
    if v.get("model"):
        extra = f" ({v['cached']} reused from earlier checks)" if v.get("cached") else ""
        b.append(("note", f"Double-checked with {v['model']}: {v.get('checked', 0)} quotes checked, "
                          f"{v.get('rejected', 0)} removed, {v.get('flipped', 0)} reversed, "
                          f"{v.get('adjusted', 0)} downgraded to partial{extra}."))
    for w in rep.get("warnings") or []:
        b.append(("note", w))
    b.append(("rule",))
    b.append(("note", EXPLAIN))
    b.append(("note", "Unverified forum/social reports are shown for context and never counted in the score."))
    return b


# ---------------------------------------------------------------------------- markdown
def _md_quote(text: str) -> str:
    return "\n".join("> " + ln for ln in (text or "").strip().splitlines() or [""])


def markdown(rep: dict, saved_at: float | None = None) -> str:
    out: list[str] = []
    for blk in blocks(rep, saved_at):
        kind = blk[0]
        if kind == "title":
            out.append(f"# {blk[1]}")
        elif kind == "sub":
            out.append(f"*{blk[1]}*" if blk[1] else "")
        elif kind == "score":
            out.append(f"**{blk[1]} — {blk[2]}**" if blk[2] else f"**{blk[1]}**")
        elif kind == "meta":
            out.append(f"<sub>{blk[1]}</sub>")
        elif kind == "h2":
            out.append(f"\n## {blk[1]}")
        elif kind == "h3":
            out.append(f"\n### {blk[1]}")
        elif kind == "para":
            out.append(blk[1])
        elif kind == "rule":
            out.append("\n---")
        elif kind == "fact":
            mark = _MD_MARK.get(blk[1], "·")
            db = " ⚑" if len(blk) > 4 and blk[4] else ""
            detail = f" — {blk[3]}" if blk[3] else ""
            out.append(f"- **{mark}** {blk[2]}{db}{detail}")
        elif kind == "quote":
            out.append(_md_quote(blk[1]))
        elif kind == "source":
            tier, title, url, checked, structured = blk[1], blk[2], blk[3], blk[4], blk[5]
            bits = [f"[{TIER.get(tier, tier) or 'source'}]"]
            bits.append(f"[{title or url}]({url})" if url else (title or ""))
            if structured:
                bits.append("(computed from registry data)")
            elif checked:
                bits.append("(double-checked)")
            out.append("  " + " ".join(b for b in bits if b))
        elif kind in ("note", "evnote"):
            out.append(f"> *{blk[1]}*")
    out.append("\n<sub>Generated locally by plainsight — no data left this computer.</sub>")
    return "\n".join(out).replace("\n\n\n", "\n\n").strip() + "\n"


# --------------------------------------------------------------------------- plain text
def _wrap(prefix: str, text: str, width: int = 92, indent: str | None = None) -> list[str]:
    """Wrap to `width`; continuation lines hang under `indent` (default: the prefix itself)."""
    hang = prefix if indent is None else indent
    avail = max(24, width - len(prefix) - len(hang))
    lines = textwrap.wrap(str(text), width=avail, break_long_words=True, break_on_hyphens=False) or [""]
    return [prefix + lines[0]] + [hang + ln for ln in lines[1:]]


def text(rep: dict, saved_at: float | None = None) -> str:
    out: list[str] = []
    for blk in blocks(rep, saved_at):
        kind = blk[0]
        if kind == "title":
            out += [blk[1], "=" * min(78, max(20, len(blk[1])))]
        elif kind == "sub":
            out.append(blk[1])
        elif kind == "score":
            out.append(f"Fit with your values: {blk[1]}   {blk[2]}".rstrip())
        elif kind == "meta":
            out += _wrap("", blk[1])
        elif kind == "h2":
            out += ["", blk[1], "-" * min(78, max(10, len(blk[1])))]
        elif kind == "h3":
            out += ["", blk[1]]
        elif kind == "para":
            out += _wrap("    ", blk[1])
        elif kind == "rule":
            out.append("")
        elif kind == "fact":
            mark = _MD_MARK.get(blk[1], "·")
            db = " [deal-breaker]" if len(blk) > 4 and blk[4] else ""
            detail = f"  ->  {blk[3]}" if blk[3] else ""
            out += _wrap(f"  [{mark}] ", blk[2] + detail + db, indent="        ")
        elif kind == "quote":
            for ln in textwrap.wrap(" ".join((blk[1] or "").split()), width=86) or [""]:
                out.append(f'      "{ln}"')
        elif kind == "source":
            tier, title, url, checked, structured = blk[1], blk[2], blk[3], blk[4], blk[5]
            tag = f"[{TIER.get(tier, tier) or 'source'}]"
            flag = " [computed from registry data]" if structured else (" [double-checked]" if checked else "")
            out += _wrap("        - ", f"{tag} {(title or url)[:90]}{flag}")
            if url:
                out.append(f"          {url}")
        elif kind == "note":
            out += _wrap("  ", f"note: {blk[1]}")
        elif kind == "evnote":
            out += _wrap("      ", f"note: {blk[1]}")
    out += ["", "Generated locally by plainsight — no data left this computer."]
    return "\n".join(out).strip() + "\n"


# ---------------------------------------------------------------------------------- PDF
def pdf(rep: dict, saved_at: float | None = None) -> bytes:
    s = rep.get("subject") or {}
    name = s.get("name") or "Report"
    d = _pdf.Doc(footer=f"plainsight {__version__} · {name} · {_when(saved_at)}")
    rule_pending = False
    for blk in blocks(rep, saved_at):
        kind = blk[0]
        if kind == "rule":
            rule_pending = True
            continue
        if rule_pending and kind == "h2":
            d.need(90)
            d.rule()
            rule_pending = False
        elif rule_pending:
            d.rule()
            rule_pending = False
        if kind == "title":
            d.need(74)
            d.line(blk[1], _pdf.BOL, 19, 23, color=0)
        elif kind == "sub":
            d.line(blk[1], _pdf.REG, 10, 13.5, color=0.35)
        elif kind == "score":
            d.space(6)
            d.para([(blk[1], _pdf.BOL), ("\u00a0\u00a0\u00a0" + blk[2], _pdf.REG)] if blk[2]
                   else [(blk[1], _pdf.BOL)], 13.5, 17)
        elif kind == "meta":
            d.para([(blk[1], _pdf.REG)], 8.6, 11.4, color=0.42)
        elif kind == "h2":
            d.need(46)
            d.space(14)
            d.line(blk[1], _pdf.BOL, 12.5, 16, color=0.05)
            d.space(2)
        elif kind == "h3":
            d.need(34)
            d.space(8)
            d.line(blk[1], _pdf.BOL, 9.6, 12.6, color=0.25)
        elif kind == "para":
            d.space(3)
            d.para([(blk[1], _pdf.REG)], 10.2, 14.2)
        elif kind == "fact":
            mark = _PDF_MARK.get(blk[1], "·")
            db = "  [deal-breaker]" if len(blk) > 4 and blk[4] else ""
            d.need(26)
            runs = [(f"{mark}\u00a0\u00a0", _pdf.BOL), (blk[2], _pdf.REG)]
            if blk[3]:
                runs.append((f"\u00a0\u00a0—\u00a0{blk[3]}", _pdf.REG))
            if db:
                runs.append((db, _pdf.BOL))
            d.para(runs, 9.8, 13.4, indent=2, after=1.5, hang=12)
        elif kind == "quote":
            d.space(2)
            d.quote(" ".join((blk[1] or "").split()))
        elif kind == "source":
            tier, title, url, checked, structured = blk[1], blk[2], blk[3], blk[4], blk[5]
            flag = " · computed from registry data" if structured else (" · double-checked" if checked else "")
            d.para([(f"[{TIER.get(tier, tier) or 'source'}] {title or url}", _pdf.REG),
                    (flag, _pdf.ITA)], 8.2, 10.6, indent=15, color=0.35)
            if url and url != title:
                d.para([(url, _pdf.REG)], 8.0, 10.4, indent=15, color=0.45)
            d.space(2)
        elif kind == "note":
            d.para([(blk[1], _pdf.REG)], 8.4, 11.2, color=0.42, after=2)
        elif kind == "evnote":
            d.para([(blk[1], _pdf.ITA)], 8.2, 10.4, indent=15, color=0.45, after=2)
    created = time.strftime("%Y%m%d%H%M%S")
    return d.build(title=f"plainsight — {name}", subject=f"{name} ({s.get('kind', '')})", created=created)


def render(rep: dict, fmt: str, saved_at: float | None = None):
    if fmt == "md":
        return markdown(rep, saved_at).encode()
    if fmt == "txt":
        return text(rep, saved_at).encode()
    if fmt == "pdf":
        return pdf(rep, saved_at)
    raise ValueError(f"unknown format {fmt!r}")


def filename(rep: dict, fmt: str, ts: float | None = None) -> str:
    name = (rep.get("subject") or {}).get("name") or "report"
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "report"
    return f"plainsight-{slug}-{time.strftime('%Y%m%d-%H%M', time.localtime(ts))}.{fmt}"
