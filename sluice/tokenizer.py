"""Log-aware BPE tokenizer.

Design choices, all made so that *copying* is exact at the token level:

1. Whitespace is never part of a token.  It is recorded as a per-token boolean
   ("a space came before me") that the encoder adds as an embedding.  So
   ``imx766`` tokenizes identically after a space, after ``=`` and inside an
   output record -- a copied value is always a contiguous run of source tokens.
2. Pre-tokens are runs of letters, runs of digits, or one punctuation mark.
   BPE merges only happen inside a pre-token, so segmentation never depends on
   neighbouring text.
3. A timestamp becomes one ``<ts>`` token.  Timestamps are regex-parseable,
   carry no semantics for extraction, and would otherwise cost ~12 tokens per
   line.

The same algorithm is implemented in ``web/engine.js``; ``tests/js_parity.mjs``
checks that both produce identical ids.
"""
from __future__ import annotations

import json
import re
from collections import Counter

from .schema import KEYS

PAD, BOS, EOS, NL, TS, UNK = 0, 1, 2, 3, 4, 5
SPECIALS = ["<pad>", "<bos>", "<eos>", "<nl>", "<ts>", "<unk>"]
KEY_TOKENS = [f"<{k}>" for k in KEYS]
CHARS = [chr(c) for c in range(33, 127)]

_D, _WS = "[0-9]", r"[ \t\n\r\f\v]"
TS_PATTERNS = [
    f"{_D}{{4}}-{_D}{_D}-{_D}{_D}[T ]{_D}{_D}:{_D}{_D}:{_D}{_D}(?:\\.{_D}+)?",  # ISO
    f"{_D}{_D}-{_D}{_D} {_D}{_D}:{_D}{_D}:{_D}{_D}\\.{_D}{{3}}",  # logcat threadtime
    f"\\[{_WS}*{_D}+\\.{_D}{{6}}\\]",  # kernel
]
# One left-to-right pass: optional whitespace, then a timestamp, a letter run, a digit run or one other character.
# Explicit character classes (no \d, \s) so Python and JavaScript agree on every input.
PRE_PATTERN = f"({_WS}*)(" + "|".join(f"(?:{p})" for p in TS_PATTERNS) + f"|[A-Za-z]+|{_D}+|[^ \\t\\n\\r\\f\\v])"
_PRE_RE = re.compile(PRE_PATTERN)
_VALUE_RE = re.compile(r"[A-Za-z]+|[0-9]+|[^ \t\n\r\f\v]")


def pretokenize(text: str) -> list[tuple[str, bool, int, int]]:
    """Split text into (piece, space_before, start, end).

    ``piece`` is ``"<ts>"`` for a timestamp and ``"<nl>"`` for a line break
    (emitted between lines only, never at the edges).
    """
    out = []
    for m in _PRE_RE.finditer(text):
        ws, piece = m.group(1), m.group(2)
        if "\n" in ws and out:
            out.append(("<nl>", False, m.start(1), m.end(1)))
            ws = ""
        if len(piece) > 1 and not (piece.isascii() and piece.isalnum()):
            piece = "<ts>"
        out.append((piece, bool(ws) and bool(out), m.start(2), m.end(2)))
    return out


