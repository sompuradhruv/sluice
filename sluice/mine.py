"""Mining a whole log: find candidate lines, extract a record from each, drop what the gate rejects.

Candidate = a line whose level is warning or worse (logcat ``W``/``E``/``F``,
kernel ``<4>`` and below).  Each candidate is given to the model on its own,
which is the zero-distractor case it was trained on.  The relevance gate then
separates incidents from other components' errors.
"""
from __future__ import annotations

import re

LEVEL_PATTERNS = [
    re.compile(r"^\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}\s+\d+\s+\d+ ([WEF]) "),  # logcat threadtime
    re.compile(r"^([WEF])/[^(]+\(\s*\d+\):"),  # logcat brief
    re.compile(r"^<([0-4])>"),  # kernel, raw level prefix
]


def candidates(text: str) -> list[tuple[int, str]]:
    """(1-based line number, line) for every line at warning level or worse."""
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        line = line.rstrip()
        if any(p.match(line) for p in LEVEL_PATTERNS):
            out.append((i, line))
    return out


def mine(extract_one, text: str, threshold: float | None = None, limit: int | None = None) -> dict:
    """``extract_one(line) -> {"record", "confidence", "relevance", ...}``.  Returns every candidate with a verdict.

    ``limit`` caps how many candidate lines are examined (the public API sets one); ``truncated`` says whether it bit.
    """
    rows, cand = [], candidates(text)
    for n, line in cand[:limit]:
        r = extract_one(line)
        rel = r.get("relevance")
        keep = True if rel is None or threshold is None else rel >= threshold
        rows.append({"line": n, "text": line, "record": r["record"], "confidence": r["confidence"], "relevance": rel, "incident": keep})
    return {"lines": len(text.splitlines()), "candidates": len(cand), "examined": len(rows), "truncated": len(rows) < len(cand),
            "incidents": sum(r["incident"] for r in rows), "rows": rows}


def score(result: dict, truth: list[dict]) -> dict:
    """Detection precision/recall against labelled incident lines, and exact match on the incidents found."""
    gold = {t["line"]: t["record"] for t in truth}
    found = {r["line"]: r["record"] for r in result["rows"] if r["incident"]}
    tp = [n for n in found if n in gold]
    return {"labelled": len(gold), "reported": len(found), "true_positives": len(tp),
            "precision": round(len(tp) / max(1, len(found)), 4), "recall": round(len(tp) / max(1, len(gold)), 4),
            "exact_on_found": round(sum(found[n] == gold[n] for n in tp) / max(1, len(tp)), 4),
            "end_to_end": round(sum(found[n] == gold[n] for n in tp) / max(1, len(gold)), 4)}
