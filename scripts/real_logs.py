"""Whole-log mode on a real Android log.

Everything else in this project is measured on generated data.  This script runs the shipped model and
relevance gate on the 2,000-line Android sample of the Loghub collection (real framework logs from a phone)
and records what happened as the run ``real-android`` in the evaluation database.

    python scripts/real_logs.py

The log is downloaded from the Loghub repository when first needed and is not redistributed here.
Loghub: Zhu et al., "Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics",
ISSRE 2023, https://github.com/logpai/loghub (free for research and academic work).

Needs numpy only (the NumPy runtime); no PyTorch.
"""
from __future__ import annotations

import collections
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sluice import db  # noqa: E402
from sluice.mine import candidates  # noqa: E402
from sluice.runtime_np import NumpyModel  # noqa: E402

URL = "https://raw.githubusercontent.com/logpai/loghub/master/Android/Android_2k.log"
CACHE = ROOT / "artifacts" / "external" / "Android_2k.log"
# A crude proxy for "this line comes from a subsystem the base model was trained to read" (camera, codec, display):
# the component name.  It says where a line came from, not whether it is one of the model's event types.
IN_SCOPE = re.compile(r"camera|codec|omx|stagefright|surfaceflinger|hwcomposer|hwc|display|panel|dsi", re.I)
TAG = re.compile(r"^\S+ \S+\s+\d+\s+\d+ \w ([^:]*?)\s*:")   # the tag may be padded with spaces before its colon: "E SDK     : ..."


def fetch() -> str:
    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL, timeout=60) as r:
            CACHE.write_bytes(r.read())
    return CACHE.read_text(errors="replace")


def analyse(text: str, model: NumpyModel, limit: int | None = None, progress=None) -> dict:
    """Run every warning-or-worse line through the model and the gate.  ``limit`` examines an evenly spaced sample of that many lines."""
    thr = model.gate["threshold"]
    by = collections.defaultdict(list)
    shapes, kept_events, examples = set(), collections.Counter(), []
    cand = candidates(text)
    total = len(cand)
    if limit and total > limit:
        cand = [cand[int(i * total / limit)] for i in range(limit)]
    for k, (n, line) in enumerate(cand):
        r = model.extract(line)
        tag = (TAG.match(line) or [None, "?"])[1]
        by[tag].append((r["relevance"], r["conf"]))
        shapes.add((tag, re.sub(r"[0-9a-fx]{4,}|\d+", "N", line.split(": ", 1)[-1])[:90]))
        if r["relevance"] >= thr:
            kept_events[r["record"].get("evt", "?")] += 1
            if len(examples) < 12 and not any(e["component"] == tag and e["record"].get("evt") == r["record"].get("evt") for e in examples):
                examples.append({"line": n, "component": tag, "text": line[:200], "record": r["record"], "relevance": round(r["relevance"], 3), "confidence": round(r["conf"], 3)})
        if progress and (k + 1) % 2000 == 0:
            progress(k + 1, len(cand))
    rel = sorted(x for v in by.values() for x, _ in v)
    conf = [c for v in by.values() for _, c in v]
    n = len(rel)
    return {
        "source": "Loghub Android_2k.log", "url": URL, "lines": len(text.splitlines()), "candidates": total, "examined": n, "distinct_messages": len(shapes),
        "threshold": thr, "kept": sum(x >= thr for x in rel), "rejected": sum(x < thr for x in rel),
        "max_relevance": round(rel[-1], 4) if n else None, "median_relevance": round(rel[n // 2], 4) if n else None,
        "confidence_at_least_half": sum(c >= 0.5 for c in conf),
        "in_scope_candidates": sum(len(v) for t, v in by.items() if IN_SCOPE.search(t)),
        "in_scope_kept": sum(x >= thr for t, v in by.items() if IN_SCOPE.search(t) for x, _ in v),
        "out_of_scope_kept": sum(x >= thr for t, v in by.items() if not IN_SCOPE.search(t) for x, _ in v),
        "kept_events": dict(kept_events.most_common(12)), "examples_kept": examples,
        "components": [{"component": t, "in_scope": bool(IN_SCOPE.search(t)), "lines": len(v), "kept": sum(x >= thr for x, _ in v), "max_relevance": round(max(x for x, _ in v), 4)}
                       for t, v in sorted(by.items(), key=lambda kv: -len(kv[1]))[:40]],
    }


def main():
    out = analyse(fetch(), NumpyModel.load(ROOT / "web" / "model.json"))
    con = db.connect()
    db.start_run(con, "real-android", "pipeline", {"source": out["source"], "url": URL, "lines": out["lines"]},
                 "Whole-log mode on a real Android framework log (Loghub sample). No line of this log was used for training or for fitting the gate.")
    db.update_metrics(con, "real-android", out)
    print(f"{out['lines']} lines, {out['candidates']} at warning level or worse ({out['distinct_messages']} distinct messages, "
          f"{len(out['components'])} components, {out['in_scope_candidates']} from components in scope)")
    print(f"kept by the gate: {out['kept']}; set aside: {out['rejected']}; highest relevance {out['max_relevance']} against a threshold of {out['threshold']:.2f}")
    for c in out["components"]:
        print(f"  {c['component']:28s} {c['lines']:4d} lines, {c['kept']} kept, highest relevance {c['max_relevance']}")


if __name__ == "__main__":
    main()
