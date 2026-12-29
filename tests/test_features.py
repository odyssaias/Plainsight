"""People, custom categories, certifier connectors and the self-hosted surface.

No network: registry calls are monkeypatched. The point is the rules, not the services.
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from plainsight import catalog, pipeline
from plainsight.config import DEFAULT_CONFIG, DEFAULT_PROFILE
from plainsight.models import KINDS, Doc, FactResult, Finding, Subject
from plainsight.profile import stance
from plainsight.scoring import build_report
from plainsight.sources import certifiers, registries
from plainsight.web import _clean_profile, make_handler

RAW = [{"name": "Local sourcing", "facts": ["Does it buy locally?", "Does it publish its suppliers?"]}]


# ---- people ----
def test_person_is_a_subject_kind_and_has_facts():
    assert "person" in KINDS
    facts = catalog.all_facts()
    assert {"pf.public_office", "pf.party_affiliation", "pf.convicted",
            "pf.donations_left", "pf.donations_right"} <= set(facts)
    assert all("person" in facts[f].applies for f in ("pf.public_office", "pf.party_affiliation", "pf.convicted"))
    assert "person" not in facts["priv.sells_data"].applies      # privacy questions are not about people


def test_person_name_matching_tolerates_fec_format_but_not_other_people():
    assert registries._same_person("MUSK, ELON", "Elon Musk")
    assert registries._same_person("MUSK, ELON R", "Elon Musk")
    assert not registries._same_person("MUSK, KIMBAL", "Elon Musk")
    assert not registries._same_person("Musk", "Elon Musk")
    assert not registries._same_person("", "Elon Musk")


def test_fec_person_contributions_split_by_party(monkeypatch):
    rows = {
        "results": [
            {"contributor_name": "MUSK, ELON", "contribution_receipt_amount": 90_000,
             "committee_id": "C1", "committee": {"party": "REP", "name": "R committee"}},
            {"contributor_name": "MUSK, ELON", "contribution_receipt_amount": 10_000,
             "committee_id": "C2", "committee": {"party": "DEM", "name": "D committee"}},
            {"contributor_name": "MUSK, KIMBAL", "contribution_receipt_amount": 500_000,
             "committee_id": "C3", "committee": {"party": "DEM", "name": "namesake"}},
        ]}

    def fake_get(path, params, key):
        assert path.endswith("schedule_a/")
        return rows

    monkeypatch.setattr(registries, "_fec_get", fake_get)
    findings, notes = registries.fec_donations(
        Subject("Elon Musk", "person"), DEFAULT_CONFIG, {"pf.donations_right", "pf.donations_left"})
    right = next(f for f in findings if f.fact_id == "pf.donations_right")
    left = next(f for f in findings if f.fact_id == "pf.donations_left")
    assert right.answer == "yes" and left.answer == "no"
    assert "90%" in right.quote and "10%" in right.quote
    assert "combined" in right.note            # namesake caveat stays visible


def test_wikidata_person_claims(monkeypatch):
    entity = {"claims": {
        "P39": [{"mainsnak": {"datavalue": {"value": {"id": "Q13218630"}}}}],
        "P102": [{"mainsnak": {"datavalue": {"value": {"id": "Q29552"}}}}],
        "P1399": [],
    }}
    monkeypatch.setattr(registries.connectors, "wikidata_entities", lambda ids: {"Q55223040": entity})
    monkeypatch.setattr(registries.connectors, "wikidata_labels",
                        lambda ids: {"Q13218630": "member of the U.S. House of Representatives",
                                     "Q29552": "Democratic Party"}.get(ids[0], "") if ids else "")
    subj = Subject("Alexandria Ocasio-Cortez", "person", wikidata_id="Q55223040")
    findings, _ = registries.wikidata_person(subj, DEFAULT_CONFIG, registries.PERSON_FACTS)
    by_fact = {f.fact_id: f for f in findings}
    assert by_fact["pf.public_office"].answer == "yes"
    assert by_fact["pf.party_affiliation"].answer == "yes"
    assert "pf.convicted" not in by_fact        # no claim: unknown, never a "no"


# ---- custom categories ----
def test_custom_categories_are_normalised_and_idempotent():
    clean = catalog.clean_custom_categories(RAW)
    assert [c["id"] for c in clean] == ["local_sourcing"]
    assert [f["id"] for f in clean[0]["facts"]] == ["custom.local_sourcing.q1", "custom.local_sourcing.q2"]
    assert clean[0]["facts"][0]["applies"] == list(KINDS)
    assert catalog.clean_custom_categories(clean) == clean


def test_custom_category_cannot_shadow_a_builtin_one_or_have_no_questions():
    assert catalog.clean_custom_categories([{"id": "privacy", "facts": ["Q?"]}]) == []
    assert catalog.clean_custom_categories([{"name": "Empty", "facts": ["   "]}]) == []
    assert catalog.clean_custom_categories("not a list") == []


def test_custom_categories_enter_the_catalog_and_scoring():
    clean = catalog.clean_custom_categories(RAW)
    cid = clean[0]["id"]
    fid = clean[0]["facts"][0]["id"]
    profile = {"custom_categories": clean, "care": {cid: 5}, "stances": {fid: -1}, "deal_breakers": []}
    eff = catalog.effective_categories(profile)
    assert eff[cid].custom and eff[cid].name == "Local sourcing"
    assert stance(profile, fid) == -1
    res = {fid: FactResult(fid, "Does it buy locally?", status="confirmed", answer="yes")}
    rep = build_report(Subject("Acme", "company"), {cid: res}, profile, "curated", "m", [])
    assert rep.overall == 0 and rep.verdict == "Conflicts with your values"


def test_web_profile_cleaner_keeps_custom_categories_and_their_settings():
    clean = catalog.clean_custom_categories(RAW)
    cid, fid = clean[0]["id"], clean[0]["facts"][0]["id"]
    p = _clean_profile({"custom_categories": RAW, "care": {cid: 4, "nope": 5},
                        "stances": {fid: 1, "nope": 1}, "deal_breakers": [fid, "nope"]})
    assert p["custom_categories"][0]["id"] == cid
    assert p["care"] == {cid: 4}
    assert p["stances"] == {fid: 1}
    assert p["deal_breakers"] == [fid]
    assert _clean_profile(p) == p               # saving twice does not re-prefix fact ids


def test_default_profile_shape_has_custom_categories():
    assert DEFAULT_PROFILE["custom_categories"] == []


# ---- end to end through the pipeline (fake model, stubbed gatherer) ----
class FakeLLM:
    name, model = "fake", "fake-1"

    def complete_json(self, system, user, schema, max_tokens=0):
        return {fid: {"quote": "", "answer": "not_mentioned"} for fid in schema["properties"]}

    def complete_text(self, system, user, max_tokens=0):
        return "Summary written from the findings."


class StubGatherer:
    def __init__(self, *a, **k):
        pass

    def prepare(self):
        pass

    def curated_on(self):
        return True

    def on(self, domain):
        return True

    def docs_for(self, cat_id):
        return [Doc("https://x.test/page", "Page", "Some text about the subject.", "reference", "search")]


def test_pipeline_scores_a_custom_category_with_registry_evidence(monkeypatch):
    clean = catalog.clean_custom_categories(RAW)
    cid, fid = clean[0]["id"], clean[0]["facts"][0]["id"]
    care = {c: 0 for c in catalog.categories()}
    care[cid] = 5
    profile = {"custom_categories": clean, "care": care, "stances": {fid: -1},
               "deal_breakers": [], "custom_questions": [], "instructions": ""}
    cfg = {"sources": dict(DEFAULT_CONFIG["sources"]), "llm": dict(DEFAULT_CONFIG["llm"]),
           "verify": {**DEFAULT_CONFIG["verify"], "enabled": False},
           "alternatives": {**DEFAULT_CONFIG["alternatives"], "enabled": False}}
    monkeypatch.setattr(pipeline, "Gatherer", StubGatherer)
    monkeypatch.setattr(pipeline.registries, "run_all", lambda *a, **k: (
        [Finding(fid, "yes", "Registry says yes.", "https://reg.test", "Registry", "registry", "note")], []))
    rep = pipeline.check(Subject("Acme", "company"), cfg, profile, llm=FakeLLM(), log=lambda m: None)
    assert [c.id for c in rep.categories] == [cid]
    assert rep.categories[0].facts[0].status == "confirmed"
    assert rep.overall == 0 and rep.verdict == "Conflicts with your values"


# ---- registry connectors ----
def test_sec_company_record_is_partial_evidence(monkeypatch):
    monkeypatch.setattr(registries.http, "get_json", lambda *a, **k: {
        "name": "Apple Inc.", "sicDescription": "Electronic Computers",
        "stateOfIncorporation": "CA", "fiscalYearEnd": "0927"})
    findings, _ = registries.sec_company(Subject("Apple", "company", cik="0000320193"),
                                         DEFAULT_CONFIG, {"pol.public_company"})
    assert findings[0].fact_id == "pol.public_company" and findings[0].answer == "partial"
    assert "CIK 0000320193" in findings[0].quote and "not proof" in findings[0].note


def test_energy_star_matches_brand_not_substring(monkeypatch):
    rows = [
        {"brand_name": "Taylor Company", "model_name": "Gas Griddle", "product_category": "Commercial Griddles"},
        {"brand_name": "TaylorMade", "model_name": "Something", "product_category": "Golf"},
    ]
    monkeypatch.setattr(certifiers.http, "get_json", lambda *a, **k: rows)
    findings, _ = certifiers.energy_star(Subject("Taylor", "company"), DEFAULT_CONFIG, {"env.certified"})
    assert findings and findings[0].answer == "yes"
    assert "1 certified model" in findings[0].quote
    assert "Taylor Company" in findings[0].quote and "TaylorMade" not in findings[0].quote
    # a product name matches when brand + model number together contain its words
    rows.append({"brand_name": "Taylor Company", "model_name": "Gas Griddle",
                 "model_number": "C835-23", "product_category": "Commercial Griddles"})
    findings, _ = certifiers.energy_star(Subject("Taylor C835", "product"), DEFAULT_CONFIG, {"env.certified"})
    assert findings and findings[0].answer == "yes"


def test_certifier_label_counting():
    products = [{"labels_tags": ["en:organic", "en:fair-trade"]}, {"labels_tags": ["en:halal"]}, {"labels_tags": []}]
    labels = certifiers._labels_of(products)
    assert certifiers._count(labels, certifiers.ENV_LABELS["organic"]) == 1
    assert certifiers._count(labels, certifiers.ENV_LABELS["fair trade"]) == 1
    assert certifiers._count(labels, certifiers.HALAL_LABELS) == 1
    assert certifiers._count(labels, certifiers.KOSHER_LABELS) == 0


# ---- self-hosted surface ----
def test_health_endpoint_reports_version():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=5)
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["version"] and body["busy"] is False
    finally:
        srv.shutdown()
        srv.server_close()


# ---- export (.pdf / .txt / .md) ----
def _export_report() -> dict:
    """A small but complete report: one scored category, kept and rejected quotes."""
    from plainsight.models import Evidence
    from plainsight.pipeline import to_dict
    profile = dict(DEFAULT_PROFILE, care={"privacy": 5}, stances={"priv.sells_data": -1})
    good = Evidence("yes", "We sell your data to partners.", "https://x.test/terms", "Acme Terms",
                    "primary", checked=True, note="Re-read in context.")
    bad = Evidence("yes", "we may share with vendors", "https://x.test/blog", "Acme blog", "official")
    fr = FactResult("priv.sells_data", "Does it sell your data?", "confirmed", "yes", [good], [bad])
    rep = build_report(Subject("Acme & Co", "company", site="acme.com"),
                       {"privacy": {"priv.sells_data": fr}}, profile, "curated", "test:model", ["A warning."])
    return to_dict(rep)


def test_markdown_export_keeps_quotes_sources_and_removed_quotes():
    from plainsight import export
    md = export.markdown(_export_report(), 1767225600.0)
    assert md.startswith("# Acme & Co")
    for needle in ("## Privacy", "Does it sell users' personal data?",
                   "We sell your data to partners.", "https://x.test/terms", "(double-checked)",
                   "removed by the double-check", "A warning.", "no data left this computer"):
        assert needle in md, needle


def test_text_export_is_wrapped_plain_text():
    from plainsight import export
    txt = export.text(_export_report(), 1767225600.0)
    assert "Fit with your values:" in txt
    assert "We sell your data to partners." in txt and "https://x.test/terms" in txt
    assert all(len(line) <= 96 for line in txt.splitlines())


def test_pdf_export_is_a_valid_document_with_a_correct_xref():
    from plainsight import export
    pdf = export.pdf(_export_report(), 1767225600.0)
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert b"/Type /Catalog" in pdf and b"/Encoding /WinAnsiEncoding" in pdf
    xref = int(pdf[pdf.rindex(b"startxref"):].split()[1])
    assert pdf[xref:xref + 4] == b"xref"
    rows = pdf[xref:].split(b"\n")
    count = int(rows[1].split()[1])
    for i, row in enumerate(rows[3:2 + count], start=1):        # each offset must point at its object
        assert pdf[int(row.split()[0]):].startswith(b"%d 0 obj" % i), i


def test_export_filename_is_slugged_and_dated():
    from plainsight import export
    assert export.filename(_export_report(), "pdf", 1767225600.0).startswith("plainsight-acme-co-")
    assert export.filename({"subject": {"name": "../../etc/passwd"}}, "md", 0).startswith("plainsight-etc-passwd-")


def test_export_endpoint_serves_all_three_formats(tmp_path, monkeypatch):
    import json

    from plainsight import web
    monkeypatch.setattr(web, "HISTORY_DIR", tmp_path)
    rid = "20260101-000000-acme"
    (tmp_path / f"{rid}.json").write_text(json.dumps({"id": rid, "saved_at": 1767225600.0,
                                                      "report": _export_report()}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = srv.server_address[1]
    srv.RequestHandlerClass = make_handler(port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{port}/api/export"
        for fmt, ctype in (("md", "text/markdown"), ("txt", "text/plain"), ("pdf", "application/pdf")):
            r = httpx.get(f"{base}?id={rid}&fmt={fmt}", timeout=5)
            assert r.status_code == 200, fmt
            assert ctype in r.headers["content-type"]
            assert r.headers["content-disposition"].startswith('attachment; filename="plainsight-acme-co-')
            assert len(r.content) > 200
        assert httpx.get(f"{base}?id={rid}&fmt=exe", timeout=5).status_code == 400
        assert httpx.get(f"{base}?id=../../etc/passwd&fmt=pdf", timeout=5).status_code == 404
        assert httpx.get(base, timeout=5).status_code == 404
    finally:
        srv.shutdown()
        srv.server_close()
