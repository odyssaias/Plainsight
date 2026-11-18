"""The rules that make results trustworthy. No network, no model."""
from plainsight import catalog
from plainsight.analyze import _status, quote_in_text, chunk_text
from plainsight.config import DEFAULT_CONFIG
from plainsight.models import Evidence, FactResult, Subject
from plainsight.profile import apply_presets, remove_preset, stance
from plainsight.scoring import build_report
from plainsight.sources.tiers import allowed, classify, category_domains

SUBJ = Subject("Acme", "company", site="acme.com")


def ev(ans, tier, url="https://x.test/a"):
    return Evidence(ans, "quote text here", url, "t", tier)


# ---- catalog ----
def test_catalog_loads_and_ids_unique():
    cats = catalog.categories()
    assert len(cats) == 11
    ids = [f.id for c in cats.values() for f in c.facts]
    assert len(ids) == len(set(ids)) >= 80
    assert all(f.applies for c in cats.values() for f in c.facts)


def test_presets_reference_real_facts_and_categories():
    for name, p in catalog.presets().items():
        for fid in p.get("stances", {}):
            assert fid in catalog.all_facts(), (name, fid)
        for cid in p.get("care", {}):
            assert cid in catalog.categories(), (name, cid)


def test_curated_sources_reference_real_categories():
    for s in catalog.curated_sources()["site"]:
        assert s["tier"] in ("registry", "reference", "news")
        for c in s["cats"]:
            assert c == "*" or c in catalog.categories(), s


# ---- source tiers: the forum-post-never-confirms rule ----
def test_reddit_is_community_and_never_allowed_in_curated():
    t = classify("https://www.reddit.com/r/beer/comments/x", SUBJ, DEFAULT_CONFIG)
    assert t == "community"
    assert not allowed(t, "curated") and not allowed(t, "custom")


def test_random_blog_is_unvetted_and_not_allowed_in_curated():
    t = classify("https://some-random-blog.example/post", SUBJ, DEFAULT_CONFIG)
    assert t == "unvetted" and not allowed(t, "curated")


def test_official_site_and_gov():
    assert classify("https://www.acme.com/privacy", SUBJ, DEFAULT_CONFIG) == "official"
    assert classify("https://www.osha.gov/x", SUBJ, DEFAULT_CONFIG) == "registry"
    assert classify("https://www.fda.gov/x", SUBJ, DEFAULT_CONFIG) == "registry"


def test_custom_mode_only_user_sites():
    cfg = {**DEFAULT_CONFIG, "sources": {**DEFAULT_CONFIG["sources"], "mode": "custom", "custom_sites": ["mysite.org"],
                                          "add_to_curated": False}}
    assert classify("https://blog.mysite.org/a", SUBJ, cfg) == "user"
    assert category_domains("privacy", cfg) == ["mysite.org"]
    assert not allowed("reference", "custom") and allowed("user", "custom")


def test_lookalike_domain_not_matched():
    assert classify("https://evilreuters.com/x", SUBJ, DEFAULT_CONFIG) == "unvetted"
    assert classify("https://reuters.com.evil.test/x", SUBJ, DEFAULT_CONFIG) == "unvetted"


# ---- evidence resolution ----
def test_community_alone_is_only_reported_never_confirmed():
    assert _status([ev("yes", "community")]) == ("reported", "yes")


def test_company_claim_is_self_reported():
    assert _status([ev("no", "official")]) == ("self_reported", "no")


def test_independent_contradicts_company_is_disputed():
    assert _status([ev("no", "official"), ev("yes", "registry")])[0] == "disputed"


def test_conflicting_independents_disputed():
    assert _status([ev("yes", "reference"), ev("no", "news")])[0] == "disputed"


def test_agreeing_sources_confirmed():
    assert _status([ev("yes", "reference"), ev("yes", "news")]) == ("confirmed", "yes")


def test_community_cannot_override_confirmed():
    assert _status([ev("no", "reference"), ev("yes", "community")]) == ("confirmed", "no")


def test_no_evidence_unknown():
    assert _status([]) == ("unknown", "unknown")


