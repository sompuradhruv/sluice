"""Inference without PyTorch.

The serving path needs none of the training stack: this module runs the exported
model (``web/model.json`` -- the same int8 file the browser loads) with NumPy
only.  A server built on it starts in about a second and fits in well under
100 MB of RAM, which is what makes a free-tier web service viable.

It mirrors ``model.py`` (and ``web/engine.js``) operation for operation and
reuses the pure-Python tokenizer and constraint state machine.
``tests/test_runtime_np.py`` requires token-for-token agreement with PyTorch.
"""
from __future__ import annotations

import base64
import json
import math
import time
from pathlib import Path

import numpy as np

from .constrain import Grammar, State
from .schema import Schema
from .tokenizer import BOS, EOS, Tokenizer

F = np.float32
_GELU_C = F(math.sqrt(2.0 / math.pi))


def _decode(b64: str, dtype: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype=dtype)


def load_tensors(tensors: dict) -> dict[str, np.ndarray]:
    out = {}
    for name, t in tensors.items():
        if t["dtype"] == "int8":
            a = _decode(t["data"], np.int8).astype(F) * F(t["scale"])
        else:
            a = _decode(t["data"], "<f4").astype(F)
        out[name] = a.reshape(t["shape"])
    return out


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max(-1, keepdims=True))
    return e / e.sum(-1, keepdims=True)


