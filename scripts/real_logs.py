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

import argparse
import collections
import json
import random
import re
import sys
import urllib.request
import zlib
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


# ---- samples of the full log (the same code as notebooks/followup.ipynb) ---------------------------------------------
MEDIA = re.compile(r"camera|cam\d|codec|omx|stagefright|media|video|venc|vdec|jpeg|audio|surfaceflinger|hwcomposer|hwc|display|gralloc|dsi|mdss|vsync", re.I)
FULL_URL = "https://zenodo.org/records/8196385/files/Android_v1.zip?download=1"
component = lambda line: ((TAG.match(line) or [None, ""])[1] or "?")
shape = lambda line: re.sub(r"[0-9a-fx]{4,}|\d+", "N", line.split(": ", 1)[-1])[:120]    # the message with its numbers blanked
held = lambda comp: zlib.crc32(comp.encode()) % 2 == 1                                 # second group of components: never used for fitting


def real_log_samples(text, fit_max=5000, test_n=8000, media_max=2000, seed=0):
    lines_total = text.count("\n") + 1
    cand = candidates(text)                                       # (line number, line)
    half = lines_total // 2
    by_comp = collections.Counter(component(l) for _, l in cand)
    # 1. for fitting: first half of the log, first group of components, one example per distinct message
    seen = {}
    for n, l in cand:
        c = component(l)
        if n <= half and not held(c):
            key = (c, shape(l))
            if key in seen:
                seen[key][2] += 1
            else:
                seen[key] = [n, l[:400], 1]
    fit = sorted(seen.items(), key=lambda kv: kv[1][0])
    if len(fit) > fit_max:
        fit = sorted(random.Random(seed).sample(fit, fit_max), key=lambda kv: kv[1][0])
    # 2. for testing: second half of the log, every component, evenly spaced, at the frequency the log has them
    later = [(n, l) for n, l in cand if n > half]
    if len(later) > test_n:
        later = [later[int(i * len(later) / test_n)] for i in range(test_n)]
    # 3. for labelling by hand: lines whose component sounds like camera, codec, display or audio, whole log
    media = {}
    for n, l in cand:
        c = component(l)
        if MEDIA.search(c):
            key = (c, shape(l))
            if key in media:
                media[key][2] += 1
            else:
                media[key] = [n, l[:400], 1]
    media = sorted(media.items(), key=lambda kv: -kv[1][2])[:media_max]
    row = lambda key, v: {"n": v[0], "c": key[0], "t": v[1], "count": v[2]}
    return {
        "lines": lines_total, "candidates": len(cand), "half": half, "components": len(by_comp),
        "distinct_messages_fit_pool": len(seen),
        "fit": [row(k, v) for k, v in fit],
        "test": [{"n": n, "c": component(l), "held": int(held(component(l))), "t": l[:400]} for n, l in later],
        "media": [row(k, v) for k, v in media],
        "top_components": [{"c": c, "lines": k, "held": int(held(c)), "media": bool(MEDIA.search(c))} for c, k in by_comp.most_common(60)],
    }


def full_samples(dest: Path) -> dict:
    """Download Loghub's full Android log (1.5 million lines) and write the samples the gate and scripts/real_media.py read."""
    import shutil
    import urllib.request
    import zipfile
    zpath = dest.parent / "Android_v1.zip"
    if not zpath.exists():
        request = urllib.request.Request(FULL_URL, headers={"User-Agent": "Mozilla/5.0 (compatible; sluice)"})
        with urllib.request.urlopen(request, timeout=300) as response, open(zpath, "wb") as f:
            shutil.copyfileobj(response, f)
    z = zipfile.ZipFile(zpath)
    name = max(z.namelist(), key=lambda n: z.getinfo(n).file_size)
    out = real_log_samples(z.read(name).decode("utf-8", "replace"))
    out["source"], out["url"] = f"Loghub Android_v1 ({name})", "https://github.com/logpai/loghub"
    dest.write_text(json.dumps(out))
    return out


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
    ap = argparse.ArgumentParser(description="Real Android logs from the Loghub collection.")
    ap.add_argument("--full", action="store_true", help="download the full 1.5-million-line log and write artifacts/external/real_samples.json "
                                                        "(lines for refitting the gate, later lines for testing it, and the multimedia components' messages)")
    args = ap.parse_args()
    if args.full:
        dest = ROOT / "artifacts" / "external" / "real_samples.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        s = full_samples(dest)
        print(f"{s['lines']:,} lines, {s['candidates']:,} at warning level or worse; wrote {len(s['fit']):,} fitting, {len(s['test']):,} test and {len(s['media']):,} multimedia messages to {dest}")
        return
    model = NumpyModel.load(ROOT / "web" / "model.json")
    first = ROOT / "artifacts" / "gate_v1.json"
    if first.exists():   # this test belongs to the first gate, fitted on generated lines only; the shipped gate has since seen real lines of this log
        model.gate = json.loads(first.read_text())["base"]["gate"]
    out = analyse(fetch(), model)
    con = db.connect()
    db.start_run(con, "real-android", "pipeline", {"source": out["source"], "url": URL, "lines": out["lines"], "gate": "the first gate, fitted on generated lines only"},
                 "Whole-log mode on a real Android framework log (Loghub sample), with the first relevance gate. At that point no real line had been used for training or for fitting the gate.")
    db.update_metrics(con, "real-android", out)
    print(f"{out['lines']} lines, {out['candidates']} at warning level or worse ({out['distinct_messages']} distinct messages, "
          f"{len(out['components'])} components, {out['in_scope_candidates']} from components in scope)")
    print(f"kept by the gate: {out['kept']}; set aside: {out['rejected']}; highest relevance {out['max_relevance']} against a threshold of {out['threshold']:.2f}")
    for c in out["components"]:
        print(f"  {c['component']:28s} {c['lines']:4d} lines, {c['kept']} kept, highest relevance {c['max_relevance']}")


if __name__ == "__main__":
    main()