class Tokenizer:
    def __init__(self, merges: list[tuple[str, str]]):
        self.merges = [tuple(m) for m in merges]
        self.rank = {m: i for i, m in enumerate(self.merges)}
        self.vocab = SPECIALS + KEY_TOKENS + CHARS + [a + b for a, b in self.merges]
        self.id = {t: i for i, t in enumerate(self.vocab)}
        self.key_id = {k: self.id[f"<{k}>"] for k in KEYS}
        self.key_of = {v: k for k, v in self.key_id.items()}
        self._cache: dict[str, list[int]] = {}

    def __len__(self) -> int:
        return len(self.vocab)

    # ---- training -----------------------------------------------------
    @classmethod
    def train(cls, texts: list[str], n_merges: int = 700, min_freq: int = 3) -> "Tokenizer":
        words = Counter()
        for t in texts:
            for piece, *_ in pretokenize(t):
                if len(piece) > 1 and piece[0] != "<":
                    words[piece] += 1
        split = {w: list(w) for w in words}
        merges: list[tuple[str, str]] = []
        while len(merges) < n_merges:
            pairs = Counter()
            for w, parts in split.items():
                f = words[w]
                for a, b in zip(parts, parts[1:]):
                    pairs[a, b] += f
            if not pairs:
                break
            # deterministic tie-break: frequency, then lexicographic
            (a, b), f = max(pairs.items(), key=lambda kv: (kv[1], kv[0]))
            if f < min_freq:
                break
            merges.append((a, b))
            ab = a + b
            for w, parts in split.items():
                if len(parts) < 2:
                    continue
                i, new = 0, []
                while i < len(parts):
                    if i + 1 < len(parts) and parts[i] == a and parts[i + 1] == b:
                        new.append(ab)
                        i += 2
                    else:
                        new.append(parts[i])
                        i += 1
                split[w] = new
        return cls(merges)

    # ---- encoding -----------------------------------------------------
    def _bpe(self, word: str) -> list[int]:
        hit = self._cache.get(word)
        if hit is not None:
            return hit
        parts = list(word)
        while len(parts) > 1:
            best, best_i = None, -1
            for i in range(len(parts) - 1):
                r = self.rank.get((parts[i], parts[i + 1]))
                if r is not None and (best is None or r < best):
                    best, best_i = r, i
            if best is None:
                break
            parts[best_i : best_i + 2] = [parts[best_i] + parts[best_i + 1]]
        ids = [self.id.get(p, UNK) for p in parts]
        self._cache[word] = ids
        return ids

    def encode(self, text: str, max_len: int | None = None) -> tuple[list[int], list[int]]:
        """Return (ids, space_flags) for an input document."""
        ids, flags = [], []
        for piece, sp, _, _ in pretokenize(text):
            out = [TS] if piece == "<ts>" else [NL] if piece == "<nl>" else self._bpe(piece)
            ids.extend(out)
            flags.extend([int(sp)] + [0] * (len(out) - 1))
        if max_len is not None:
            ids, flags = ids[:max_len], flags[:max_len]
        return ids, flags

    def encode_value(self, value: str) -> list[int]:
        """Tokenize a field value (no specials, whitespace dropped)."""
        ids = []
        for m in _VALUE_RE.finditer(value):
            ids.extend(self._bpe(m.group(0)))
        return ids

    def encode_record(self, record: dict) -> list[int]:
        """Target sequence: <key> value-tokens ... <eos>  (no <bos>)."""
        out = []
        for k in KEYS:
            if k in record:
                out.append(self.key_id[k])
                out.extend(self.encode_value(str(record[k])))
        out.append(EOS)
        return out

    def decode_record(self, ids: list[int]) -> dict:
        """Inverse of encode_record; tolerant of malformed sequences."""
        rec, key, buf = {}, None, []
        for i in ids:
            if i == EOS:
                break
            if i in self.key_of:
                if key is not None:
                    rec[key] = "".join(buf)
                key, buf = self.key_of[i], []
            elif key is not None and i > UNK:
                buf.append(self.vocab[i])
        if key is not None:
            rec[key] = "".join(buf)
        return rec

    # ---- persistence --------------------------------------------------
    def to_json(self) -> dict:
        return {"merges": [list(m) for m in self.merges], "pre_pattern": PRE_PATTERN}

    def save(self, path: str) -> None:
        with open(path, "w") as f:
            json.dump(self.to_json(), f)

    @classmethod
    def load(cls, path: str) -> "Tokenizer":
        with open(path) as f:
            return cls([tuple(m) for m in json.load(f)["merges"]])
