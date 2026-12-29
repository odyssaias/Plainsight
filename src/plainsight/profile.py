"""What the user cares about. Pure data + helpers; never asserts facts."""
from __future__ import annotations

import difflib
import json

from . import catalog
from .config import DEFAULT_PROFILE

DEFAULT_CARE = 3
MAX_QUESTIONS = 20                          # free-form custom questions kept, mirrors clean_profile


def care(profile: dict, cat_id: str) -> int:
    return int(profile.get("care", {}).get(cat_id, DEFAULT_CARE))


def stance(profile: dict, fact_id: str) -> int:
    """User override if present, else the catalog default (which only matters if the category is cared about)."""
    s = profile.get("stances", {})
    if fact_id in s:
        return int(s[fact_id])
    f = catalog.effective_facts(profile).get(fact_id)
    return f.default if f else 0


def apply_presets(profile: dict, names: list[str]) -> dict:
    """Apply presets, recording every value each one sets (and what it was before) so it can be undone later."""
    ps = catalog.presets()
    log = profile.setdefault("preset_log", {})
    for n in names:
        if n not in ps:
            raise KeyError(f"unknown preset '{n}' (available: {', '.join(ps)})")
        if n in profile.setdefault("presets", []):
            remove_preset(profile, n)                    # re-applying starts from a clean slate
        entry = {"care": {}, "stances": {}}
        care_now, st_now = profile.setdefault("care", {}), profile.setdefault("stances", {})
        for cat, lvl in ps[n].get("care", {}).items():
            before = care_now.get(cat)
            after = max(int(lvl), int(before if before is not None else 0))
            entry["care"][cat] = ({"before": int(before)} if before is not None else {}) | {"after": after}
            care_now[cat] = after
        for fid, st in ps[n].get("stances", {}).items():
            before, after = st_now.get(fid), int(st)
            entry["stances"][fid] = ({"before": int(before)} if before is not None else {}) | {"after": after}
            st_now[fid] = after
        log[n] = entry
        profile["presets"].append(n)
    return profile


def remove_preset(profile: dict, name: str) -> dict:
    """Undo a preset.

    - A value goes back to what it was before the preset, but only if nothing has changed it since. If you edited it
      by hand afterwards, your edit is kept.
    - If a preset applied later also sets that value, it stays (it is still wanted) and simply inherits this preset's
      'before', so removing that one later still restores the right thing.
    """
    log = profile.setdefault("preset_log", {})
    order = profile.get("presets", [])
    later = order[order.index(name) + 1:] if name in order else []
    entry = log.pop(name, None)
    was_listed = name in order
    if was_listed:
        order.remove(name)
    if entry is None and was_listed and name in catalog.presets():
        # Applied before undo records existed: we can't know the old values, so drop any value that still equals
        # what the preset sets (unless another applied preset also sets it that way).
        keep = {sec: {k: v for q in order for k, v in catalog.presets().get(q, {}).get(sec, {}).items()}
                for sec in ("care", "stances")}
        for sec in ("care", "stances"):
            store = profile.setdefault(sec, {})
            for key, val in catalog.presets()[name].get(sec, {}).items():
                if store.get(key) == int(val) and key not in keep[sec]:
                    store.pop(key)
        return profile
    if not entry:
        return profile
    for section in ("care", "stances"):
        store = profile.setdefault(section, {})
        for key, ch in entry.get(section, {}).items():
            if store.get(key) != ch["after"]:
                continue                                  # changed by hand since: leave the user's value alone
            heir = next((q for q in later if key in log.get(q, {}).get(section, {})
                         and log[q][section][key]["after"] == store.get(key)), None)
            if heir:
                h = log[heir][section][key]
                if "before" in ch:
                    h["before"] = ch["before"]
                else:
                    h.pop("before", None)
            elif "before" in ch:
                store[key] = ch["before"]
            else:
                store.pop(key, None)
    return profile


# ------------------------------------------------------------------ normalising


