"""Greedy decoding, batched, with or without the schema constraint."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np
import torch

from .constrain import Grammar, State
from .schema import Schema
from .tokenizer import BOS, EOS, PAD, Tokenizer


@dataclass
class Result:
    record: dict
    ids: list[int]
    conf: float  # product of the model's own probabilities for the emitted tokens
    field_conf: dict = field(default_factory=dict)
    latency_ms: float = 0.0
    overridden: int = 0  # steps where the constraint rejected the model's first choice


def pad_batch(seqs: list[list[int]], value: int = PAD) -> torch.Tensor:
    n = max(len(s) for s in seqs)
    return torch.tensor([s + [value] * (n - len(s)) for s in seqs], dtype=torch.long)


@torch.no_grad()
def extract(model, tok: Tokenizer, texts: list[str], schema: Schema, constrained: bool = True,
            batch_size: int = 128, grammar: Grammar | None = None) -> list[Result]:
    model.eval()
    g = grammar or Grammar(tok, schema)
    c = model.c
    out: list[Result] = []
    for b0 in range(0, len(texts), batch_size):
        chunk = texts[b0:b0 + batch_size]
        t0 = time.perf_counter()
        enc = [tok.encode(t, c.max_src) for t in chunk]
        src = pad_batch([e[0] for e in enc])
        flags = pad_batch([e[1] for e in enc], 0)
        mem, mask = model.encode(src, flags)
        B = len(chunk)
        states = [State(g, e[0]) for e in enc]
        ys = [[BOS] for _ in range(B)]
        logp = [0.0] * B
        probs_per_tok: list[list[float]] = [[] for _ in range(B)]
        overridden = [0] * B
        alive = list(range(B))
        for _ in range(c.max_tgt - 1):
            if not alive:
                break
            idx = torch.tensor(alive)
            p = model.decode(pad_batch([ys[i] for i in alive]), mem[idx], mask[idx], src[idx])[0][:, -1].numpy()
            still = []
            for row, i in enumerate(alive):
                top = int(p[row].argmax())
                if constrained:
                    allowed = states[i].allowed()
                    t = allowed[int(np.argmax(p[row, allowed]))]
                    overridden[i] += int(t != top)
                else:
                    t = top
                pr = float(p[row, t])
                logp[i] += math.log(max(pr, 1e-12))
                probs_per_tok[i].append(pr)
                ys[i].append(t)
                states[i].advance(t) if constrained else None
                if t != EOS:
                    still.append(i)
            alive = still
        dt = (time.perf_counter() - t0) * 1000 / B
        for i in range(B):
            ids = ys[i][1:]
            rec = tok.decode_record(ids)
            fc, key, acc = {}, None, 1.0
            for t, pr in zip(ids, probs_per_tok[i]):
                if t in tok.key_of or t == EOS:
                    if key is not None:
                        fc[key] = round(acc, 4)
                    key, acc = tok.key_of.get(t), pr
                else:
                    acc *= pr
            out.append(Result(rec, ids, math.exp(logp[i]), fc, dt, overridden[i]))
    return out
