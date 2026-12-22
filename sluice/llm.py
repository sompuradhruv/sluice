"""Cascade: answer locally when the small model is sure, escalate to a large LLM when it is not.

The small model handles the bulk of traffic on-device (private, ~10 ms).  Inputs
whose confidence falls below a threshold -- typically text unlike anything in
training -- are sent to a general LLM with the schema in the prompt.  The
threshold is chosen from the risk-coverage curve in the evaluation database
(see docs/RESULTS.md); the idea follows FrugalGPT (Chen et al., 2023).

Any OpenAI-compatible chat endpoint works:

    export SLUICE_LLM_URL=https://.../v1/chat/completions
    export SLUICE_LLM_KEY=...        SLUICE_LLM_MODEL=...

Not exercised against a live endpoint in CI; ``tests/test_llm.py`` uses a stub transport.
"""
from __future__ import annotations

import json
import os
import urllib.request

from .schema import FIELD_DOC, KEYS, Schema, ordered, validate

PROMPT = """You extract one structured incident record from raw multimedia pipeline logs.

Fields (emit only those the text supports; sub, sev and evt are required):
{fields}

Allowed values
- sub: {sub}
- sev: {sev}
- evt: {evt}

Rules: use the most severe line as the incident; ignore unrelated lines. Copy comp, code, dev, codec, res,
fps, ms and n character-for-character from the text (digits only for fps, ms and n). Never invent a value.
Reply with one JSON object and nothing else.

Log:
{text}"""


def build_prompt(text: str, schema: Schema) -> str:
    e = schema.enums
    return PROMPT.format(fields="\n".join(f"- {k}: {FIELD_DOC[k]}" for k in KEYS), sub=", ".join(e["sub"]),
                         sev=", ".join(e["sev"]), evt=", ".join(e["evt"]), text=text)


def parse_reply(reply: str) -> dict:
    a, b = reply.find("{"), reply.rfind("}")
    if a < 0 or b < a:
        raise ValueError("no JSON object in the LLM reply")
    rec = json.loads(reply[a:b + 1])
    return ordered({k: str(v) for k, v in rec.items() if k in KEYS and v not in (None, "")})


def http_transport(prompt: str) -> str:
    req = urllib.request.Request(
        os.environ["SLUICE_LLM_URL"],
        data=json.dumps({"model": os.environ.get("SLUICE_LLM_MODEL", ""), "temperature": 0,
                         "messages": [{"role": "user", "content": prompt}]}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get('SLUICE_LLM_KEY', '')}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["choices"][0]["message"]["content"]


class Cascade:
    def __init__(self, extractor, threshold: float = 0.5, transport=http_transport):
        self.extractor, self.threshold, self.transport = extractor, threshold, transport

    def extract(self, text: str, adapter: str | None = None) -> dict:
        local = self.extractor.extract([text], adapter)[0]
        local["route"] = "local"
        if local["confidence"] >= self.threshold and not local["problems"]:
            return local
        schema = self.extractor.schema(adapter)
        try:
            rec = parse_reply(self.transport(build_prompt(text, schema)))
        except Exception as e:  # network, quota, malformed reply: keep the local answer, say why
            local["route"] = f"local (escalation failed: {e})"
            return local
        return {"record": rec, "confidence": None, "field_confidence": {}, "problems": validate(rec, schema, source=text),
                "latency_ms": None, "adapter": adapter, "route": "llm", "local_record": local["record"], "local_confidence": local["confidence"]}