# ---- quote verification ----
def test_quote_must_be_in_text():
    t = "We do not sell your personal information to anyone, ever."
    assert quote_in_text("We do not sell your personal information", t)
    assert quote_in_text("we do not sell your personal information!!", t)
    assert not quote_in_text("We sell everything we collect", t)
    assert not quote_in_text("", t)


def test_chunking_covers_text():
    text = "\n\n".join(f"Paragraph {i}. " + "word " * 200 for i in range(60))
    chunks = chunk_text(text, 5000)
    assert all(len(c) <= 5200 for c in chunks)
    assert "Paragraph 59" in chunks[-1]


# ---- scoring ----
def _results(**kw):
    out = {}
    for fid, (status, ans) in kw.items():
        out[fid] = FactResult(fid, "q", status, ans)
    return out


def _profile(stances, care_val=5, cat="animal_rights", breakers=()):
    return {"care": {c: 0 for c in catalog.categories()} | {cat: care_val}, "stances": stances,
            "deal_breakers": list(breakers), "custom_questions": []}


def test_stance_flips_meaning_not_facts():
    facts = {"pol.lgbtq_support": ("confirmed", "yes")}
    prog = _profile({"pol.lgbtq_support": 1}, cat="political")
    trad = _profile({"pol.lgbtq_support": -1}, cat="political")
    r1 = build_report(SUBJ, {"political": _results(**facts)}, prog, "curated", "m")
    r2 = build_report(SUBJ, {"political": _results(**facts)}, trad, "curated", "m")
    assert r1.overall == 100 and r2.overall == 0


def test_unknown_and_reported_do_not_move_score():
    p = _profile({"an.tests_on_animals": -1, "an.cruelty_free_cert": 1})
    base = {"an.tests_on_animals": ("confirmed", "no")}
    r1 = build_report(SUBJ, {"animal_rights": _results(**base)}, p, "curated", "m")
    r2 = build_report(SUBJ, {"animal_rights": _results(**base, **{"an.cruelty_free_cert": ("reported", "no")})}, p, "open", "m")
    assert r1.overall == r2.overall == 100


def test_deal_breaker_hit_overrides_verdict():
    p = _profile({"an.tests_on_animals": -1, "an.vegan_options": 1}, breakers=["an.tests_on_animals"])
    res = _results(**{"an.tests_on_animals": ("confirmed", "yes"), "an.vegan_options": ("confirmed", "yes")})
    r = build_report(SUBJ, {"animal_rights": res}, p, "curated", "m")
    assert r.verdict == "Deal-breaker" and r.deal_breakers


def test_nothing_known_is_not_enough_evidence():
    p = _profile({"an.tests_on_animals": -1})
    r = build_report(SUBJ, {"animal_rights": _results()}, p, "curated", "m")
    assert r.overall is None and r.verdict == "Not enough evidence"


def test_self_reported_counts_less_than_confirmed():
    p = _profile({"an.tests_on_animals": -1, "an.cruelty_free_cert": 1})
    res = _results(**{"an.tests_on_animals": ("self_reported", "yes"), "an.cruelty_free_cert": ("confirmed", "yes")})
    r = build_report(SUBJ, {"animal_rights": res}, p, "curated", "m")
    assert 50 < r.overall < 100          # confirmed good outweighs the (lightly weighted) self-reported bad


def test_applies_filter_by_kind():
    place = Subject("Diner", "place", near="SLC")
    p = _profile({"pol.donations_right": -1, "rel.halal_certified": 1}, cat="religious")
    r = build_report(place, {"religious": _results(**{"rel.halal_certified": ("confirmed", "yes")})}, p, "curated", "m")
    ids = {k.fact_id for c in r.categories for k in c.concerns}
    assert "rel.halal_certified" in ids and "pol.donations_right" not in ids


def test_presets_stack_without_lowering_care():
    p = {"care": {"religious": 5}, "stances": {}}
    apply_presets(p, ["halal", "vegan"])
    assert p["care"]["religious"] == 5 and p["care"]["animal_rights"] == 5
    assert stance(p, "rel.pork") == -1


# ---- reversible presets ----
import copy


