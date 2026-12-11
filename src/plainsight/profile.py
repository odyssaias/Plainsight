"""What the user cares about. Pure data + helpers; never asserts facts."""
from __future__ import annotations

from . import catalog

DEFAULT_CARE = 3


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