def clean_profile(p: dict) -> dict:
    """Validate a profile coming from the UI, the MCP tools or a hand-edited file.

    Custom categories are normalised first, then care/stances/deal-breakers are checked
    against the categories and facts that actually exist (built-in + this profile's own).
    Unknown ids are dropped silently, so re-read the returned profile after a bulk edit.
    """
    out = json.loads(json.dumps(DEFAULT_PROFILE))
    out["custom_categories"] = catalog.clean_custom_categories(p.get("custom_categories"))
    eff_cats, eff_facts = catalog.effective_categories(out), catalog.effective_facts(out)
    out["care"] = {k: max(0, min(5, int(v))) for k, v in (p.get("care") or {}).items() if k in eff_cats}
    out["stances"] = {k: max(-1, min(1, int(v))) for k, v in (p.get("stances") or {}).items() if k in eff_facts}
    out["deal_breakers"] = [f for f in dict.fromkeys(p.get("deal_breakers") or []) if f in eff_facts]
    out["custom_questions"] = [
        {"q": str(c["q"]).strip()[:300], "stance": -1 if int(c.get("stance", -1)) < 0 else 1,
         "deal_breaker": bool(c.get("deal_breaker"))}
        for c in (p.get("custom_questions") or []) if str(c.get("q", "")).strip()][:MAX_QUESTIONS]
    out["instructions"] = str(p.get("instructions") or "")[:2000]
    out["presets"] = [x for x in (p.get("presets") or []) if x in catalog.presets()]
    log = {}
    for name, e in (p.get("preset_log") or {}).items():
        if name not in out["presets"] or not isinstance(e, dict):
            continue
        clean = {"care": {}, "stances": {}}
        for sec, valid in (("care", eff_cats), ("stances", eff_facts)):
            for key, ch in (e.get(sec) or {}).items():
                if key in valid and isinstance(ch, dict) and "after" in ch:
                    clean[sec][key] = {k: int(ch[k]) for k in ("before", "after") if k in ch}
        log[name] = clean
    out["preset_log"] = log
    return out


# ------------------------------------------------------------------ edits
#
# One function per edit, each returning a *cleaned* profile: clean_profile is the single
# normaliser, so a typo'd id or an out-of-range level is caught here instead of being written to
# disk and silently ignored later. Callers save what comes back (and show it back to the user).


def _need_cat(p: dict, cat_id) -> str:
    cat_id = str(cat_id or "").strip()
    cats = list(catalog.effective_categories(p))
    if cat_id not in cats:
        raise ValueError(f"no category {cat_id!r}; known: {', '.join(cats[:24])}")
    return cat_id


def _need_fact(p: dict, fact_id) -> str:
    fact_id = str(fact_id or "").strip()
    facts = list(catalog.effective_facts(p))
    if fact_id not in facts:
        near = difflib.get_close_matches(fact_id, facts, n=3, cutoff=0.6)
        raise ValueError(f"no fact {fact_id!r}" + (f"; did you mean: {', '.join(near)}" if near else "")
                         + " — ask list_categories for the exact ids")
    return fact_id


def _level(value, low: int, high: int, what: str) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a whole number {low}..{high}") from None
    if not low <= n <= high:
        raise ValueError(f"{what} must be {low}..{high}, got {n}")
    return n


_STANCE_WORDS = {"avoid": -1, "against": -1, "no": -1, "bad": -1, "neutral": 0, "ignore": 0,
                 "none": 0, "off": 0, "prefer": 1, "want": 1, "for": 1, "yes": 1, "good": 1}


def _stance_value(value) -> int:
    if isinstance(value, str) and value.strip().lower() in _STANCE_WORDS:
        return _STANCE_WORDS[value.strip().lower()]
    return _level(value, -1, 1, "stance")


def set_care(profile: dict, cat_id, level) -> dict:
    """How much the user cares about a category: 0 (not at all) .. 5 (central)."""
    p = clean_profile(profile)
    cid = _need_cat(p, cat_id)
    p["care"][cid] = _level(level, 0, 5, "care")
    return clean_profile(p)


def set_stance(profile: dict, fact_id, stance) -> dict:
    """Which way a single fact should count: -1 avoid, 0 ignore, +1 prefer."""
    p = clean_profile(profile)
    fid = _need_fact(p, fact_id)
    p["stances"][fid] = _stance_value(stance)
    return clean_profile(p)