def test_preset_apply_then_undo_restores_exactly():
    p = {"care": {"privacy": 2}, "stances": {"rel.pork": 1}}
    orig = copy.deepcopy(p)
    apply_presets(p, ["vegan", "halal"])
    remove_preset(p, "halal"); remove_preset(p, "vegan")
    assert p["care"] == orig["care"] and p["stances"] == orig["stances"]
    assert p["presets"] == [] and p["preset_log"] == {}


def test_preset_undo_keeps_manual_edits():
    p = {"care": {}, "stances": {}}
    apply_presets(p, ["vegan"])
    p["stances"]["an.vegan_options"] = 0
    p["care"]["animal_rights"] = 2
    remove_preset(p, "vegan")
    assert p["stances"]["an.vegan_options"] == 0 and p["care"]["animal_rights"] == 2
    assert "an.animal_derived" not in p["stances"]          # untouched values still revert


def test_overlapping_presets_remove_first_keeps_shared_value():
    p = {"care": {}, "stances": {}}
    apply_presets(p, ["values_progressive", "values_anticapitalist"])
    remove_preset(p, "values_progressive")
    assert p["stances"]["pol.union_relations"] == 1          # anticapitalist still wants it
    assert "pol.lgbtq_support" not in p["stances"]
    remove_preset(p, "values_anticapitalist")
    assert p["stances"] == {} and p["care"] == {} and p["preset_log"] == {}


def test_overlapping_presets_remove_second_keeps_shared_value():
    p = {"care": {}, "stances": {}}
    apply_presets(p, ["values_progressive", "values_anticapitalist"])
    remove_preset(p, "values_anticapitalist")
    assert p["stances"]["pol.union_relations"] == 1          # progressive still wants it
    remove_preset(p, "values_progressive")
    assert p["stances"] == {} and p["care"] == {}


def test_conflicting_presets_undo_restores_earlier():
    p = {"care": {}, "stances": {}}
    apply_presets(p, ["values_progressive", "values_traditional"])
    assert p["stances"]["pol.lgbtq_support"] == -1
    remove_preset(p, "values_traditional")
    assert p["stances"]["pol.lgbtq_support"] == 1


def test_reapply_does_not_duplicate():
    p = {"care": {}, "stances": {}}
    apply_presets(p, ["vegan"]); apply_presets(p, ["vegan"])
    assert p["presets"] == ["vegan"]
    remove_preset(p, "vegan")
    assert p["stances"] == {} and p["care"] == {}


# ---- source switches ----
def test_disabled_source_never_confirms():
    cfg = {**DEFAULT_CONFIG, "sources": {**DEFAULT_CONFIG["sources"], "disabled_sites": ["leapingbunny.org"]}}
    assert classify("https://www.leapingbunny.org/x", SUBJ, cfg) == "unvetted"
    assert "leapingbunny.org" not in category_domains("animal_rights", cfg)
    assert classify("https://www.leapingbunny.org/x", SUBJ, DEFAULT_CONFIG) == "registry"


def test_peta_off_by_default_and_consumer_rights_wiki_on():
    assert "crueltyfree.peta.org" in DEFAULT_CONFIG["sources"]["disabled_sites"]
    assert classify("https://crueltyfree.peta.org/company/x", SUBJ, DEFAULT_CONFIG) == "unvetted"
    assert "crueltyfree.peta.org" not in category_domains("animal_rights", DEFAULT_CONFIG)
    assert classify("https://consumerrights.wiki/w/Example", SUBJ, DEFAULT_CONFIG) == "reference"
    assert DEFAULT_CONFIG["alternatives"]["enabled"] is False


def test_alternative_names_must_appear_in_text():
    from plainsight.alternatives import _norm
    assert _norm("Alpha Chat") in _norm("Try Alpha Chat for teams.")
    assert _norm("Beta Chat") not in _norm("Try Alpha Chat for teams.")


def test_legacy_preset_without_log_still_undoes():
    p = {"care": {"animal_rights": 5}, "stances": {"an.tests_on_animals": -1, "an.vegan_options": 0}, "presets": ["vegan"]}
    remove_preset(p, "vegan")
    assert p["presets"] == [] and "an.tests_on_animals" not in p["stances"] and "animal_rights" not in p["care"]
    assert p["stances"]["an.vegan_options"] == 0                 # hand-edited value kept


