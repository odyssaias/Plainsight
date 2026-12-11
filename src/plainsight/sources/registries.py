"""Connectors that answer facts directly from structured registry data.

Rules every function here follows:
  * Return a Finding only when the data actually supports an answer. Absence of a record is never turned into a "no"
    (a name that isn't found proves nothing), except where the data itself shows the answer (e.g. the party split).
  * Put the method and its limits in `note`, and the exact numbers in `quote`, so the user sees what was computed.
  * Never raise: a failing source becomes a short note for the user, not a crashed check.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict

import httpx

from .. import __version__
from ..config import resolve_key
from ..models import Finding, Subject
from . import certifiers, connectors, http

# ------------------------------------------------------------------ shared helpers


def _tokens(name: str) -> list[str]:
    name = re.sub(r"\b(inc|incorporated|corp|corporation|co|company|llc|ltd|plc|limited|the)\b\.?", " ", name.lower())
    return [t for t in re.sub(r"[^a-z0-9 ]", " ", name).split() if t]


def _starts_with_name(candidate: str, name_tokens: list[str]) -> bool:
    c = _tokens(candidate)
    return bool(name_tokens) and c[: len(name_tokens)] == name_tokens


def _entities(subject: Subject) -> list[tuple[str, str]]:
    """Names to look up, the subject first, then its parent company. The label is added to anything reported from the parent."""
    out = [("", subject.name)]
    if subject.parent and _tokens(subject.parent) != _tokens(subject.name):
        out.append((f" (parent company {subject.parent})", subject.parent))
    return out


def _money(s) -> float:
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(s)) or 0)
    except ValueError:
        return 0.0


# ------------------------------------------------------------------ Wikidata: person facts

PERSON_FACTS = {"pf.public_office", "pf.party_affiliation", "pf.convicted"}


def wikidata_person(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    """Office, party and convictions from Wikidata claims (positive claims only)."""
    want = PERSON_FACTS & active
    if not want or subject.kind != "person":
        return [], []
    qid = subject.wikidata_id or connectors.wikidata_search(subject.name)
    if not qid:
        return [], []
    ent = connectors.wikidata_entities([qid]).get(qid) or {}
    positions = connectors.claim_ids(ent, "P39")
    parties = connectors.claim_ids(ent, "P102")
    convictions = connectors.claim_ids(ent, "P1399")
    url = f"https://www.wikidata.org/wiki/{qid}"
    note = ("From Wikidata, a volunteer-edited open database. Only positive claims are reported: a missing claim is "
            "not evidence that the answer is 'no'. Statements may be incomplete or outdated.")
    out: list[Finding] = []
    if "pf.public_office" in want and positions:
        labels = connectors.wikidata_labels(positions)
        detail = f", including {', '.join(labels[:3])}" if labels else ""
        out.append(Finding("pf.public_office", "yes",
                           f"Wikidata lists {len(positions)} public office{'s' if len(positions) != 1 else ''} "
                           f"for {subject.name}{detail}.", url, f"Wikidata: {subject.name}", "reference", note))
    if "pf.party_affiliation" in want and parties:
        labels = connectors.wikidata_labels(parties)
        out.append(Finding("pf.party_affiliation", "yes",
                           f"Wikidata lists {subject.name} as a member of {', '.join(labels) or 'a political party'}.",
                           url, f"Wikidata: {subject.name}", "reference", note))
    if "pf.convicted" in want and convictions:
        labels = connectors.wikidata_labels(convictions)
        what = f" ({', '.join(labels[:3])})" if labels else ""
        out.append(Finding("pf.convicted", "yes",
                           f"Wikidata lists a criminal conviction for {subject.name}{what}.",
                           url, f"Wikidata: {subject.name}", "reference", note))
    return out, []


# ------------------------------------------------------------------ FEC: corporate PAC giving by party

FEC = "https://api.open.fec.gov/v1"
FEC_FACTS = {"pol.donations_right", "pol.donations_left"}
PERSON_FEC_FACTS = {"pf.donations_right", "pf.donations_left"}
MAJOR = {"REP": "Republican", "DEM": "Democratic"}
THRESHOLD = 0.60            # "mostly" = at least 60% of party-identifiable dollars
MIN_ATTRIBUTED = 5000       # dollars; below this the picture is too thin to call
MIN_COVERAGE = 0.40         # share of recipient dollars whose party we could identify
TOP_RECIPIENTS = 150


class FECLimit(Exception):
    pass


def _fec_get(path: str, params: dict, key: str):
    p = {**params, "api_key": key}
    try:
        return http.get_json(f"{FEC}{path}", p)
    except httpx.HTTPStatusError as e:
        if e.response.status_code in (429, 403):
            raise FECLimit()
        raise


def _cycles() -> list[int]:
    y = time.gmtime().tm_year
    top = y if y % 2 == 0 else y + 1
    return [top, top - 2]


def fec_donations(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    if subject.kind == "person":
        return _fec_person_donations(subject, cfg, active)
    if not (active & FEC_FACTS) or subject.kind == "place":
        return [], []
    s = cfg["sources"]
    key = resolve_key(s, "fec_api_key") or "DEMO_KEY"
    demo = key == "DEMO_KEY"
    try:
        who, name_toks, pacs = None, [], []
        for label, nm in _entities(subject):
            toks = _tokens(nm)
            found = _fec_get("/names/committees/", {"q": nm}, key).get("results", [])
            ids = [r["id"] for r in found if _starts_with_name(r["name"], toks)][:6]
            if not ids:
                continue
            recs = _fec_get("/committees/", {"committee_id": ids, "per_page": 20}, key).get("results", [])
            pacs = [r for r in recs if r.get("organization_type") == "C" and r.get("committee_type") in ("N", "Q", "V", "W")
                    and _starts_with_name(r["name"], toks)][:3]
            if pacs:
                who = label
                break
        if not pacs:
            return [], []                                   # no corporate PAC under this name: nothing to say
        cycles = _cycles()
        total, by_party, unassigned = 0.0, defaultdict(float), 0.0
        recip_rows: dict[str, float] = defaultdict(float)
        for pac in pacs:
            for cyc in cycles:
                d = _fec_get("/schedules/schedule_b/by_recipient_id/",
                             {"committee_id": pac["committee_id"], "cycle": cyc, "per_page": 100, "sort": "-total"}, key)
                for r in d.get("results", []):
                    if r.get("recipient_id") and r.get("total", 0) > 0:
                        recip_rows[r["recipient_id"]] += r["total"]
        recips = sorted(recip_rows.items(), key=lambda kv: -kv[1])[:TOP_RECIPIENTS]
        party_of: dict[str, str | None] = {}
        for i in range(0, len(recips), 40):
            batch = [rid for rid, _ in recips[i:i + 40]]
            for c in _fec_get("/committees/", {"committee_id": batch, "per_page": 40}, key).get("results", []):
                party_of[c["committee_id"]] = c.get("party")
        for rid, amt in recips:
            total += amt
            p = party_of.get(rid)
            if p in MAJOR:
                by_party[p] += amt
            else:
                unassigned += amt
    except FECLimit:
        return [], ["Political donations were skipped: the FEC rate limit was reached. Add a free API key in Settings "
                    "(api.data.gov/signup) for reliable lookups."]
    except (httpx.HTTPError, KeyError, ValueError):
        return [], ["Political donations could not be looked up (the FEC service did not respond)."]
    attributed = sum(by_party.values())
    if total <= 0 or attributed < MIN_ATTRIBUTED or attributed / total < MIN_COVERAGE:
        return [], [f"Political donations: the FEC lists a corporate PAC for this name, but too little of its giving goes to "
                    f"recipients with an identifiable party to say anything fair (${attributed:,.0f} of ${total:,.0f})."]
    rep, dem = by_party["REP"], by_party["DEM"]
    r_share, d_share = rep / attributed, dem / attributed
    names = "; ".join(p["name"].title() for p in pacs)
    quote = (f"FEC filings for {names}{who} ({cycles[1]}-{cycles[0]} election cycles): of ${attributed:,.0f} given to committees with an "
             f"identifiable party, {r_share:.0%} went to Republican-affiliated and {d_share:.0%} to Democratic-affiliated committees.")
    note = (f"Computed from FEC data: federal PAC contributions only (not individual donations by executives or employees, "
            f"super PACs, or state-level giving). Party comes from the recipient committee's registration; "
            f"${total - attributed:,.0f} of ${total:,.0f} went to recipients with no major-party tag and is excluded. "
            f"'Mostly' means at least {THRESHOLD:.0%}.")
    if demo:
        note += " Used the shared demo key; add your own free key in Settings for reliability."
    url = f"https://www.fec.gov/data/committee/{pacs[0]['committee_id']}/"
    title = f"FEC: {pacs[0]['name'].title()}"
    out = []
    if "pol.donations_right" in active:
        out.append(Finding("pol.donations_right", "yes" if r_share >= THRESHOLD else "no", quote, url, title, "registry", note))
    if "pol.donations_left" in active:
        out.append(Finding("pol.donations_left", "yes" if d_share >= THRESHOLD else "no", quote, url, title, "registry", note))
    return out, []


# ------------------------------------------------------------------ FEC: individual giving by a person


def _same_person(candidate: str, name: str) -> bool:
    """Token-set match that tolerates 'MUSK, ELON' and middle initials, but not a different person."""
    a = [t for t in _tokens(candidate) if len(t) > 1]
    b = [t for t in _tokens(name) if len(t) > 1]
    return bool(a) and bool(b) and sorted(a) == sorted(b)


def _fec_person_donations(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    """Itemized individual federal contributions reported under this person's name, split by recipient party."""
    if not (active & PERSON_FEC_FACTS):
        return [], []
    s = cfg["sources"]
    key = resolve_key(s, "fec_api_key") or "DEMO_KEY"
    demo = key == "DEMO_KEY"
    cycles = _cycles()
    try:
        total, by_party, unassigned = 0.0, defaultdict(float), 0.0
        names: set[str] = set()
        top = None
        for cyc in cycles:
            d = _fec_get("/schedules/schedule_a/", {
                "contributor_name": subject.name, "cycle": cyc, "per_page": 100,
                "sort": "-contribution_receipt_amount", "is_individual": "true"}, key)
            for r in d.get("results", []):
                nm = str(r.get("contributor_name") or "")
                if not _same_person(nm, subject.name):
                    continue
                amt = float(r.get("contribution_receipt_amount") or 0)
                if amt <= 0:
                    continue
                names.add(nm)
                total += amt
                c = r.get("committee") or {}
                party = c.get("party")
                if party in MAJOR:
                    by_party[party] += amt
                else:
                    unassigned += amt
                if top is None or amt > top[0]:
                    top = (amt, str(r.get("committee_id") or ""), str(c.get("name") or ""))
    except FECLimit:
        return [], ["Political donations were skipped: the FEC rate limit was reached. Add a free API key in Settings "
                    "(api.data.gov/signup) for reliable lookups."]
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return [], ["Political donations could not be looked up (the FEC service did not respond)."]
    attributed = sum(by_party.values())
    if total <= 0:
        return [], []
    if attributed < MIN_ATTRIBUTED or attributed / total < MIN_COVERAGE:
        return [], [f"Political donations: the FEC lists itemized contributions under the name '{subject.name}', but too "
                    f"little of that money went to committees with an identifiable party to say anything fair "
                    f"(${attributed:,.0f} of ${total:,.0f})."]
    rep, dem = by_party["REP"], by_party["DEM"]
    r_share, d_share = rep / attributed, dem / attributed
    variant = f" (reported as {'; '.join(sorted(names))})" if names and subject.name.lower() not in {n.lower() for n in names} else ""
    quote = (f"FEC filings for {subject.name}{variant} ({cycles[1]}-{cycles[0]} election cycles): of ${attributed:,.0f} in "
             f"itemized individual contributions to committees with an identifiable party, {r_share:.0%} went to "
             f"Republican-affiliated and {d_share:.0%} to Democratic-affiliated committees.")
    note = ("Computed from FEC data: itemized individual federal contributions (generally $200+) reported under this exact "
            "name, not company or PAC money. If several people share the name, their giving is combined; party comes from "
            f"the recipient committee's registration; ${unassigned:,.0f} of ${total:,.0f} went to recipients without a major-party "
            f"tag and is excluded. 'Mostly' means at least {THRESHOLD:.0%}.")
    if demo:
        note += " Used the shared demo key; add your own free key in Settings for reliability."
    url = f"https://www.fec.gov/data/committee/{top[1]}/" if top and top[1] else "https://www.fec.gov/data/"
    title = f"FEC: itemized contributions reported under {subject.name}"
    out = []
    if "pf.donations_right" in active:
        out.append(Finding("pf.donations_right", "yes" if r_share >= THRESHOLD else "no", quote, url, title, "registry", note))
    if "pf.donations_left" in active:
        out.append(Finding("pf.donations_left", "yes" if d_share >= THRESHOLD else "no", quote, url, title, "registry", note))
    return out, []


