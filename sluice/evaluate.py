"""Evaluation: run a model over splits, store per-sample predictions, derive metrics by SQL.

    python -m sluice.evaluate            # evaluates the base model and its ablations
"""
from __future__ import annotations

import json
import statistics as st
import time
from pathlib import Path

import torch

from . import db
from .constrain import Grammar
from .decode import extract
from .model import load
from .schema import SCHEMAS, Schema, ordered, validate
from .tokenizer import Tokenizer

ART = Path(__file__).resolve().parent.parent / "artifacts"
BASE_TESTS = ["val", "test_id", "test_final", "test_fresh", "test_ood", "test_noisy"]
AUDIO_TESTS = ["audio_test_id", "audio_test_ood"]


def score(pred: dict, gold: dict, text: str, schema: Schema) -> tuple[int, int, int]:
    """(exact, valid, hallucinated) for one prediction."""
    problems = validate(pred, schema, source=text)
    hallucinated = any("does not occur" in p for p in problems)
    valid = not [p for p in problems if "does not occur" not in p]
    return int(pred == gold), int(valid), int(hallucinated)


def write_predictions(con, run_id, rows, preds, schema, confs=None, lat=None) -> None:
    out = []
    for i, (r, p) in enumerate(zip(rows, preds)):
        e, v, h = score(p, json.loads(r["label"]), r["text"], schema)
        out.append((r["id"], json.dumps(ordered(p)), e, v, h, None if confs is None else confs[i], None if lat is None else lat[i]))
    db.insert_predictions(con, run_id, out)


def summarize(con, run_id: str) -> dict:
    """Read the metric views back into a dict (and store it on the run)."""
    m = {}
    for r in con.execute("SELECT * FROM run_split_metrics WHERE run_id=?", (run_id,)):
        m[r["split"]] = {"n": r["n"], "exact": r["exact_match"], "valid": r["valid_rate"], "halluc": r["hallucination_rate"]}
    for r in con.execute("SELECT split, f1 FROM micro_f1 WHERE run_id=?", (run_id,)):
        m[r["split"]]["micro_f1"] = r["f1"]
    db.update_metrics(con, run_id, m)
    return m


def evaluate_model(model, tok, con, run_id: str, splits: list[str], schema: Schema, constrained: bool = True) -> dict:
    g = Grammar(tok, schema)
    for sp in splits:
        rows = db.load_split(con, sp)
        res = extract(model, tok, [r["text"] for r in rows], schema, constrained, grammar=g)
        write_predictions(con, run_id, rows, [x.record for x in res], schema, [x.conf for x in res], [x.latency_ms for x in res])
    return summarize(con, run_id)


def single_latency(model, tok, con, schema, n: int = 200) -> dict:
    """Latency of one request at batch size 1 on this CPU (ms)."""
    rows = db.load_split(con, "test_id")[:n]
    g = Grammar(tok, schema)
    ts = []
    for r in rows:
        t0 = time.perf_counter()
        extract(model, tok, [r["text"]], schema, True, grammar=g)
        ts.append((time.perf_counter() - t0) * 1000)
    ts.sort()
    return {"p50": round(st.median(ts), 1), "p95": round(ts[int(0.95 * len(ts))], 1), "n": n, "threads": torch.get_num_threads()}


def quantize_int8(model) -> int:
    """Round every weight matrix to int8 in place (symmetric, per tensor).  Returns payload bytes.

    This is exactly what the browser build ships: int8 matrices, float32 vectors.
    """
    n_bytes = 0
    for name, p in model.state_dict().items():
        if p.dim() >= 2:
            scale = p.abs().max() / 127.0
            p.copy_(torch.clamp((p / scale).round(), -127, 127) * scale)
            n_bytes += p.numel()
        else:
            n_bytes += p.numel() * 4
    return n_bytes


def main():
    torch.set_num_threads(2)
    tok = Tokenizer.load(ART / "tokenizer.json")
    con = db.connect()
    base_cfg = json.loads(con.execute("SELECT config FROM runs WHERE run_id='base'").fetchone()[0])
    model = load(str(ART / "base.pt"))
    S, A = SCHEMAS["base"], SCHEMAS["audio"]

    print("base (constrained)")
    m = evaluate_model(model, tok, con, "base", BASE_TESTS, S)
    print(json.dumps(m, indent=1))
    db.update_metrics(con, "base", {"latency_single_ms": single_latency(model, tok, con, S)})

    print("base, unconstrained decoding")
    db.start_run(con, "base-unconstrained", "ablation", {**base_cfg, "decoding": "greedy, no constraint", "weights": "base"},
                 "Same weights as base; the schema state machine is switched off.")
    print(json.dumps(evaluate_model(model, tok, con, "base-unconstrained", BASE_TESTS, S, constrained=False), indent=1))

    print("base on audio without an adapter (audio schema available to the decoder)")
    db.start_run(con, "base-on-audio", "ablation", {**base_cfg, "weights": "base", "schema": "audio"},
                 "Base weights on the unseen audio subsystem. The decoder knows the audio enums; the model was never trained on them.")
    print(json.dumps(evaluate_model(model, tok, con, "base-on-audio", AUDIO_TESTS, A), indent=1))

    print("int8 weights")
    q = load(str(ART / "base.pt"))
    nbytes = quantize_int8(q)
    db.start_run(con, "base-int8", "ablation", {**base_cfg, "weights": "base, matrices rounded to int8", "payload_bytes": nbytes},
                 "What the browser runs: int8 matrices (symmetric, per tensor), float32 vectors.")
    print(json.dumps(evaluate_model(q, tok, con, "base-int8", BASE_TESTS, S), indent=1))
    fp32 = sum(p.numel() for p in model.state_dict().values()) * 4
    db.update_metrics(con, "base-int8", {"bytes_int8": nbytes, "bytes_fp32": fp32})

    nc = ART / "nocopy.pt"
    if nc.exists():
        ncm = load(str(nc))
        cfg = json.loads(con.execute("SELECT config FROM runs WHERE run_id='nocopy'").fetchone()[0])
        print("no copy head (constrained)")
        print(json.dumps(evaluate_model(ncm, tok, con, "nocopy", BASE_TESTS, S), indent=1))
        db.start_run(con, "nocopy-unconstrained", "ablation", {**cfg, "decoding": "greedy, no constraint", "weights": "nocopy"},
                     "No copy head and no constraint: a plain seq2seq transformer.")
        print(json.dumps(evaluate_model(ncm, tok, con, "nocopy-unconstrained", BASE_TESTS, S, constrained=False), indent=1))


if __name__ == "__main__":
    main()