# ---- verification pass (no model: a stub LLM) ----
from plainsight.llm.base import LLM
from plainsight.verify import Verifier


class StubLLM(LLM):
    name, model = "stub", "stub-1"

    def __init__(self, verdict, reason="because"):
        self.verdict, self.reason, self.calls = verdict, reason, 0

    def complete_json(self, system, user, schema, max_tokens=0):
        self.calls += 1
        return {"verdict": self.verdict, "reason": self.reason}

    def complete_text(self, *a, **k):
        return ""


def _run(verdict, answer="yes", quote="Acme sells your data to brokers"):
    ev = Evidence(answer, quote, "https://x.test/a", "doc", "reference", "context " + quote)
    v = Verifier(StubLLM(verdict), 1)
    kept, rej = v.run(SUBJ, {"priv.sells_data": {"q": "Does it sell data?", "hint": ""}}, [("priv.sells_data", ev)], log=lambda m: None)
    return ev, kept, rej, v


def test_verify_supports_keeps_and_marks_checked(tmp_path, monkeypatch):
    monkeypatch.setattr("plainsight.sources.http.CACHE_DIR", tmp_path)
    ev, kept, rej, _ = _run("supports")
    assert kept and not rej and ev.checked and ev.answer == "yes"


def test_verify_irrelevant_removed_but_returned(tmp_path, monkeypatch):
    monkeypatch.setattr("plainsight.sources.http.CACHE_DIR", tmp_path)
    ev, kept, rej, v = _run("irrelevant")
    assert rej and not kept and v.stats["rejected"] == 1 and ev.note


def test_verify_partial_downgrades_yes(tmp_path, monkeypatch):
    monkeypatch.setattr("plainsight.sources.http.CACHE_DIR", tmp_path)
    ev, kept, rej, _ = _run("partial")
    assert kept and ev.answer == "partial" and "downgraded" in ev.note


def test_verify_opposite_only_flips_when_quote_has_denial(tmp_path, monkeypatch):
    monkeypatch.setattr("plainsight.sources.http.CACHE_DIR", tmp_path)
    ev, kept, rej, _ = _run("opposite", quote="We do not sell your personal data")
    assert kept and ev.answer == "no"
    ev2, kept2, rej2, _ = _run("opposite", quote="Acme shares data with vendors")
    assert rej2 and not kept2                 # no explicit denial in the quote -> dropped, never reversed


def test_verify_caches_results(tmp_path, monkeypatch):
    monkeypatch.setattr("plainsight.sources.http.CACHE_DIR", tmp_path)
    ev, _, _, v = _run("supports")
    ev2 = Evidence("yes", ev.quote, "https://x.test/a", "doc", "reference", ev.context)
    v.run(SUBJ, {"priv.sells_data": {"q": "Does it sell data?", "hint": ""}}, [("priv.sells_data", ev2)], log=lambda m: None)
    assert v.llm.calls == 1 and v.stats["cached"] == 1


def test_verify_unreachable_keeps_quote_unchecked(tmp_path, monkeypatch):
    from plainsight.llm.base import LLMError
    monkeypatch.setattr("plainsight.sources.http.CACHE_DIR", tmp_path)

    class Down(StubLLM):
        def complete_json(self, *a, **k):
            raise LLMError("down")
    ev = Evidence("yes", "q q q q q q q q", "https://x.test", "d", "reference", "c")
    v = Verifier(Down("x"), 1)
    kept, rej = v.run(SUBJ, {"priv.sells_data": {"q": "?", "hint": ""}}, [("priv.sells_data", ev)], log=lambda m: None)
    assert kept and not ev.checked and v.stats["unchecked"] == 1


def test_rejected_quotes_do_not_affect_status():
    r = FactResult("priv.sells_data", "q")
    r.evidence = [ev("no", "reference")]
    r.rejected = [ev("yes", "reference")]
    assert _status(r.evidence) == ("confirmed", "no")


def test_every_hint_refers_to_real_fact():
    from plainsight import catalog as c
    assert sum(1 for f in c.all_facts().values() if f.hint) >= 20


