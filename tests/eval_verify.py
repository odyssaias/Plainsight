"""Measure the checker against hand-labelled cases. Usage: python tests/eval_verify.py [provider:model ...]
A case passes if the checker's verdict is one of the acceptable ones. Costs real model calls."""
import json, sys, time
from pathlib import Path
from plainsight import catalog
from plainsight.config import load_config
from plainsight.llm import PROVIDERS
from plainsight.models import Evidence, Subject
from plainsight.verify import Verifier

import os
CASEFILE = os.environ.get("CASES", "verify_cases.json")
cases = json.loads((Path(__file__).parent / "data" / CASEFILE).read_text())
SUPPORTS_BASELINE = sum(1 for c in cases if "supports" in c["expect"])
cfg = load_config()
specs = sys.argv[1:] or [f"{cfg['llm']['provider']}:{cfg['llm']['model']}"]
for spec in specs:
    prov, model = spec.split(":", 1)
    from plainsight.config import resolve_key
    kw = {"base_url": cfg["llm"]["base_url"], "api_key": resolve_key(cfg["llm"])} if cfg["llm"]["provider"] == prov else {}
    llm = PROVIDERS[prov](model=model, **kw)
    v = Verifier(llm, 1)
    ok = 0; t0 = time.time(); bad = []
    for c in cases:
        f = catalog.all_facts()[c["fid"]]
        ev = Evidence(c["answer"], c["quote"], "https://x.test", "doc", "reference", c["context"])
        try:
            r = v.check(Subject(c["subject"], c["kind"]), {"q": f.q, "hint": f.hint}, ev)
        except Exception as e:
            r = {"verdict": "ERROR", "reason": str(e)[:80]}
        good = r["verdict"] in c["expect"]
        ok += good
        if not good: bad.append((c["id"], c["answer"], r["verdict"], c["expect"], r["reason"][:110]))
    print(f"\n{spec} on {CASEFILE}: {ok}/{len(cases)} correct  ({round(time.time()-t0)}s).  No checking at all would score {SUPPORTS_BASELINE}/{len(cases)}")
    for b in bad: print("   MISS", b)


# ---- functional outcome: what actually happens to each quote after Verifier.run's rules ----
if os.environ.get("FUNCTIONAL"):
    for spec in specs:
        prov, model = spec.split(":", 1)
        v = Verifier(PROVIDERS[prov](model=model), 1)
        keep_ok = drop_ok = keep_n = drop_n = 0
        for c in cases:
            f = catalog.all_facts()[c["fid"]]
            ev = Evidence(c["answer"], c["quote"], "https://x.test", "doc", "reference", c["context"])
            kept, rej = v.run(Subject(c["subject"], c["kind"]), {c["fid"]: {"q": f.q, "hint": f.hint}}, [(c["fid"], ev)], log=lambda m: None)
            should_keep = c["expect"] == ["supports"]
            should_drop = "supports" not in c["expect"]
            if should_keep:
                keep_n += 1; keep_ok += bool(kept)
            if should_drop:
                drop_n += 1; drop_ok += bool(rej) or (bool(kept) and kept[0][1].answer != c["answer"])
            if (should_keep and not kept) or (should_drop and kept and kept[0][1].answer == c["answer"]):
                print("   FUNCTIONAL MISS", c["id"], "kept" if kept else "dropped", c["answer"], "->", (kept or rej)[0][1].answer, "|", (kept or rej)[0][1].note[:90])
        print(f"{spec} on {CASEFILE}: good quotes kept {keep_ok}/{keep_n}; bad quotes removed/corrected {drop_ok}/{drop_n}")
