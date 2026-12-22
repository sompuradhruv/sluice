"""Export the trained model, adapters and evaluation data for the browser build.

    python -m sluice.export

Weights: matrices as int8 (symmetric, per tensor), vectors as float32, base64
inside JSON so the file is plain text.  Adapters ship as their low-rank
factors only and are merged client-side.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np
import torch

from . import db
from .decode import extract
from .evaluate import quantize_int8
from .model import load
from .schema import KEYS, SCHEMAS, FIELD_DOC
from .service import ADAPTERS
from .tokenizer import CHARS, PRE_PATTERN, SPECIALS, Tokenizer

ROOT = Path(__file__).resolve().parent.parent
ART, WEB = ROOT / "artifacts", ROOT / "web"


def _b64(a: np.ndarray) -> str:
    return base64.b64encode(a.tobytes()).decode()


def _gate(name: str):
    """The fitted relevance gate for the base model or an adapter, if gate.py has been run."""
    p = ART / "gate.json"
    return json.loads(p.read_text()).get(name, {}).get("gate") if p.exists() else None


def export_model(model, tok: Tokenizer, path: Path, meta: dict) -> int:
    tensors = {}
    for name, p in model.state_dict().items():
        a = p.detach().numpy()
        if a.ndim >= 2:
            scale = float(np.abs(a).max() / 127.0)
            q = np.clip(np.round(a / scale), -127, 127).astype(np.int8)
            tensors[name] = {"shape": list(a.shape), "dtype": "int8", "scale": scale, "data": _b64(q)}
        else:
            tensors[name] = {"shape": list(a.shape), "dtype": "f32", "data": _b64(a.astype("<f4"))}
    doc = {
        "format": "sluice-model-v1",
        "meta": meta,
        "config": model.c.to_json(),
        "tokenizer": {"specials": SPECIALS, "keys": KEYS, "chars": CHARS, "merges": [list(m) for m in tok.merges], "pre_pattern": PRE_PATTERN},
        "schema": SCHEMAS["base"].to_json(),
        "field_doc": FIELD_DOC,
        "gate": _gate("base"),
        "tensors": tensors,
    }
    path.write_text(json.dumps(doc))
    return path.stat().st_size


def export_adapter(run_id: str, name: str, path: Path, metrics: dict) -> int:
    ck = torch.load(ART / "adapters" / f"{run_id}.pt", map_location="cpu")
    layers = {}
    for lname, s in ck["state"].items():
        A, B = s["A"].numpy().astype("<f4"), s["B"].numpy().astype("<f4")
        layers[lname] = {"scale": float(s["scale"]), "shapeA": list(A.shape), "shapeB": list(B.shape), "A": _b64(A), "B": _b64(B)}
    doc = {"format": "sluice-adapter-v1", "name": name, "run_id": run_id, "meta": {**ck["config"], "metrics": metrics},
           "schema": SCHEMAS["audio"].to_json(), "gate": _gate(name), "layers": layers}
    path.write_text(json.dumps(doc))
    return path.stat().st_size


# First training iteration, recorded from its run log.  That run used dataset v0 (templates only, at most one
# distractor line, no token dropout), which was replaced, so only its headline metrics survive.
ITERATION1 = {
    "test_id": {"n": 900, "exact": 0.9867, "micro_f1": 0.9978},
    "test_ood": {"n": 900, "exact": 0.1878, "micro_f1": 0.7426, "evt_f1": 0.3933},
    "test_noisy": {"n": 900, "exact": 0.7189, "micro_f1": 0.9376},
}
# Second iteration (fragment-composed data), recorded the same way before dataset v2 replaced v1.
ITERATION2 = {
    "test_id": {"n": 900, "exact": 0.9878, "micro_f1": 0.9982},
    "test_ood": {"n": 900, "exact": 0.3378, "micro_f1": 0.8132, "evt_f1": 0.5089},
    "test_fresh": {"n": 900, "exact": 0.5600, "micro_f1": 0.8830, "evt_f1": 0.8333, "comp_f1": 0.7122, "comp_acc_seen_names": 0.9967, "comp_acc_held_out_names": 0.1318},
    "test_noisy": {"n": 900, "exact": 0.8856, "micro_f1": 0.9815},
    "baseline": {"test_id": 0.8889, "test_ood": 0.3522, "test_fresh": 0.8111, "test_noisy": 0.8478},
}
STOP = set("the for and with from after into while that this was not has have its are out too can could would any all per via been "
           "than then when were will but did does got last over under still every each new one may".split())


def risk_coverage(con, run_id: str, split: str, steps: int = 19) -> list[dict]:
    """Accuracy among the most confident fraction of predictions, for fractions 10%..100%."""
    rows = con.execute("SELECT p.conf, p.exact FROM predictions p JOIN samples s ON s.id=p.sample_id WHERE p.run_id=? AND s.split=? ORDER BY p.conf DESC", (run_id, split)).fetchall()
    out = []
    for i in range(steps):
        c = 0.1 + 0.05 * i
        k = max(1, round(c * len(rows)))
        out.append({"coverage": round(c, 2), "accuracy": round(sum(r[1] for r in rows[:k]) / k, 4), "threshold": round(rows[k - 1][0], 4)})
    return out


def ood_template_overlap(con, run_id: str = "base") -> list[dict]:
    """Per held-out template (both sets): event accuracy vs share of its content words seen in training for that event."""
    import re
    from . import datagen as dg
    words = lambda t: {w for w in re.findall(r"[a-z]{3,}", re.sub(r"\{\w+\}", " ", t).lower()) if w not in STOP}
    out = []
    for evt, spec in dg.E.items():
        if spec["sub"] == "audio":
            continue
        seen = set().union(*(words(t) for t in spec["train"] + dg.CUES[evt]))
        for pool, split in (("ood", "test_ood"), ("fresh", "test_fresh"), ("final", "test_final")):
            for i, t in enumerate(spec.get(pool, [])):
                w = words(t)
                r = con.execute("SELECT COUNT(*), AVG(json_extract(p.pred,'$.evt') = s.event), AVG(p.exact) FROM predictions p JOIN samples s ON s.id=p.sample_id "
                                "WHERE p.run_id=? AND s.split=? AND s.template=?", (run_id, split, f"{evt}/{pool}{i}")).fetchone()
                if r[0]:
                    out.append({"template": f"{evt}/{pool}{i}", "set": split, "text": t, "overlap": round(len(w & seen) / max(1, len(w)), 3),
                                "n": r[0], "evt_acc": round(r[1], 3), "exact": round(r[2], 3)})
    return out


def headline_stats(con, splits=("test_id", "test_final", "test_fresh", "test_ood", "test_noisy")) -> dict:
    """95% bootstrap intervals for exact match, and a paired test of Sluice against the baseline, per test set."""
    from .stats import bootstrap_ci, compare
    out = {}
    for sp in splits:
        rows = con.execute("SELECT a.exact, b.exact FROM predictions a JOIN predictions b ON b.sample_id = a.sample_id AND b.run_id = 'baseline' "
                           "JOIN samples s ON s.id = a.sample_id WHERE a.run_id = 'base' AND s.split = ? ORDER BY a.sample_id", (sp,)).fetchall()
        if not rows:
            continue
        a, b = [r[0] for r in rows], [r[1] for r in rows]
        ma, la, ha = bootstrap_ci(a)
        mb, lb, hb = bootstrap_ci(b)
        out[sp] = {"n": len(a), "base": [round(ma, 4), round(la, 4), round(ha, 4)], "baseline": [round(mb, 4), round(lb, 4), round(hb, 4)], "vs_baseline": compare(a, b)}
    return out


def seed_summary(con) -> dict:
    """Mean and range over seeds for the fine-tuning configurations that were run more than once."""
    groups = {}
    for run_id, cfg, met in con.execute("SELECT run_id, config, metrics FROM runs WHERE kind IN ('lora', 'full_ft')"):
        cfg, met = json.loads(cfg), json.loads(met)
        if "audio_test_id" not in met:
            continue
        base = run_id.rsplit("-s", 1)[0] if run_id.rsplit("-s", 1)[-1].isdigit() else run_id
        groups.setdefault(base, []).append({"seed": cfg["seed"], "audio": met["audio_test_id"]["exact"], "audio_ood": met["audio_test_ood"]["exact"], "original": met["test_id"]["exact"]})
    out = {}
    for base, runs in groups.items():
        if len(runs) > 1:
            out[base] = {"n": len(runs), **{k: {"mean": round(sum(r[k] for r in runs) / len(runs), 4), "min": min(r[k] for r in runs), "max": max(r[k] for r in runs)}
                                          for k in ("audio", "audio_ood", "original")}}
    return out


MINING_SEEDS, MINING_LINES = (20, 21, 22, 23, 24), 400


def mining_eval(seeds=MINING_SEEDS, n_lines: int = MINING_LINES) -> dict:
    """End-to-end log mining on generated log files: held-out incident templates among chatter and held-out unrelated errors."""
    from . import datagen
    from .mine import mine, score
    from .runtime_np import NumpyModel
    m = NumpyModel.load(WEB / "model.json")
    one = lambda line: (lambda r: {"record": r["record"], "confidence": r["conf"], "relevance": r["relevance"]})(m.extract(line))
    tot = {"lines": 0, "candidates": 0, "labelled": 0, "reported": 0, "true_positives": 0, "exact": 0}
    for seed in seeds:
        text, truth = datagen.Generator(seed).log_file(n_lines)
        res = mine(one, text, m.gate["threshold"] if m.gate else None)
        sc = score(res, truth)
        tot["lines"] += res["lines"]; tot["candidates"] += res["candidates"]
        for k in ("labelled", "reported", "true_positives"):
            tot[k] += sc[k]
        tot["exact"] += round(sc["exact_on_found"] * sc["true_positives"])
    return {**tot, "files": len(seeds), "precision": round(tot["true_positives"] / max(1, tot["reported"]), 4), "recall": round(tot["true_positives"] / max(1, tot["labelled"]), 4),
            "exact_on_found": round(tot["exact"] / max(1, tot["true_positives"]), 4), "end_to_end": round(tot["exact"] / max(1, tot["labelled"]), 4)}


def jsonl_array(rows: list[dict], path: Path) -> None:
    """One JSON array, one record per line (diff-friendly, streamable)."""
    path.write_text("[\n" + ",\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n]\n")


def table_array(rows: list, path: Path) -> None:
    """Compact table: one JSON array whose first line is the column names and every other line one row."""
    cols = list(rows[0].keys())
    lines = [json.dumps(cols)] + [json.dumps([r[c] for c in cols], separators=(",", ":")) for r in rows]
    path.write_text("[\n" + ",\n".join(lines) + "\n]\n")


def main(train_sample: int = 1000, pred_runs=("base", "baseline", "base-unconstrained", "nocopy", "nocopy-unconstrained", ADAPTERS["audio"][0])):
    tok = Tokenizer.load(ART / "tokenizer.json")
    con = db.connect()
    (WEB / "data").mkdir(parents=True, exist_ok=True)
    model = load(str(ART / "base.pt"))
    base_run = con.execute("SELECT * FROM runs WHERE run_id='base'").fetchone()
    size = export_model(model, tok, WEB / "model.json", {"run_id": "base", "created_at": base_run["created_at"]})
    print(f"model.json {size / 1e6:.2f} MB")

    audio_run = ADAPTERS["audio"][0]  # the adapter the site and the API ship, chosen from the sweep
    if (ART / "adapters" / f"{audio_run}.pt").exists():
        m = json.loads(con.execute("SELECT metrics FROM runs WHERE run_id=?", (audio_run,)).fetchone()[0])
        print(f"adapter audio ({audio_run}): {export_adapter(audio_run, 'audio', WEB / 'adapter-audio.json', m) / 1e3:.1f} kB")

    # ---- log-file mode: an end-to-end score (stored as a run) and a sample log with ground truth for the site
    if _gate("base"):
        from . import datagen
        db.start_run(con, "mine", "pipeline", {"files": 5, "lines_per_file": 400, "incident_templates": "final (held out)", "unrelated_templates": "held out"},
                     "Whole-log mining on generated logcat files: candidate lines -> record -> relevance gate.")
        db.update_metrics(con, "mine", mining_eval())
        # the site's sample is the first of the evaluation logs scored above (same seed, same length), not a hand-picked one
        text, truth = datagen.Generator(MINING_SEEDS[0]).log_file(MINING_LINES)
        (WEB / "data" / "sample_log.json").write_text(json.dumps({"name": "sample_device.log", "text": text, "truth": truth}))

    # ---- database tables as JSON, for the in-browser SQLite
    cols = "id,split,subsystem,event,format,template,is_ood,is_noisy,distractors,n_tokens,text,label,dataset_version"
    keep = con.execute(f"SELECT {cols} FROM samples WHERE split LIKE '%test%' OR id IN (SELECT id FROM samples WHERE split='train' ORDER BY id LIMIT ?)", (train_sample,)).fetchall()
    table_array(keep, WEB / "data" / "samples.json")
    base_cfg = json.loads(base_run["config"])
    db.ensure_run(con, "base-iter1", "base", {**{k: base_cfg[k] for k in ("d", "heads", "enc_layers", "dec_layers", "ff", "vocab", "lr", "bs")}, "steps": 4000, "dataset": "v0"},
                  "First iteration: template-only training data, at most one distractor line, no token dropout. Dataset v0 was replaced, so there are no per-sample predictions for this run.")
    db.update_metrics(con, "base-iter1", ITERATION1)
    db.ensure_run(con, "base-iter2", "base", {**{k: base_cfg[k] for k in ("d", "heads", "enc_layers", "dec_layers", "ff", "vocab", "lr", "bs")}, "steps": 5000, "dataset": "v1"},
                  "Second iteration: fragment-composed training data, 0-4 distractor lines, token dropout 0.1; component and device names still from fixed lists. "
                  "Dataset v1 was replaced, so there are no per-sample predictions for this run.")
    db.update_metrics(con, "base-iter2", ITERATION2)
    runs = [dict(r) for r in con.execute("SELECT * FROM runs ORDER BY created_at")]
    jsonl_array(runs, WEB / "data" / "runs.json")
    qs = ",".join("?" * len(pred_runs))
    preds = con.execute(f"SELECT run_id,sample_id,pred,exact,valid,hallucinated,ROUND(conf,4) conf FROM predictions WHERE run_id IN ({qs}) AND sample_id IN (SELECT id FROM samples WHERE split LIKE '%test%')", pred_runs).fetchall()
    table_array(preds, WEB / "data" / "predictions.json")
    log = con.execute("SELECT run_id,step,ROUND(loss,4) loss,val_exact,ROUND(elapsed_s,1) elapsed_s FROM train_log WHERE run_id IN ('base','nocopy','lora-ff-r8','full-ft') AND (val_exact IS NOT NULL OR step % 100 = 0)").fetchall()
    jsonl_array([dict(r) for r in log], WEB / "data" / "train_log.json")
    # metrics for every run and split, precomputed from the views so the page can draw before SQLite loads
    from .runtime_np import NumpyModel as _NM
    _m, _lat = _NM.load(WEB / "model.json"), []
    _texts = [r["text"] for r in con.execute("SELECT text FROM samples WHERE split='test_final' ORDER BY id LIMIT 100")]
    _m.extract(_texts[0])
    for t in _texts:
        _lat.append(_m.extract(t)["latency_ms"])
    _lat.sort()
    summary = {
        "numpy_latency_ms": {"p50": round(_lat[len(_lat) // 2], 1), "p95": round(_lat[int(len(_lat) * 0.95)], 1), "n": len(_lat)},
        "split_metrics": [dict(r) for r in con.execute("SELECT * FROM run_split_metrics")],
        "micro_f1": [dict(r) for r in con.execute("SELECT run_id,split,f1 FROM micro_f1")],
        "field_f1": [dict(r) for r in con.execute("SELECT * FROM field_f1 WHERE run_id IN ('base', 'baseline')")],
        "counts": {r[0]: r[1] for r in con.execute("SELECT split, COUNT(*) FROM samples GROUP BY split")},
        "train_rows_in_web_db": train_sample,
        "risk_coverage": {sp: risk_coverage(con, "base", sp) for sp in ("test_id", "test_final", "test_fresh", "test_ood", "test_noisy")},
        "ood_templates": ood_template_overlap(con),
        "iteration1": ITERATION1,
        "iteration2": ITERATION2,
        "shipped_adapter": ADAPTERS["audio"][0],
        "stats": headline_stats(con),
        "gate": json.loads(con.execute("SELECT metrics FROM runs WHERE run_id='gate'").fetchone()[0]) if con.execute("SELECT 1 FROM runs WHERE run_id='gate'").fetchone() else None,
        "mining": json.loads(con.execute("SELECT metrics FROM runs WHERE run_id='mine'").fetchone()[0]) if con.execute("SELECT 1 FROM runs WHERE run_id='mine'").fetchone() else None,
        "seeds": seed_summary(con),
        "comp_by_name": [dict(r) for r in con.execute(
            "SELECT s.split, json_extract(s.label,'$.comp') IN (%s) AS held_out_name, COUNT(*) AS n, ROUND(AVG(json_extract(p.pred,'$.comp') = json_extract(s.label,'$.comp')), 4) AS comp_acc "
            "FROM predictions p JOIN samples s ON s.id = p.sample_id WHERE p.run_id='base' AND s.split IN ('test_final','test_fresh','test_ood') GROUP BY 1, 2"
            % ",".join("'%s'" % t for t in sorted(__import__("sluice.datagen", fromlist=["x"]).HELD_OUT_TAGS)))],
    }
    (WEB / "data" / "summary.json").write_text(json.dumps(summary))
    (WEB / "data" / "schema.json").write_text(json.dumps({"sql": db.SCHEMA_PATH.read_text()}))

    # ---- demo examples: held-out phrasing only, so the demo shows generalisation rather than recall
    ex = []
    for split, k in (("test_final", 9), ("test_ood", 3), ("test_noisy", 3), ("audio_test_ood", 4)):
        seen = set()
        for r in con.execute("SELECT id,text,label,subsystem,event,format FROM samples WHERE split=? ORDER BY id", (split,)):
            if (r["subsystem"], r["format"]) in seen and len(seen) < 12:
                continue
            seen.add((r["subsystem"], r["format"]))
            ex.append({"id": r["id"], "split": split, "text": r["text"], "label": json.loads(r["label"]), "subsystem": r["subsystem"], "format": r["format"]})
            if sum(e["split"] == split for e in ex) >= k:
                break
    (WEB / "data" / "examples.json").write_text(json.dumps(ex, indent=1))

    # ---- parity fixtures: what PyTorch emits with the exact weights the browser gets
    q = load(str(ART / "base.pt"))
    quantize_int8(q)
    rows = con.execute("SELECT text FROM samples WHERE split IN ('test_id','test_final','test_ood','test_fresh','test_noisy') ORDER BY id").fetchall()[::11]
    texts = [r["text"] for r in rows]
    fx = {"base": [], "base_unconstrained": []}
    for key, constrained in (("base", True), ("base_unconstrained", False)):
        for t, r in zip(texts, extract(q, tok, texts, SCHEMAS["base"], constrained)):
            fx[key].append({"text": t, "ids": r.ids, "src": tok.encode(t, q.c.max_src)[0]})
    if (ART / "adapters" / f"{audio_run}.pt").exists():
        from .model import apply_lora_state
        ck = torch.load(ART / "adapters" / f"{audio_run}.pt", map_location="cpu")
        apply_lora_state(q, ck["state"])  # int8 base + float adapter, as in the browser
        rows = con.execute("SELECT text FROM samples WHERE split IN ('audio_test_id','audio_test_ood') ORDER BY id").fetchall()[::4]
        at = [r["text"] for r in rows]
        fx["audio"] = [{"text": t, "ids": r.ids, "src": tok.encode(t, q.c.max_src)[0]} for t, r in zip(at, extract(q, tok, at, SCHEMAS["audio"], True))]
    # the relevance score and the candidate-line scan, as the NumPy runtime computes them
    from .mine import candidates
    from .runtime_np import NumpyModel
    npm = NumpyModel.load(WEB / "model.json")
    if npm.gate:
        for c in fx["base"]:
            c["rel"] = round(float(npm.extract(c["text"])["relevance"]), 5)
    sample = WEB / "data" / "sample_log.json"
    if sample.exists():
        head = "\n".join(json.loads(sample.read_text())["text"].splitlines()[:150])
        fx["log"] = {"text": head, "lines": [n for n, _ in candidates(head)]}
    (ROOT / "tests" / "parity_fixtures.json").write_text(json.dumps(fx))
    print({k: len(v) for k, v in fx.items()}, "parity fixtures")
    for f in sorted((WEB / "data").iterdir()):
        print(f"  {f.name:20s} {f.stat().st_size / 1e3:8.1f} kB")


if __name__ == "__main__":
    main()