# ------------------------------------------------------------------ EPA ECHO: enforcement records

ECHO = "https://echodata.epa.gov/echo"
ECHO_MAX_ROWS = 3000


def epa_enforcement(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    if "env.violations" not in active or subject.kind == "place":
        return [], []
    notes: list[str] = []
    for label, nm in _entities(subject):
        toks = _tokens(nm)
        if not toks:
            continue
        try:
            q = http.get_json(f"{ECHO}/echo_rest_services.get_facilities", {"output": "JSON", "p_fn": nm}, timeout=90)["Results"]
            if q.get("Error") or int(q.get("QueryRows") or 0) == 0:
                continue
            if int(q["QueryRows"]) > ECHO_MAX_ROWS:
                notes.append(f"EPA records for '{nm}' were skipped: the name matches too many facility records to attribute fairly.")
                continue
            rows = http.get_json(f"{ECHO}/echo_rest_services.get_qid",
                                 {"output": "JSON", "qid": q["QueryID"], "pageno": 1, "responseset": 5000,
                                  "qcolumns": "1,56,62,63,64"}, timeout=90)["Results"].get("Facilities", [])
        except httpx.TimeoutException:
            return [], ["EPA records were skipped: the EPA service is slow for this name and did not answer in time. Try again later."]
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            return [], ["EPA records could not be looked up (the EPA service returned an error)."]
        mine = [r for r in rows if _starts_with_name(r.get("FacName", ""), toks)]
        penalised = [r for r in mine if _money(r.get("FacTotalPenalties")) > 0]
        if penalised:
            return _epa_finding(nm, label, toks, mine, penalised), notes
    return [], notes


def _epa_finding(name: str, label: str, toks: list[str], mine: list[dict], penalised: list[dict]) -> list[Finding]:
    total = sum(_money(r["FacTotalPenalties"]) for r in penalised)
    formal = sum(int(_money(r.get("FacFormalActionCount"))) for r in mine)
    quote = (f"EPA ECHO lists {len(mine)} facility records whose registered name begins with \"{name}\"{label}; "
             f"{len(penalised)} of them have penalties on record, totaling ${total:,.0f}, with {formal} formal enforcement actions.")
    one_word = len(toks) == 1
    note = ("Computed from EPA ECHO: only facilities whose registered name begins with this name are counted, so the figures are "
            "likely an UNDERCOUNT (subsidiaries and plants registered under other names are not included), and an unrelated "
            "business that happens to share the name could be included."
            + (" This name is a single word, so the match is weaker; treated as 'partial'." if one_word else "")
            + " Facilities with no penalties on record are not read as 'no violations'.")
    return [Finding("env.violations", "partial" if one_word else "yes", quote, "https://echo.epa.gov/",
                    "EPA ECHO enforcement records", "registry", note)]


# ------------------------------------------------------------------ Open Beauty Facts: cruelty-free labels

OBF = "https://world.openbeautyfacts.org"
CF_TAGS = ("leaping-bunny", "leaping bunny", "cruelty-free-international", "peta", "not-tested-on-animals",
           "cruelty-free", "no-animal-testing", "against-animal-testing")


def obf_labels(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    want = {"an.cruelty_free_cert", "an.vegan_options"} & active
    if not want or subject.kind not in ("company", "product"):
        return [], []
    brand_slug = re.sub(r"[^a-z0-9]+", "-", subject.name.lower()).strip("-")
    try:
        d = http.get_json(f"{OBF}/api/v2/search", {"brands_tags": brand_slug, "page_size": 100,
                                                    "fields": "product_name,brands,labels_tags"})
    except (httpx.HTTPError, ValueError):
        return [], []
    prods = d.get("products", [])
    n = len(prods)
    if n == 0:
        return [], []
    def has(p, pred):
        return any(pred(t.lower()) for t in (p.get("labels_tags") or []))
    cf = sum(1 for p in prods if has(p, lambda t: any(k in t for k in CF_TAGS)))
    lb = sum(1 for p in prods if has(p, lambda t: "leaping" in t))
    vg = sum(1 for p in prods if has(p, lambda t: t in ("en:vegan", "en:vegan-society", "en:vegan-society-approved")))
    brand = f"\"{subject.name}\""
    note = ("From Open Beauty Facts, an open volunteer-edited database: labels are entered by contributors from product "
            "packaging and are not verified against the certifier. Absence of a label is not read as 'no'.")
    out, url = [], f"{OBF}/brand/{brand_slug}"
    if "an.cruelty_free_cert" in want and cf:
        which = f"{lb} carry a 'Leaping bunny' label" if lb else "none carry a Leaping Bunny label specifically"
        out.append(Finding("an.cruelty_free_cert", "yes" if lb else "partial",
                           f"Open Beauty Facts lists {n} products from the brand {brand}; contributors tagged {cf} of them with a "
                           f"cruelty-free or not-tested-on-animals label ({which}).", url, "Open Beauty Facts", "reference", note))
    if "an.vegan_options" in want and vg:
        out.append(Finding("an.vegan_options", "yes",
                           f"Open Beauty Facts lists {n} products from the brand {brand}; contributors tagged {vg} of them as vegan.",
                           url, "Open Beauty Facts", "reference", note))
    return out, []


# ------------------------------------------------------------------ SEC: disclosed CEO pay ratio

SEC_UA = "plainsight/{v} ({email})"
SEC_UA_NO_EMAIL = "plainsight/{v} (open-source values checker)"
_SENT = re.compile(r"[^.!?]*\bratio\b[^.!?]*\b(?:median|CEO|chief executive|employee)[^.!?]*[.!?]", re.I)
_RATIO = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(?:to|:)\s*1(?![\d]|[.,]\d)", re.I)


def parse_pay_ratio(text: str) -> tuple[float, str] | None:
    """Find the disclosed CEO-to-median-employee pay ratio. Returns (ratio, verbatim sentence) or None if absent/ambiguous."""
    text = re.sub(r"\s+", " ", text)
    hits: dict[float, str] = {}
    for m in _SENT.finditer(text):
        sent = m.group(0).strip()
        if not re.search(r"(?i)(median|annual total compensation|pay ratio)", sent):
            continue
        for r in _RATIO.finditer(sent):
            v = float(r.group(1).replace(",", ""))
            if v >= 2:
                hits.setdefault(v, sent)
    if len(hits) != 1:
        return None                         # none found, or conflicting numbers: don't guess
    v = next(iter(hits))
    return v, hits[v]


def sec_pay_ratio(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    cik, who = (subject.cik, "") if subject.cik else (subject.parent_cik, f" (parent company {subject.parent})")
    if "emp.ceo_pay_ratio" not in active or not cik:
        return [], []
    email = (cfg["sources"].get("contact_email") or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return [], ["CEO pay ratio was skipped: the SEC requires a contact email to download filings. Add yours under Settings."]
    ua = {"User-Agent": SEC_UA.format(email=email, v=__version__)}
    try:
        subs = http.get_json(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=ua)
        r = subs["filings"]["recent"]
        idx = next((i for i, f in enumerate(r["form"]) if f == "DEF 14A"), None)
        if idx is None:
            return [], []
        acc, doc, date = r["accessionNumber"][idx], r["primaryDocument"][idx], r["filingDate"][idx]
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}"
        cached = http.cache_get("sec_ratio", url)
        if cached is None:
            time.sleep(0.3)
            resp = http.client().get(url, headers=ua)
            if resp.status_code != 200:
                return [], ["The SEC refused or could not serve the proxy statement, so the CEO pay ratio was skipped."]
            text = http.html_to_text(resp.text, url)
            cached = {"hit": parse_pay_ratio(text)}
            http.cache_put("sec_ratio", url, cached)
        hit = cached.get("hit")
        if not hit:
            return [], []
        ratio, sentence = hit
        return [Finding("emp.ceo_pay_ratio", "yes" if ratio > 300 else "no", sentence[:400] + who, url,
                        f"SEC proxy statement (DEF 14A) filed {date}", "registry",
                        f"The disclosed ratio is {ratio:,.0f}:1; the question asks whether it is over 300:1. Parsed from the filing text.")], []
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError):
        return [], ["The SEC filing could not be read, so the CEO pay ratio was skipped."]


def sec_company(subject: Subject, cfg: dict, active: set[str]) -> tuple[list[Finding], list[str]]:
    """EDGAR company record: is this a registered, publicly reporting company? (Reported as partial.)"""
    if "pol.public_company" not in active or subject.kind != "company" or not subject.cik:
        return [], []
    email = (cfg["sources"].get("contact_email") or "").strip()
    ua = {"User-Agent": SEC_UA.format(email=email, v=__version__) if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
          else SEC_UA_NO_EMAIL.format(v=__version__)}
    try:
        subs = http.get_json(f"https://data.sec.gov/submissions/CIK{subject.cik}.json", headers=ua, timeout=30)
    except (httpx.HTTPError, KeyError, ValueError):
        return [], []
    name = str(subs.get("name") or subject.name)
    sic = str(subs.get("sicDescription") or "").strip()
    state = str(subs.get("stateOfIncorporation") or "").strip()
    fy = str(subs.get("fiscalYearEnd") or "").strip()
    detail = "; ".join(x for x in (f"SIC {sic}" if sic else "", f"incorporated in {state}" if state else "",
                                   f"fiscal year ends {fy}" if fy else "") if x)
    quote = (f"SEC EDGAR lists {name} as a registered filer (CIK {subject.cik}"
             + (f"; {detail}" if detail else "") + ").")
    note = ("From SEC EDGAR's company record. Registration means the entity files with the SEC; it is not proof that its "
            "shares trade publicly (pre-IPO registrants, foreign private issuers and some subsidiaries also file), so this "
            "is counted as partial evidence only.")
    return [Finding("pol.public_company", "partial", quote,
                    f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={subject.cik}&type=&dateb=&owner=include&count=40",
                    f"SEC EDGAR: {name}", "registry", note)], []


CONNECTORS = [
    ("fec.gov", fec_donations),
    ("epa.gov", epa_enforcement),
    ("openbeautyfacts.org", obf_labels),
    ("sec.gov", sec_pay_ratio),
    ("sec.gov", sec_company),
    ("wikidata.org", wikidata_person),
    ("openfoodfacts.org", certifiers.label_findings),
    ("energystar.gov", certifiers.energy_star),
]


def run_all(subject: Subject, cfg: dict, active: set[str], enabled=lambda domain: True, log=print) -> tuple[list[Finding], list[str]]:
    """Run every registry connector that is switched on and relevant. Never raises."""
    findings: list[Finding] = []
    notes: list[str] = []
    for domain, fn in CONNECTORS:
        if not enabled(domain):
            continue
        try:
            f, n = fn(subject, cfg, active)
        except Exception as e:                       # a connector must never take the whole check down
            f, n = [], [f"{domain} lookup failed unexpectedly ({type(e).__name__})."]
        if f:
            log(f"    {domain}: {len(f)} structured finding{'s' if len(f) != 1 else ''}")
        findings += f
        notes += n
    return findings, notes