def test_negation_ignores_no_longer_and_not_only():
    from plainsight.analyze_rules import NEG
    assert not NEG.search("kept until it is no longer needed")
    assert not NEG.search("including, but not limited to, advertisers")
    assert NEG.search("we do not sell your data")
    assert NEG.search("Data is never shared")


# ---- registry connectors (pure logic; no network) ----
from plainsight.sources import registries as R
from plainsight.analyze import add_findings
from plainsight.models import Finding


def test_pay_ratio_parses_single_clear_number():
    t = "Pay Ratio. The ratio of the annual total compensation of our CEO to the median employee was 1,019 to 1. We believe this is reasonable."
    v, sent = R.parse_pay_ratio(t)
    assert v == 1019 and "1,019 to 1" in sent


def test_pay_ratio_refuses_ambiguous_or_missing():
    assert R.parse_pay_ratio("No ratio disclosed here at all.") is None
    two = ("The ratio of CEO pay to the median employee was 120 to 1. Last year the ratio of the median employee pay to CEO "
           "compensation was 300 to 1.")
    assert R.parse_pay_ratio(two) is None


def test_name_matching_is_prefix_on_tokens_not_substring():
    toks = R._tokens("Example Corp.")
    assert toks == ["example"]
    assert R._starts_with_name("EXAMPLE INC PAC FOR GOOD GOVERNMENT", toks)
    assert not R._starts_with_name("NOT AN EXAMPLE LLC", toks)
    assert not R._starts_with_name("COUNTER EXAMPLE FARMS", toks)


def test_registry_finding_is_confirming_and_flagged_structured():
    r = {"env.violations": FactResult("env.violations", "q")}
    add_findings(r, [Finding("env.violations", "yes", "3 facilities, $10,000 in penalties", "https://x.test", "EPA", "registry", "n")])
    assert r["env.violations"].status == "confirmed" and r["env.violations"].evidence[0].structured


def test_registry_conflicts_with_reference_become_disputed():
    r = {"x": FactResult("x", "q")}
    r["x"].evidence = [ev("no", "reference")]
    add_findings(r, [Finding("x", "yes", "q", "https://x.test", "t", "registry")])
    assert r["x"].status == "disputed"


def test_registry_connectors_respect_inactive_facts():
    s = Subject("Example", "company")
    cfg = DEFAULT_CONFIG
    for fn in (R.fec_donations, R.epa_enforcement, R.obf_labels, R.sec_pay_ratio):
        assert fn(s, cfg, set()) == ([], [])


def test_sec_needs_contact_email(monkeypatch):
    s = Subject("Example", "company", cik="0000000001")
    f, notes = R.sec_pay_ratio(s, DEFAULT_CONFIG, {"emp.ceo_pay_ratio"})
    assert f == [] and notes and "email" in notes[0].lower()


def test_new_sources_in_curated_and_switchable():
    from plainsight.sources.tiers import is_off
    cfg = {**DEFAULT_CONFIG, "sources": {**DEFAULT_CONFIG["sources"], "disabled_sites": ["epa.gov"]}}
    assert is_off("epa.gov", cfg) and not is_off("fec.gov", cfg)
    doms = {s["domain"] for s in catalog.curated_sources()["site"]}
    assert {"fec.gov", "epa.gov", "sec.gov", "openbeautyfacts.org"} <= doms


# ---- FEC party split, with simulated API responses ----
def _fake_fec(monkeypatch, recipients, parties, pac_name="EXAMPLE INC. PAC FOR GOOD GOVERNMENT"):
    def fake_get(path, params, key):
        if path == "/names/committees/":
            return {"results": [{"id": "C1", "name": pac_name}]}
        if path == "/committees/" and params.get("committee_id") == ["C1"]:
            return {"results": [{"committee_id": "C1", "name": pac_name, "organization_type": "C", "committee_type": "Q"}]}
        if path == "/schedules/schedule_b/by_recipient_id/":
            return {"results": [{"recipient_id": rid, "total": amt} for rid, amt in recipients]}
        if path == "/committees/":
            return {"results": [{"committee_id": rid, "party": parties.get(rid)} for rid in params["committee_id"]]}
        raise AssertionError(path)
    monkeypatch.setattr(R, "_fec_get", fake_get)
    monkeypatch.setattr(R.http, "get_json", lambda *a, **k: {"results": [{"id": "C1", "name": pac_name}]})


