"""Encoder-decoder transformer with a pointer-generator copy head, plus LoRA.

Written from scratch (no nn.Transformer) for three reasons: the browser
runtime in ``web/engine.js`` mirrors it line for line, attention weights are
exposed for the UI, and LoRA can wrap any projection by name.

Output distribution at each step (See et al., 2017):

    P(w) = p_gen * softmax(h E^T)[w] + (1 - p_gen) * sum_{i : src_i = w} a_i

``a`` is a dedicated single-head attention over encoder states and ``p_gen``
a learned gate.  Because the tokenizer never glues whitespace to tokens,
"copy token i" is exact: a value can be reproduced by pointing at it.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F

from .tokenizer import PAD


@dataclass
class Config:
    vocab: int
    d: int = 128
    heads: int = 4
    enc_layers: int = 3
    dec_layers: int = 2
    ff: int = 512
    max_src: int = 160
    max_tgt: int = 56
    dropout: float = 0.1
    copy: bool = True

    def to_json(self) -> dict:
        return asdict(self)


class LoRALinear(nn.Module):
    """y = W x + b + (alpha / r) * B A x, with W and b frozen (Hu et al., 2021)."""

    def __init__(self, base: nn.Linear, r: int, alpha: float, dropout: float = 0.0):
        super().__init__()
        self.base = base
        for p in base.parameters():
            p.requires_grad_(False)
        self.r, self.scale = r, alpha / r
        self.A = nn.Parameter(torch.randn(r, base.in_features) / math.sqrt(base.in_features))
        self.B = nn.Parameter(torch.zeros(base.out_features, r))  # zero init: adapter starts as identity
        self.drop = nn.Dropout(dropout)

    def forward(self, x):
        return self.base(x) + self.scale * F.linear(F.linear(self.drop(x), self.A), self.B)

    def delta(self) -> torch.Tensor:
        return self.scale * (self.B @ self.A)


class Attention(nn.Module):
    def __init__(self, d: int, heads: int):
        super().__init__()
        self.q, self.k, self.v, self.o = (nn.Linear(d, d) for _ in range(4))
        self.heads = heads

    def forward(self, x, mem, mask=None):
        B, T, D = x.shape
        S, h = mem.shape[1], self.heads
        q = self.q(x).view(B, T, h, D // h).transpose(1, 2)
        k = self.k(mem).view(B, S, h, D // h).transpose(1, 2)
        v = self.v(mem).view(B, S, h, D // h).transpose(1, 2)
        att = q @ k.transpose(-1, -2) / math.sqrt(D // h)
        if mask is not None:
            att = att + mask
        w = att.softmax(-1)
        return self.o((w @ v).transpose(1, 2).reshape(B, T, D)), w


class FeedForward(nn.Module):
    def __init__(self, d: int, ff: int):
        super().__init__()
        self.ff1, self.ff2 = nn.Linear(d, ff), nn.Linear(ff, d)

    def forward(self, x):
        return self.ff2(F.gelu(self.ff1(x), approximate="tanh"))


class EncoderLayer(nn.Module):
    def __init__(self, c: Config):
        super().__init__()
        self.ln1, self.ln2 = nn.LayerNorm(c.d), nn.LayerNorm(c.d)
        self.attn, self.ff = Attention(c.d, c.heads), FeedForward(c.d, c.ff)
        self.drop = nn.Dropout(c.dropout)

    def forward(self, x, mask):
        y = self.ln1(x)
        x = x + self.drop(self.attn(y, y, mask)[0])
        return x + self.drop(self.ff(self.ln2(x)))


class DecoderLayer(nn.Module):
    def __init__(self, c: Config):
        super().__init__()
        self.ln1, self.ln2, self.ln3 = nn.LayerNorm(c.d), nn.LayerNorm(c.d), nn.LayerNorm(c.d)
        self.self_attn, self.cross_attn, self.ff = Attention(c.d, c.heads), Attention(c.d, c.heads), FeedForward(c.d, c.ff)
        self.drop = nn.Dropout(c.dropout)

    def forward(self, x, mem, causal, mem_mask):
        y = self.ln1(x)
        x = x + self.drop(self.self_attn(y, y, causal)[0])
        a, w = self.cross_attn(self.ln2(x), mem, mem_mask)
        x = x + self.drop(a)
        return x + self.drop(self.ff(self.ln3(x))), w


class Sluice(nn.Module):
    def __init__(self, c: Config):
        super().__init__()
        self.c = c
        self.tok_emb = nn.Embedding(c.vocab, c.d)
        self.space_emb = nn.Embedding(2, c.d)
        self.pos_src = nn.Embedding(c.max_src, c.d)
        self.pos_tgt = nn.Embedding(c.max_tgt, c.d)
        self.enc = nn.ModuleList(EncoderLayer(c) for _ in range(c.enc_layers))
        self.dec = nn.ModuleList(DecoderLayer(c) for _ in range(c.dec_layers))
        self.enc_ln, self.dec_ln = nn.LayerNorm(c.d), nn.LayerNorm(c.d)
        self.copy_q, self.copy_k = nn.Linear(c.d, c.d), nn.Linear(c.d, c.d)
        self.gate = nn.Linear(c.d, 1)
        self.drop = nn.Dropout(c.dropout)
        self.apply(self._init)

    @staticmethod
    def _init(m):
        if isinstance(m, nn.Linear):
            nn.init.normal_(m.weight, std=0.02)
            nn.init.zeros_(m.bias)
        elif isinstance(m, nn.Embedding):
            nn.init.normal_(m.weight, std=0.02)

    # src: (B,S) ids, flags: (B,S) 0/1
    def encode(self, src, flags):
        pad = (src == PAD)
        mask = torch.zeros(pad.shape, dtype=torch.float32, device=src.device).masked_fill(pad, -1e9)[:, None, None, :]
        pos = torch.arange(src.shape[1], device=src.device)
        x = self.drop(self.tok_emb(src) + self.space_emb(flags) + self.pos_src(pos))
        for layer in self.enc:
            x = layer(x, mask)
        return self.enc_ln(x), mask

    def decode(self, tgt_in, mem, mem_mask, src):
        """Return (B,T,V) probabilities, plus copy attention and gate for inspection."""
        T = tgt_in.shape[1]
        causal = torch.full((T, T), -1e9, device=tgt_in.device).triu(1)
        x = self.drop(self.tok_emb(tgt_in) + self.pos_tgt(torch.arange(T, device=tgt_in.device)))
        for layer in self.dec:
            x, cross = layer(x, mem, causal, mem_mask)
        h = self.dec_ln(x)
        p_vocab = (h @ self.tok_emb.weight.T).softmax(-1)
        if not self.c.copy:
            return p_vocab, cross.mean(1), torch.ones_like(p_vocab[..., :1])
        att = self.copy_q(h) @ self.copy_k(mem).transpose(1, 2) / math.sqrt(self.c.d)
        a = (att + mem_mask[:, 0]).softmax(-1)  # (B,T,S)
        g = torch.sigmoid(self.gate(h))  # (B,T,1)
        p = g * p_vocab
        p = p.scatter_add(2, src[:, None, :].expand(-1, T, -1), (1 - g) * a)
        return p, a, g

    def forward(self, src, flags, tgt_in):
        mem, mask = self.encode(src, flags)
        return self.decode(tgt_in, mem, mask, src)[0]

    def loss(self, src, flags, tgt_in, tgt_out):
        p = self(src, flags, tgt_in)
        nll = -torch.log(p.gather(2, tgt_out[..., None]).squeeze(2) + 1e-9)
        keep = tgt_out != PAD
        return (nll * keep).sum() / keep.sum()


# --------------------------------------------------------------------------
# LoRA plumbing
# --------------------------------------------------------------------------
TARGET_SETS = {
    "attn_qv": ("q", "v"),
    "attn_all": ("q", "k", "v", "o"),
    "attn_ff": ("q", "k", "v", "o", "ff1", "ff2"),
}


def add_lora(model: Sluice, r: int, alpha: float, targets: str = "attn_qv", dropout: float = 0.0) -> list[str]:
    """Freeze the model and wrap the chosen projections.  Returns wrapped names."""
    for p in model.parameters():
        p.requires_grad_(False)
    leafs = TARGET_SETS[targets]
    wrapped = []
    for name, mod in list(model.named_modules()):
        for leaf in leafs:
            child = getattr(mod, leaf, None)
            if isinstance(child, nn.Linear):
                setattr(mod, leaf, LoRALinear(child, r, alpha, dropout))
                wrapped.append(f"{name}.{leaf}")
    return wrapped


def lora_state(model: Sluice) -> dict:
    """Adapter-only weights: {layer: {"A", "B", "scale"}} -- this is all an adapter ships."""
    return {
        name: {"A": m.A.detach().clone(), "B": m.B.detach().clone(), "scale": m.scale}
        for name, m in model.named_modules() if isinstance(m, LoRALinear)
    }


def merge_lora(model: Sluice) -> None:
    """Fold adapters into the base weights in place (W += scale * B A)."""
    for name, mod in list(model.named_modules()):
        for leaf, child in list(mod.named_children()):
            if isinstance(child, LoRALinear):
                child.base.weight.data += child.delta()
                setattr(mod, leaf, child.base)


def apply_lora_state(model: Sluice, state: dict) -> None:
    """Merge a saved adapter into a base model."""
    mods = dict(model.named_modules())
    for name, s in state.items():
        mods[name].weight.data += s["scale"] * (s["B"] @ s["A"])


def count_params(model: nn.Module, trainable_only: bool = False) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad or not trainable_only)


def save(model: Sluice, path: str) -> None:
    torch.save({"config": model.c.to_json(), "state": model.state_dict()}, path)


def load(path: str) -> Sluice:
    ck = torch.load(path, map_location="cpu")
    m = Sluice(Config(**ck["config"]))
    m.load_state_dict(ck["state"])
    return m.eval()
