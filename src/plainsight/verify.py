"""Second pass: does each quoted passage really answer the question it was used for, about this subject?

The extraction model proposes (fact, answer, quote). The checker re-reads the quote WITH the text around it and returns one
of: supports / opposite / partial / irrelevant. Irrelevant quotes are removed from scoring (but kept, visibly, in the report),
'opposite' flips yes<->no, 'partial' downgrades. Results are cached on disk, so re-checking the same quote is free.
"""
from __future__ import annotations

import hashlib
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .llm import LLM, LLMError
from .analyze_rules import NEG
from .models import Evidence, Subject
from .sources import http

PROMPT_VERSION = 1
TTL = 90 * 24 * 3600
VERDICTS = ["supports", "opposite", "partial", "irrelevant"]

SYSTEM = """You are a strict fact-checker for a values-checking tool. You are given a subject, a yes/no question about it, an answer someone proposed, and the passage that answer was based on. Decide ONLY from the passage whether the proposed answer is justified.

Verdicts:
- supports: the passage states, or clearly implies, that the proposed answer is correct FOR THE SUBJECT.
- opposite: the passage states the opposite of the proposed answer (e.g. the proposal says yes but the passage says the subject does not).
- partial: true only for some products, regions, users or conditions, or the passage is an allegation or criticism when the question asks for a confirmed finding.
- irrelevant: the passage does not answer THIS question. Typical reasons: it concerns a related but different topic; it is about another company or person; it is a general statement not about the subject; it only gives someone's opinion; or the subject is campaigning against / avoiding the thing the question asks about.

Examples:
Q: Does it sell users' personal data? Proposed: yes. Passage: "We share information with vendors who help us run the service." -> irrelevant (sharing with vendors is not selling).
Q: Does it sell users' personal data? Proposed: yes. Passage: "We do not sell your personal data." -> opposite.
Q: Has it been linked to deforestation? Proposed: yes. Passage: "Acme campaigns against palm oil because of its effect on forests." -> irrelevant (campaigning against is not causing).
Q: Does it offer vegan options? Proposed: yes. Passage: "95% of our products are vegan." -> supports.
Q: Has it been cited for wage violations? Proposed: yes. Passage: "Workers say they were underpaid." -> partial (allegation only).

Write one short sentence of reasoning first, then give the verdict."""

SCHEMA = {"type": "object", "properties": {"reason": {"type": "string"}, "verdict": {"type": "string", "enum": VERDICTS}},
          "required": ["reason", "verdict"]}


class Verifier:
    def __init__(self, llm: LLM, workers: int | None = None):
        self.llm = llm
        self.workers = workers or (1 if llm.name == "ollama" else 4)
        self.stats: Counter = Counter()
        self._lock = threading.Lock()
        self._fails = 0
        self.dead = False

    # ---- one quote ----
    def _key(self, subject: Subject, fact: dict, ev: Evidence) -> str:
        h = hashlib.sha256("|".join([str(PROMPT_VERSION), self.llm.name, self.llm.model, subject.name.lower(), subject.parent.lower(),
                                     fact["q"], fact.get("hint", ""), ev.answer, ev.quote, ev.context]).encode()).hexdigest()
        return h

    def _prompt(self, subject: Subject, fact: dict, ev: Evidence) -> str:
        who = subject.name + f" ({subject.kind}" + (f", owned by {subject.parent}" if subject.parent else "") + ")"
        guide = f"\nGuidance for this question: {fact['hint']}" if fact.get("hint") else ""
        return (f"Subject: {who}\nQuestion: {fact['q']}{guide}\nProposed answer: {ev.answer.upper()}\nSource: {ev.title} [{ev.tier}]\n\n"
                f"Passage:\n{ev.context or ev.quote}\n\nThe quoted part the answer relies on:\n\"{ev.quote}\"")

    def check(self, subject: Subject, fact: dict, ev: Evidence) -> dict:
        key = self._key(subject, fact, ev)
        hit = http.cache_get("verify", key, ttl=TTL)
        if hit and hit.get("verdict") in VERDICTS:
            with self._lock:
                self.stats["cached"] += 1
            return hit
        raw = self.llm.complete_json(SYSTEM, self._prompt(subject, fact, ev), SCHEMA, max_tokens=220)
        verdict = raw.get("verdict")
        if verdict not in VERDICTS:
            raise LLMError(f"checker returned an unusable verdict: {verdict!r}")
        out = {"verdict": verdict, "reason": str(raw.get("reason", "")).strip()[:240]}
        http.cache_put("verify", key, out)
        return out

    def _safe(self, subject, fact, ev):
        if self.dead:
            return None
        try:
            r = self.check(subject, fact, ev)
            with self._lock:
                self._fails = 0
            return r
        except LLMError:
            with self._lock:
                self._fails += 1
                if self._fails >= 3:
                    self.dead = True          # the checker is unreachable: stop wasting time, report it
            return None

    # ---- a batch ----
    def run(self, subject: Subject, facts: dict[str, dict], cands: list[tuple[str, Evidence]], log=print):
        """-> (kept, rejected), each a list of (fact_id, Evidence). Mutates Evidence (answer/checked/note)."""
        if not cands:
            return [], []
        log(f"    double-checking {len(cands)} quote{'s' if len(cands) != 1 else ''}")
        with ThreadPoolExecutor(self.workers) as ex:
            results = list(ex.map(lambda c: self._safe(subject, facts[c[0]], c[1]), cands))
        kept, rejected = [], []
        for (fid, ev), res in zip(cands, results):
            if res is None:
                ev.checked, ev.note = False, "The checker could not be reached for this quote."
                self.stats["unchecked"] += 1
                kept.append((fid, ev))
                continue
            self.stats["checked"] += 1
            v, reason = res["verdict"], res["reason"]
            if v == "supports":
                ev.checked = True
                kept.append((fid, ev))
            elif v == "opposite" and ev.answer == "yes" and NEG.search(ev.quote):
                # Only reverse yes -> no when the quote itself contains an explicit denial ("we do not sell ..."),
                # the same rule used when the extractor proposes a "no". Everything else is dropped, never reversed.
                ev.answer, ev.checked = "no", True
                ev.note = f"Checker reversed this from yes to no: {reason}"
                self.stats["flipped"] += 1
                kept.append((fid, ev))
            elif v == "opposite":
                ev.note = f"The passage says the opposite of the proposed answer. {reason}".strip()
                self.stats["rejected"] += 1
                rejected.append((fid, ev))
            elif v == "partial" and ev.answer != "no":
                if ev.answer != "partial":
                    ev.note = f"Checker downgraded this to partial: {reason}"
                    ev.answer = "partial"
                    self.stats["adjusted"] += 1
                ev.checked = True
                kept.append((fid, ev))
            else:
                ev.note = reason or "The passage doesn't answer this question."
                self.stats["rejected"] += 1
                rejected.append((fid, ev))
        return kept, rejected

    def summary(self) -> dict:
        return {"enabled": True, "model": f"{self.llm.name}:{self.llm.model}", **{k: int(v) for k, v in self.stats.items()}}