class NumpyModel:
    def __init__(self, doc: dict, weights: dict | None = None, schema: Schema | None = None):
        self.doc = doc
        self.c = doc["config"]
        self.W = weights or load_tensors(doc["tensors"])
        self.tok = Tokenizer([tuple(m) for m in doc["tokenizer"]["merges"]])
        self.schema = schema or Schema(doc["schema"]["name"], doc["schema"]["events"])
        self.grammar = Grammar(self.tok, self.schema)
        self.gate = doc.get("gate")

    @classmethod
    def load(cls, path: str | Path) -> "NumpyModel":
        return cls(json.loads(Path(path).read_text()))

    def with_adapter(self, adapter: dict) -> "NumpyModel":
        """Same weights plus a LoRA adapter merged in: W' = W + scale * B A."""
        W = dict(self.W)
        for name, l in adapter["layers"].items():
            A = _decode(l["A"], "<f4").reshape(l["shapeA"])
            B = _decode(l["B"], "<f4").reshape(l["shapeB"])
            W[name + ".weight"] = (self.W[name + ".weight"] + F(l["scale"]) * (B @ A)).astype(F)
        m = NumpyModel(self.doc, W, Schema(adapter["schema"]["name"], adapter["schema"]["events"]))
        m.gate = adapter.get("gate")
        return m

    # ---- layers ----------------------------------------------------------
    def _lin(self, x, name):
        return x @ self.W[name + ".weight"].T + self.W[name + ".bias"]

    def _ln(self, x, name):
        m = x.mean(-1, keepdims=True)
        v = ((x - m) ** 2).mean(-1, keepdims=True)
        return (x - m) / np.sqrt(v + F(1e-5)) * self.W[name + ".weight"] + self.W[name + ".bias"]

    def _ff(self, x, p):
        h = self._lin(x, p + "ff1")
        h = F(0.5) * h * (F(1) + np.tanh(_GELU_C * (h + F(0.044715) * h ** 3)))
        return self._lin(h, p + "ff2")

    def _attend(self, q, k, v):
        """q: (T,d), k/v: (S,d) already projected -> (T,d)."""
        h, d = self.c["heads"], self.c["d"]
        T, S, dh = q.shape[0], k.shape[0], d // h
        q, k, v = (a.reshape(-1, h, dh).transpose(1, 0, 2) for a in (q, k, v))
        w = _softmax(q @ k.transpose(0, 2, 1) / F(math.sqrt(dh)))
        return (w @ v).transpose(1, 0, 2).reshape(T, d)

    def encode(self, ids: list[int], flags: list[int]) -> np.ndarray:
        W, S = self.W, len(ids)
        x = W["tok_emb.weight"][ids] + W["space_emb.weight"][flags] + W["pos_src.weight"][:S]
        for l in range(self.c["enc_layers"]):
            p = f"enc.{l}."
            y = self._ln(x, p + "ln1")
            x = x + self._lin(self._attend(self._lin(y, p + "attn.q"), self._lin(y, p + "attn.k"), self._lin(y, p + "attn.v")), p + "attn.o")
            x = x + self._ff(self._ln(x, p + "ln2"), p + "ff.")
        return self._ln(x, "enc_ln")

    def decoder(self, mem: np.ndarray, src: list[int]):
        """Returns step(prev_id) -> probability vector, with a key/value cache over emitted positions."""
        W, c = self.W, self.c
        n = c["dec_layers"]
        mem_k = [self._lin(mem, f"dec.{l}.cross_attn.k") for l in range(n)]
        mem_v = [self._lin(mem, f"dec.{l}.cross_attn.v") for l in range(n)]
        self_k, self_v = [[] for _ in range(n)], [[] for _ in range(n)]
        use_copy = c.get("copy", True)
        copy_k = self._lin(mem, "copy_k") if use_copy else None
        src_idx = np.asarray(src)
        t = [0]

        def step(prev: int) -> np.ndarray:
            x = (W["tok_emb.weight"][prev] + W["pos_tgt.weight"][t[0]])[None, :]
            for l in range(n):
                p = f"dec.{l}."
                y = self._ln(x, p + "ln1")
                self_k[l].append(self._lin(y, p + "self_attn.k"))
                self_v[l].append(self._lin(y, p + "self_attn.v"))
                a = self._attend(self._lin(y, p + "self_attn.q"), np.concatenate(self_k[l]), np.concatenate(self_v[l]))
                x = x + self._lin(a, p + "self_attn.o")
                a = self._attend(self._lin(self._ln(x, p + "ln2"), p + "cross_attn.q"), mem_k[l], mem_v[l])
                x = x + self._lin(a, p + "cross_attn.o")
                x = x + self._ff(self._ln(x, p + "ln3"), p + "ff.")
            t[0] += 1
            h = self._ln(x, "dec_ln")[0]
            P = _softmax(h @ W["tok_emb.weight"].T)
            if not use_copy:
                return P
            a = _softmax((self._lin(h, "copy_q") @ copy_k.T) / F(math.sqrt(c["d"])))
            g = F(1) / (F(1) + np.exp(-(h @ W["gate.weight"][0] + W["gate.bias"][0])))
            P = g * P
            np.add.at(P, src_idx, (F(1) - g) * a)
            return P

        return step

    def relevance(self, mem: np.ndarray) -> float | None:
        """Linear probe on the pooled encoder states: is this an incident the model knows?  (see gate.py)"""
        if not self.gate:
            return None
        z = float(np.concatenate([mem.mean(0), mem.max(0)]) @ np.asarray(self.gate["w"], dtype=F) + self.gate["b"])
        return 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, z))))

    # ---- extraction ------------------------------------------------------
    def extract(self, text: str, constrained: bool = True) -> dict:
        t0 = time.perf_counter()
        tok, c = self.tok, self.c
        src, flags = tok.encode(text, c["max_src"])
        if not src:
            return {"record": {}, "ids": [], "conf": 0.0, "field_conf": {}, "latency_ms": 0.0, "relevance": 0.0 if self.gate else None}
        mem = self.encode(src, flags)
        step, st = self.decoder(mem, src), State(self.grammar, src)
        ids, probs, prev = [], [], BOS
        for _ in range(c["max_tgt"] - 1):
            P = step(prev)
            if constrained:
                allowed = st.allowed()
                pick = allowed[int(np.argmax(P[allowed]))]
                st.advance(pick)
            else:
                pick = int(np.argmax(P))
            ids.append(pick)
            probs.append(float(P[pick]))
            if pick == EOS:
                break
            prev = pick
        fc, key, acc = {}, None, 1.0
        for i, pr in zip(ids, probs):
            if i in tok.key_of or i == EOS:
                if key is not None:
                    fc[key] = round(acc, 4)
                key, acc = tok.key_of.get(i), pr
            else:
                acc *= pr
        return {"record": tok.decode_record(ids), "ids": ids, "conf": math.exp(sum(math.log(max(p, 1e-12)) for p in probs)),
                "field_conf": fc, "latency_ms": (time.perf_counter() - t0) * 1000, "relevance": self.relevance(mem)}