def test_fec_mostly_one_party(monkeypatch):
    _fake_fec(monkeypatch, [("A", 70000), ("B", 20000), ("C", 10000)], {"A": "REP", "B": "DEM"})
    f, n = R.fec_donations(Subject("Example", "company"), DEFAULT_CONFIG, {"pol.donations_right", "pol.donations_left"})
    got = {x.fact_id: x.answer for x in f}
    assert got == {"pol.donations_right": "yes", "pol.donations_left": "no"}
    assert "78%" in f[0].quote and "22%" in f[0].quote           # 70k/90k and 20k/90k; unassigned 10k excluded


def test_fec_even_split_is_no_for_both(monkeypatch):
    _fake_fec(monkeypatch, [("A", 50000), ("B", 50000)], {"A": "REP", "B": "DEM"})
    f, _ = R.fec_donations(Subject("Example", "company"), DEFAULT_CONFIG, {"pol.donations_right", "pol.donations_left"})
    assert {x.fact_id: x.answer for x in f} == {"pol.donations_right": "no", "pol.donations_left": "no"}


def test_fec_too_little_identifiable_says_nothing(monkeypatch):
    _fake_fec(monkeypatch, [("A", 3000), ("C", 90000)], {"A": "REP"})
    f, n = R.fec_donations(Subject("Example", "company"), DEFAULT_CONFIG, {"pol.donations_right"})
    assert f == [] and n and "too little" in n[0]


def test_fec_rate_limit_is_reported_not_crashed(monkeypatch):
    def boom(*a, **k):
        raise R.FECLimit()
    monkeypatch.setattr(R, "_fec_get", boom)
    f, n = R.fec_donations(Subject("Example", "company"), DEFAULT_CONFIG, {"pol.donations_right"})
    assert f == [] and "rate limit" in n[0].lower()


def test_fec_ignores_committee_with_different_name(monkeypatch):
    _fake_fec(monkeypatch, [("A", 90000)], {"A": "REP"}, pac_name="SOMEONE ELSE ENTIRELY PAC")
    f, n = R.fec_donations(Subject("Example", "company"), DEFAULT_CONFIG, {"pol.donations_right"})
    assert f == [] and n == []


# ---- OpenAI-compatible: empty reply from a thinking model is retried, not accepted ----
def test_openai_compat_retries_empty_length_reply(monkeypatch):
    from plainsight.llm.openai_compat import OpenAICompat
    calls = []

    def fake_post(self, body, headers):
        calls.append(dict(body))
        if len(calls) == 1:
            return {"finish_reason": "length", "message": {"content": ""}}
        return {"finish_reason": "stop", "message": {"content": "ok"}}
    monkeypatch.setattr(OpenAICompat, "_post", fake_post)
    out = OpenAICompat("m", "http://x/v1", "k").complete_text("s", "u", max_tokens=8)
    assert out == "ok" and calls[1]["max_tokens"] >= 1200 and calls[1].get("reasoning_effort") == "none"


def test_openai_compat_empty_reply_raises(monkeypatch):
    import pytest
    from plainsight.llm.base import LLMError
    from plainsight.llm.openai_compat import OpenAICompat
    monkeypatch.setattr(OpenAICompat, "_post", lambda self, b, h: {"finish_reason": "stop", "message": {"content": ""}})
    with pytest.raises(LLMError):
        OpenAICompat("m", "http://x/v1", "k").complete_text("s", "u")


def test_openai_compat_retries_truncated_json(monkeypatch):
    from plainsight.llm.openai_compat import OpenAICompat
    calls = []

    def fake_post(self, body, headers):
        calls.append(dict(body))
        if len(calls) == 1:
            return {"finish_reason": "length", "message": {"content": '{"reason": "The passage mentions collectin'}}
        return {"finish_reason": "stop", "message": {"content": '{"reason": "ok", "verdict": "supports"}'}}
    monkeypatch.setattr(OpenAICompat, "_post", fake_post)
    out = OpenAICompat("m", "http://x/v1", "k").complete_json("s", "u", {"type": "object"}, max_tokens=220)
    assert out["verdict"] == "supports" and len(calls) == 2
