"""Schema-constrained decoding as a small state machine.

At every step the machine says which tokens may come next.  The decoder takes
the most probable *allowed* token, so three properties hold by construction,
whatever the weights are:

1. the output parses: keys appear once, in schema order, required keys present;
2. enum fields take a value from the schema (token trie), and the event type
   belongs to the subsystem already chosen;
3. copy fields are a contiguous token span of the input, so a value that is
   not in the log cannot be produced.

Same idea as grammar/FSM-guided generation for large LLMs (Willard & Louf,
2023), specialised to one flat schema, plus the source-span rule that general
JSON-schema constraints cannot express.  ``web/engine.js`` has the twin.
"""
from __future__ import annotations

from .schema import ENUM_FIELDS, KEYS, REQUIRED, Schema
from .tokenizer import EOS, UNK, Tokenizer

MAX_VALUE_TOKENS = 16


class Trie:
    def __init__(self):
        self.children: dict[int, "Trie"] = {}
        self.terminal = False

    def add(self, ids: list[int]) -> None:
        node = self
        for i in ids:
            node = node.children.setdefault(i, Trie())
        node.terminal = True


class Grammar:
    """Per-(tokenizer, schema) tables, built once and shared by all decodes."""

    def __init__(self, tok: Tokenizer, schema: Schema):
        self.tok, self.schema = tok, schema
        self.key_ids = [tok.key_id[k] for k in KEYS]
        self.key_index = {tok.key_id[k]: i for i, k in enumerate(KEYS)}
        self.required = [k in REQUIRED for k in KEYS]
        self.tries: dict[str, Trie] = {}
        for field in ("sub", "sev"):
            self.tries[field] = self._trie(schema.enums[field])
        for sub, evs in schema.events.items():
            self.tries["evt:" + sub] = self._trie(evs)
        self.tries["evt"] = self._trie(schema.enums["evt"])

    def _trie(self, values: list[str]) -> Trie:
        t = Trie()
        for v in values:
            t.add(self.tok.encode_value(v))
        return t

    def next_keys(self, last: int) -> list[int]:
        """Keys that may open after key index ``last`` (-1 at start); EOS if nothing required remains."""
        out = []
        for j in range(last + 1, len(KEYS)):
            out.append(self.key_ids[j])
            if self.required[j]:
                return out
        out.append(EOS)
        return out


class State:
    """Decoding state for one sequence."""

    def __init__(self, g: Grammar, src: list[int]):
        self.g, self.src = g, src
        self.last = -1  # index of the key being filled
        self.n = 0  # value tokens emitted for it
        self.node: Trie | None = None  # enum position
        self.pos: list[int] = []  # source positions the copy span may be at
        self.sub: str | None = None
        self._buf: list[int] = []
        self.done = False

    def allowed(self) -> list[int]:
        g = self.g
        if self.done:
            return [EOS]
        if self.last < 0:
            return g.next_keys(-1)
        field = KEYS[self.last]
        closers = g.next_keys(self.last) if self.n > 0 else []
        if field in ENUM_FIELDS:
            node = self.node
            return list(node.children) + (closers if node.terminal else [])
        if self.n == 0:
            return sorted({t for t in self.src if t > UNK}) or g.next_keys(self.last)
        if self.n >= MAX_VALUE_TOKENS:
            return closers
        nxt = {self.src[p + 1] for p in self.pos if p + 1 < len(self.src) and self.src[p + 1] > UNK}
        return sorted(nxt) + closers

    def advance(self, t: int) -> None:
        g = self.g
        if t == EOS:
            self._close()
            self.done = True
            return
        if t in g.key_index:
            self._close()
            self.last, self.n, self._buf = g.key_index[t], 0, []
            field = KEYS[self.last]
            if field == "evt" and self.sub is not None and ("evt:" + self.sub) in g.tries:
                self.node = g.tries["evt:" + self.sub]
            else:
                self.node = g.tries.get(field)
            self.pos = []
            return
        field = KEYS[self.last] if self.last >= 0 else None
        if field in ENUM_FIELDS and self.node is not None:
            self.node = self.node.children.get(t, Trie())
        elif self.n == 0:
            self.pos = [i for i, s in enumerate(self.src) if s == t]
        else:
            self.pos = [p + 1 for p in self.pos if p + 1 < len(self.src) and self.src[p + 1] == t]
        self._buf.append(t)
        self.n += 1

    def _close(self) -> None:
        if self.last >= 0 and KEYS[self.last] == "sub":
            self.sub = "".join(self.g.tok.vocab[i] for i in self._buf)
