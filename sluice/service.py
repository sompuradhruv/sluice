"""One object that every integration (REST, MCP, LangChain, CLI) goes through.

Serving uses the exported model (``web/model.json``: int8 matrices, the file
the browser loads) through the NumPy runtime.  No PyTorch is imported, so the
API starts in about a second, needs little memory, and returns exactly what the
site computes in the visitor's browser.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from .mine import mine
from .runtime_np import NumpyModel
from .schema import FIELD_DOC, KEYS, validate

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
ADAPTERS = {"audio": ("lora-ff-r8", "audio")}  # name -> (training run it comes from, schema)


class Extractor:
    """Loads the base model once; adapters are merged into copies of the weights on first use."""

    def __init__(self, web: Path = WEB):
        self.web = Path(web)
        self.models: dict[str | None, NumpyModel] = {None: NumpyModel.load(self.web / "model.json")}
        self.lock = threading.Lock()

    def adapters(self) -> list[str]:
        return [n for n in ADAPTERS if (self.web / f"adapter-{n}.json").exists()]

    def model(self, adapter: str | None = None) -> NumpyModel:
        if adapter in ("", "none", "base"):
            adapter = None
        if adapter not in self.models:
            if adapter not in self.adapters():
                raise KeyError(f"unknown adapter {adapter!r}; available: {self.adapters()}")
            doc = json.loads((self.web / f"adapter-{adapter}.json").read_text())
            self.models[adapter] = self.models[None].with_adapter(doc)
        return self.models[adapter]

    def schema(self, adapter: str | None = None):
        return self.model(adapter).schema

    def _one(self, model: NumpyModel, text: str, adapter, constrained: bool = True) -> dict:
        r = model.extract(text, constrained)
        return {
            "record": r["record"],
            "confidence": round(r["conf"], 4),
            "field_confidence": r["field_conf"],
            "relevance": None if r["relevance"] is None else round(r["relevance"], 4),
            "problems": validate(r["record"], model.schema, source=text),
            "latency_ms": round(r["latency_ms"], 2),
            "adapter": adapter,
        }

    def extract(self, texts: list[str], adapter: str | None = None, constrained: bool = True) -> list[dict]:
        model = self.model(adapter)
        with self.lock:
            return [self._one(model, t, adapter, constrained) for t in texts]

    def mine(self, text: str, adapter: str | None = None, limit: int | None = None) -> dict:
        """Every warning-or-worse line of a log, with a record and an incident / not-an-incident verdict."""
        model = self.model(adapter)
        thr = model.gate["threshold"] if model.gate else None
        with self.lock:
            out = mine(lambda line: self._one(model, line, adapter), text, thr, limit)
        out["threshold"] = thr
        return out

    def info(self) -> dict:
        m = self.models[None]
        return {"model": "sluice-base", "runtime": "numpy, int8 weights", "parameters": int(sum(w.size for w in m.W.values())),
                "config": m.c, "adapters": self.adapters(), "relevance_gate": bool(m.gate), "fields": {k: FIELD_DOC[k] for k in KEYS}}


_default: Extractor | None = None


def get_extractor() -> Extractor:
    global _default
    if _default is None:
        _default = Extractor()
    return _default
