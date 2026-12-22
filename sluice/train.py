"""Training loop shared by base training and fine-tuning.

    python -m sluice.train --run base --steps 4000
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

import torch

from . import db
from .decode import extract, pad_batch
from .model import Config, Sluice, count_params, save
from .schema import COPY_FIELDS, SCHEMAS
from .tokenizer import BOS, UNK, Tokenizer

ART = Path(__file__).resolve().parent.parent / "artifacts"


def tensorize(rows, tok: Tokenizer, max_src: int):
    """-> [(src, flags, tgt_in, tgt_out, protected)]; protected marks source tokens inside a gold copy span."""
    data = []
    for r in rows:
        src, flags = tok.encode(r["text"], max_src)
        rec = json.loads(r["label"])
        tgt = tok.encode_record(rec)
        prot = [False] * len(src)
        for k in COPY_FIELDS:
            if k in rec:
                v = tok.encode_value(rec[k])
                for i in range(len(src) - len(v) + 1):
                    if src[i:i + len(v)] == v:
                        prot[i:i + len(v)] = [True] * len(v)
        data.append((src, flags, [BOS] + tgt[:-1], tgt, prot))
    return data


def token_dropout(src, prot, rng: random.Random, p: float):
    """Replace unprotected source tokens with <unk>.  Teaches the model not to lean on any single word."""
    return [UNK if (not q and t > UNK and rng.random() < p) else t for t, q in zip(src, prot)]


def batches(data, bs: int, rng: random.Random, drop: float = 0.0):
    """Endless stream of padded batches, bucketed by source length to cut padding."""
    order = list(range(len(data)))
    while True:
        rng.shuffle(order)
        out = []
        for i in range(0, len(order), bs * 20):
            pool = sorted(order[i:i + bs * 20], key=lambda j: len(data[j][0]))
            out += [pool[k:k + bs] for k in range(0, len(pool) - bs + 1, bs)]
        rng.shuffle(out)
        for b in out:
            chunk = [data[j] for j in b]
            srcs = [token_dropout(c[0], c[4], rng, drop) if drop and rng.random() < 0.7 else c[0] for c in chunk]
            yield (pad_batch(srcs), pad_batch([c[1] for c in chunk], 0),
                   pad_batch([c[2] for c in chunk]), pad_batch([c[3] for c in chunk]))


def exact_match(model, tok, rows, schema, constrained=True) -> float:
    res = extract(model, tok, [r["text"] for r in rows], schema, constrained)
    return sum(p.record == json.loads(r["label"]) for p, r in zip(res, rows)) / len(rows)


def fit(model, tok, train_rows, val_rows, schema, *, steps, lr, bs=64, warmup=200, weight_decay=0.01,
        eval_every=250, eval_n=200, seed=0, run_id=None, con=None, log=print, min_lr_frac=0.1, token_drop=0.15):
    """AdamW, linear warmup, cosine decay.  Returns (best_val_exact, history)."""
    torch.manual_seed(seed)
    rng = random.Random(seed)
    data = tensorize(train_rows, tok, model.c.max_src)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=weight_decay, betas=(0.9, 0.98))
    sched = lambda s: (s + 1) / warmup if s < warmup else min_lr_frac + (1 - min_lr_frac) * 0.5 * (1 + math.cos(math.pi * (s - warmup) / max(1, steps - warmup)))
    it = batches(data, min(bs, len(data)), rng, token_drop)
    t0, run_loss, hist, best, best_state = time.time(), None, [], -1.0, None
    for step in range(1, steps + 1):
        model.train()
        for g in opt.param_groups:
            g["lr"] = lr * sched(step - 1)
        loss = model.loss(*next(it))
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        run_loss = loss.item() if run_loss is None else 0.95 * run_loss + 0.05 * loss.item()
        val = None
        if step % eval_every == 0 or step == steps:
            val = exact_match(model, tok, val_rows[:eval_n], schema)
            if val >= best:
                best = val
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
            log(f"step {step:5d} loss {run_loss:.4f} val_exact {val:.3f} lr {opt.param_groups[0]['lr']:.2e} {time.time() - t0:6.0f}s")
        if step % 25 == 0 or val is not None:
            hist.append({"step": step, "loss": round(run_loss, 5), "val_exact": val, "elapsed_s": round(time.time() - t0, 1)})
            if con is not None and run_id:
                db.log_step(con, run_id, step, run_loss, opt.param_groups[0]["lr"], val, time.time() - t0)
                if val is not None:
                    con.commit()
    if best_state is not None:
        model.load_state_dict(best_state)
    return best, hist


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="base")
    ap.add_argument("--steps", type=int, default=4000)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--bs", type=int, default=64)
    ap.add_argument("--d", type=int, default=128)
    ap.add_argument("--enc", type=int, default=3)
    ap.add_argument("--dec", type=int, default=2)
    ap.add_argument("--ff", type=int, default=512)
    ap.add_argument("--heads", type=int, default=4)
    ap.add_argument("--dropout", type=float, default=0.1)
    ap.add_argument("--no-copy", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--eval-every", type=int, default=250)
    ap.add_argument("--token-drop", type=float, default=0.15)
    ap.add_argument("--bench", type=int, default=0, help="time N steps and exit")
    a = ap.parse_args()

    torch.set_num_threads(2)
    torch.manual_seed(a.seed)
    tok = Tokenizer.load(ART / "tokenizer.json")
    con = db.connect()
    train_rows, val_rows = db.load_split(con, "train"), db.load_split(con, "val")
    cfg = Config(vocab=len(tok), d=a.d, heads=a.heads, enc_layers=a.enc, dec_layers=a.dec, ff=a.ff, dropout=a.dropout, copy=not a.no_copy)
    model = Sluice(cfg)
    print(f"params: {count_params(model):,}")
    if a.bench:
        it = batches(tensorize(train_rows[:2000], tok, cfg.max_src), a.bs, random.Random(0))
        opt = torch.optim.AdamW(model.parameters(), lr=1e-3)
        t0 = time.time()
        for _ in range(a.bench):
            loss = model.loss(*next(it)); opt.zero_grad(); loss.backward(); opt.step()
        print(f"{(time.time() - t0) / a.bench * 1000:.0f} ms/step at bs={a.bs}")
        return
    config = {**cfg.to_json(), "steps": a.steps, "lr": a.lr, "bs": a.bs, "seed": a.seed, "params": count_params(model),
              "train_split": "train", "token_drop": a.token_drop, "optimizer": "AdamW(0.9,0.98) wd=0.01, warmup 200, cosine"}
    db.start_run(con, a.run, "base", config)
    t0 = time.time()
    best, _ = fit(model, tok, train_rows, val_rows, SCHEMAS["base"], steps=a.steps, lr=a.lr, bs=a.bs, seed=a.seed,
                  eval_every=a.eval_every, run_id=a.run, con=con, token_drop=a.token_drop)
    save(model, str(ART / f"{a.run}.pt"))
    db.update_metrics(con, a.run, {"best_val_exact": best, "train_seconds": round(time.time() - t0, 1)})
    print("saved", a.run, "best val exact", best)


if __name__ == "__main__":
    main()