def set_deal_breaker(profile: dict, fact_id, enabled: bool = True) -> dict:
    """A fact whose 'hit' outcome caps the verdict regardless of the rest of the score."""
    p = clean_profile(profile)
    fid = _need_fact(p, fact_id)
    if enabled and fid not in p["deal_breakers"]:
        p["deal_breakers"].append(fid)
    elif not enabled:
        p["deal_breakers"] = [f for f in p["deal_breakers"] if f != fid]
    return clean_profile(p)


def add_category(profile: dict, name, questions, blurb: str = "") -> tuple[dict, str]:
    """Add a user category from a name plus one or more yes/no questions. Returns (profile, category id)."""
    p = clean_profile(profile)
    qs = [questions] if isinstance(questions, str) else list(questions or [])
    qs = [str(q).strip() for q in qs if str(q).strip()]
    if not qs:
        raise ValueError("a category needs at least one yes/no question")
    name = str(name or "").strip()
    if not name:
        raise ValueError("a category needs a name")
    before = {c["id"] for c in p["custom_categories"]}
    raw = list(p["custom_categories"]) + [
        {"name": name, "blurb": str(blurb or f"Your own category: {name}"),
         "facts": [{"q": q} for q in qs]}]
    p["custom_categories"] = catalog.clean_custom_categories(raw)
    new = [c["id"] for c in p["custom_categories"] if c["id"] not in before]
    if not new:
        raise ValueError(f"could not add {name!r}: its id clashes with an existing category, or every "
                         f"question was empty (at most {catalog.MAX_CUSTOM_CATEGORIES} own categories)")
    return clean_profile(p), new[0]


def remove_category(profile: dict, cat_id) -> dict:
    """Remove one of the user's own categories (built-in ones cannot be removed)."""
    p = clean_profile(profile)
    cat_id = str(cat_id or "").strip()
    have = [c["id"] for c in p["custom_categories"]]
    if cat_id not in have:
        raise ValueError(f"no custom category {cat_id!r}; yours: {', '.join(have) or '(none)'} "
                         f"(built-in categories cannot be removed, only set to care 0)")
    p["custom_categories"] = [c for c in p["custom_categories"] if c["id"] != cat_id]
    return clean_profile(p)                          # drops care/stances/deal-breakers on its facts


def add_question(profile: dict, question, stance=-1, deal_breaker: bool = False) -> dict:
    """Add a free-form yes/no question asked of every check (stance: -1 want absent, +1 want present)."""
    p = clean_profile(profile)
    q = str(question or "").strip()[:300]
    if not q:
        raise ValueError("a question cannot be empty")
    if any(c["q"].lower() == q.lower() for c in p["custom_questions"]):
        return p
    if len(p["custom_questions"]) >= MAX_QUESTIONS:
        raise ValueError(f"already {MAX_QUESTIONS} free-form questions; remove one first")
    p["custom_questions"].append({"q": q, "stance": -1 if _stance_value(stance) < 0 else 1,
                                  "deal_breaker": bool(deal_breaker)})
    return clean_profile(p)


def remove_question(profile: dict, question) -> dict:
    """Remove a free-form question by its text or a distinctive part of it."""
    p = clean_profile(profile)
    want = " ".join(str(question or "").lower().split())
    hits = [c["q"] for c in p["custom_questions"] if " ".join(c["q"].lower().split()) == want]
    if not hits:
        hits = [c["q"] for c in p["custom_questions"] if want and want in " ".join(c["q"].lower().split())]
    if not hits:
        mine = "; ".join(c["q"] for c in p["custom_questions"]) or "(none)"
        raise ValueError(f"no question matching {question!r}; yours: {mine}")
    if len(hits) > 1:
        raise ValueError("that matches several questions: " + " | ".join(hits))
    p["custom_questions"] = [c for c in p["custom_questions"] if c["q"] != hits[0]]
    return clean_profile(p)


def use_preset(profile: dict, name, remove: bool = False) -> dict:
    """Apply (or undo) a named preset: a batch of care levels and stances, undoable."""
    p = clean_profile(profile)
    name = str(name or "").strip()
    if name not in catalog.presets():
        raise ValueError(f"unknown preset {name!r}; available: {', '.join(catalog.presets())}")
    if remove:
        remove_preset(p, name)
    else:
        apply_presets(p, [name])
    return clean_profile(p)
