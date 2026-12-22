"""Onboarding a new subsystem: LoRA adapters vs full fine-tuning, with a sweep.

Scenario: the base model knows camera, codec and display.  The audio team
arrives with 800 labelled incidents and six new event types.  Questions:

* how small can the update be (rank, which projections) before accuracy drops?
* how sensitive is it to the learning rate?
* how many labelled examples does the new team need to provide?
* what happens to the original three subsystems (forgetting), with and
  without replaying base data during adaptation?

    python -m sluice.finetune --sweep
    python -m sluice.finetune --method lora --r 8 --targets attn_ff --lr 5e-3 --run my-adapter
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

import torch

from . import db
from .evaluate import AUDIO_TESTS, evaluate_model
from .model import TARGET_SETS, add_lora, count_params, load, lora_state, merge_lora, save
from .schema import SCHEMAS
from .tokenizer import Tokenizer
from .train import fit

ART = Path(__file__).resolve().parent.parent / "artifacts"


def run_one(con, tok, run_id, *, method="lora", r=8, alpha=None, targets="attn_ff", lr=5e-3, steps=400, bs=32,
            n_audio=800, replay=True, seed=0, save_weights=False, log=print) -> dict:
    torch.manual_seed(seed)
    schema = SCHEMAS["audio"]
    model = load(str(ART / "base.pt"))
    total = count_params(model)
    if method == "lora":
        alpha = alpha if alpha is not None else 2 * r
        add_lora(model, r, alpha, targets)
    trainable = count_params(model, trainable_only=True)
    audio = db.load_split(con, "audio_train")[:n_audio]
    rows = list(audio)
    if replay:  # mix in as many base examples as there are new ones
        base = db.load_split(con, "train")
        rows += random.Random(seed).sample(base, len(audio))
    val = db.load_split(con, "audio_val") + db.load_split(con, "val")[:150]
    random.Random(1).shuffle(val)
    config = {"method": method, "r": r if method == "lora" else None, "alpha": alpha if method == "lora" else None,
              "targets": targets if method == "lora" else "all weights", "lr": lr, "steps": steps, "bs": bs,
              "n_audio": len(audio), "replay": replay, "seed": seed, "trainable_params": trainable, "total_params": total,
              "update_bytes_fp32": trainable * 4}
    db.start_run(con, run_id, "lora" if method == "lora" else "full_ft", config)
    t0 = time.time()
    best, _ = fit(model, tok, rows, val, schema, steps=steps, lr=lr, bs=bs, warmup=40, eval_every=200, eval_n=300,
                  seed=seed, run_id=run_id, con=con, log=lambda s: None)
    secs = time.time() - t0
    if save_weights:
        (ART / "adapters").mkdir(exist_ok=True)
        if method == "lora":
            torch.save({"config": config, "state": lora_state(model)}, ART / "adapters" / f"{run_id}.pt")
    if method == "lora":
        merge_lora(model)
    if save_weights and method != "lora":
        save(model, str(ART / f"{run_id}.pt"))
    m = evaluate_model(model, tok, con, run_id, AUDIO_TESTS + ["test_id"], schema)
    db.update_metrics(con, run_id, {"best_val_exact": best, "train_seconds": round(secs, 1)})
    log(f"{run_id:28s} trainable={trainable:8,d} audio_id={m['audio_test_id']['exact']:.3f} audio_ood={m['audio_test_ood']['exact']:.3f} "
        f"base_id={m['test_id']['exact']:.3f} {secs:5.0f}s")
    return m


def sweep(con, tok, shard: int = 0, shards: int = 1):
    """Run the study.  Finished runs are skipped, so it can be resumed or split across processes (--shard k/n)."""
    runs = []
    # 1. rank, on the two extremes of where adapters go
    for r in (1, 2, 4, 8, 16):
        runs.append((f"lora-ff-r{r}", dict(r=r, targets="attn_ff")))
    for r in (2, 8, 16):
        runs.append((f"lora-qv-r{r}", dict(r=r, targets="attn_qv")))
    runs.append(("lora-all-r8", dict(r=8, targets="attn_all")))
    # 2. learning-rate sensitivity at the chosen shape
    for lr in (1e-3, 2e-2):
        runs.append((f"lora-ff-r8-lr{lr:g}", dict(r=8, targets="attn_ff", lr=lr)))
    # 3. label budget
    for n in (50, 100, 200, 400):
        runs.append((f"lora-ff-r8-n{n}", dict(r=8, targets="attn_ff", n_audio=n)))
    # 4. full fine-tuning, and both methods without replay (forgetting)
    runs.append(("full-ft", dict(method="full", lr=5e-4)))
    runs.append(("full-ft-noreplay", dict(method="full", lr=5e-4, replay=False)))
    runs.append(("lora-ff-r8-noreplay", dict(r=8, targets="attn_ff", replay=False)))
    # 5. two more seeds for the configurations the conclusions rest on
    for seed in (1, 2):
        for r in (4, 8, 16):
            runs.append((f"lora-ff-r{r}-s{seed}", dict(r=r, targets="attn_ff", seed=seed)))
        runs.append((f"full-ft-s{seed}", dict(method="full", lr=5e-4, seed=seed)))
    runs.sort(key=lambda rk: rk[0] != "lora-ff-r8")  # the adapter the site ships goes first
    for i, (run_id, kw) in enumerate(runs):
        if i % shards != shard:
            continue
        row = con.execute("SELECT metrics FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row and "audio_test_id" in json.loads(row[0]):
            continue
        run_one(con, tok, run_id, save_weights=kw.get("method") != "full", **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--run", default="adapter")
    ap.add_argument("--method", default="lora", choices=["lora", "full"])
    ap.add_argument("--r", type=int, default=8)
    ap.add_argument("--targets", default="attn_ff", choices=list(TARGET_SETS))
    ap.add_argument("--lr", type=float, default=5e-3)
    ap.add_argument("--steps", type=int, default=400)
    ap.add_argument("--n-audio", type=int, default=800)
    ap.add_argument("--no-replay", action="store_true")
    ap.add_argument("--shard", default="0/1", help="k/n: run every n-th configuration starting at k")
    ap.add_argument("--threads", type=int, default=2)
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    tok = Tokenizer.load(ART / "tokenizer.json")
    con = db.connect()
    if a.sweep:
        k, n = map(int, a.shard.split("/"))
        sweep(con, tok, k, n)
    else:
        run_one(con, tok, a.run, method=a.method, r=a.r, targets=a.targets, lr=a.lr, steps=a.steps,
                n_audio=a.n_audio, replay=not a.no_replay, save_weights=True)


if __name__ == "__main__":
    main()
