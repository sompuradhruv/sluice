"""A hosted language model beside the small one: a second opinion on a log line, and plain questions turned into SQL.

Optional.  It is switched on by one environment variable on the server, ``LLM_API_KEY``, and talks to any service
that speaks the OpenAI chat-completions protocol:

    LLM_API_KEY    the key (set it in the host's dashboard; never in the repository)
    LLM_BASE_URL   default https://api.groq.com/openai/v1
    LLM_MODEL      one model id, or several separated by commas; they are tried in order when one is busy or gone

Only the standard library is used, so the serving image stays the same.  The model's answer is never trusted as it
comes: a record is checked against the schema and against the text (``schema.validate``), and SQL runs only on the
read-only evaluation database through the same guard as ``POST /sql``.

This model is a general one and was not part of the measured experiments.  The measured comparison with a language
model is the fine-tuned one in ``notebooks/``; nothing here adds a number to the results.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .schema import BASE, COPY_FIELDS, KEYS, Schema, ordered, validate

DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODELS = "openai/gpt-oss-20b,openai/gpt-oss-120b,qwen/qwen3.8-27b"
TIMEOUT_S = 20.0
MAX_TEXT = 1500          # characters of log text sent for a second opinion
MAX_QUESTION = 200       # characters of a question about the data


class Unavailable(Exception):
    """The language model is not configured, did not answer, or answered with something unusable."""


class Busy(Unavailable):
    """The service's free quota or rate limit is used up for now."""


def settings() -> dict:
    key = os.environ.get("LLM_API_KEY", "").strip()
    base = (os.environ.get("LLM_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")
    models = [m.strip() for m in (os.environ.get("LLM_MODEL", "").strip() or DEFAULT_MODELS).split(",") if m.strip()]
    return {"key": key, "base": base, "models": models}


def info() -> dict:
    """What the site may know: whether a model is configured, its name and who hosts it.  Never the key."""
    s = settings()
    if not s["key"]:
        return {"enabled": False}
    return {"enabled": True, "model": s["models"][0], "provider": urlparse(s["base"]).hostname or ""}


def _post(url: str, key: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "authorization": f"Bearer {key}", "user-agent": "sluice"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:   # noqa: S310 - the URL is the operator's own setting
        return json.loads(r.read().decode("utf-8", "replace"))


def _content(reply: dict) -> str:
    """The text of a chat-completions answer; some services return it as a list of parts."""
    msg = (reply.get("choices") or [{}])[0].get("message") or {}
    c = msg.get("content")
    if isinstance(c, list):
        c = "".join(p.get("text", "") for p in c if isinstance(p, dict))
    return re.sub(r"<think>.*?</think>", "", c or "", flags=re.S).strip()   # some models think aloud inside the answer


def chat(system: str, user: str, max_tokens: int = 700) -> tuple[str, str, float]:
    """Ask the configured model.  Returns (answer text, model that answered, milliseconds)."""
    s = settings()
    if not s["key"]:
        raise Unavailable("no language model is configured on this server")
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], "temperature": 0}
    # Services differ in what they call the answer's length limit and in whether they know "reasoning_effort".
    # The first form is the current one; a service that rejects it (HTTP 400) is asked again in the older, plainer form.
    forms = ({"max_completion_tokens": max_tokens, "reasoning_effort": "low"}, {"max_tokens": max_tokens})
    busy, last = False, "no model answered"
    for model in s["models"]:
        for form in forms:
            t0 = time.perf_counter()
            try:
                text = _content(_post(s["base"] + "/chat/completions", s["key"], {**body, **form, "model": model}))
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise Unavailable("the language model service refused the key") from None
                busy, last = busy or e.code == 429, f"the service answered {e.code}"
                if e.code == 400:
                    continue                                    # same model, plainer request
                break                                           # busy, or this model is gone: try the next one
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                last = f"the service did not answer ({type(e).__name__})"
                break
            if text:
                return text, model, (time.perf_counter() - t0) * 1000
            last = "the model returned an empty answer"
            break
    raise (Busy if busy else Unavailable)(last)


# ------------------------------------------------------------------ a second opinion on one incident
EXAMPLES = [
    ("<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110",
     {"sub": "camera", "sev": "error", "comp": "exynos-is", "evt": "sensor_i2c_fail", "code": "-110", "dev": "imx766"}),
    ("E/CCodec( 912): hevc decoder init failed rc=-12 (3840x2160)",
     {"sub": "codec", "sev": "error", "comp": "CCodec", "evt": "decoder_init_fail", "code": "-12", "codec": "hevc", "res": "3840x2160"}),
]


def record_prompt(schema: Schema = BASE) -> str:
    events = "\n".join(f"  {sub}: {', '.join(evts)}" for sub, evts in schema.events.items())
    shots = "\n\n".join(f"Log:\n{t}\nRecord:\n{json.dumps(r)}" for t, r in EXAMPLES)
    return (
        "You read log lines from a phone's camera, video codec, display and audio software and fill in one JSON record "
        "for the failure they describe. Reply with the JSON object only.\n\n"
        "Fields:\n"
        f"  sub: one of {', '.join(schema.enums['sub'])}\n"
        f"  sev: one of {', '.join(schema.enums['sev'])} (from the log level: F or <2> is fatal, E or <3> is error, W or <4> is warn)\n"
        "  evt: the kind of failure, one of the names listed for that sub:\n"
        f"{events}\n"
        "  comp: the component that wrote the line\n"
        "  code: the error code; dev: the hardware part; codec: the codec name; res: the resolution; fps: the frame rate; "
        "ms: a duration in milliseconds; n: a count\n\n"
        "Rules: sub, sev and evt are required. Every other value must be copied from the text exactly as written; "
        "leave a field out when the text does not give it. Ignore unrelated lines.\n\n"
        f"{shots}"
    )


def _json_object(text: str) -> dict:
    """The first JSON object in an answer, with or without a code fence or a sentence around it."""
    start = text.find("{")
    while start >= 0:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                        if isinstance(obj, dict):
                            return obj
                    except ValueError:
                        pass
                    break
        start = text.find("{", start + 1)
    raise Unavailable("the model did not return a record")


def second_opinion(text: str, schema: Schema = BASE) -> dict:
    """The hosted model's record for one incident, checked the same way a saved correction is checked."""
    answer, model, ms = chat(record_prompt(schema), f"Log:\n{text[:MAX_TEXT]}\nRecord:", max_tokens=1000)
    raw = _json_object(answer)
    record = ordered({k: str(v).strip() for k, v in raw.items() if k in KEYS and v is not None and str(v).strip()})
    problems = [f"unknown field {k!r}" for k in raw if k not in KEYS] + validate(record, schema, source=text)
    return {"record": record, "problems": problems, "invented": [k for k in COPY_FIELDS if k in record and "".join(record[k].split()) not in "".join(text.split())],
            "model": model, "latency_ms": round(ms, 1)}


# ------------------------------------------------------------------ a question about the test results, as SQL
def sql_prompt(schema: Schema = BASE) -> str:
    return (
        "You write one SQLite SELECT statement that answers a question about the test results of Sluice, a small model "
        "that turns device log lines into records. Reply with the SQL only, no explanation.\n\n"
        "Tables:\n"
        "  samples(id, split, subsystem, event, text, label)   -- one labelled log line; label is JSON with keys sub, sev, comp, evt, code, dev, codec, res, fps, ms, n\n"
        "  predictions(run_id, sample_id, pred, exact, valid, hallucinated, conf)   -- one answer; pred is JSON like label; exact = 1 when every field is right; conf is 0 to 1\n"
        "  run_split_metrics(run_id, split, n, exact_match, valid_rate, hallucination_rate)   -- one row per run and split, rates from 0 to 1\n"
        "  field_f1(run_id, split, field, precision, recall, f1)   -- one row per run, split and field\n\n"
        "Values:\n"
        "  run_id: 'base' is Sluice; 'baseline' is a rule program; 'base-unconstrained' is Sluice without its rule checker; 'nocopy' is Sluice without its copy head\n"
        "  split: 'test_id' is familiar wording; 'test_final' is new wording; 'test_noisy' is familiar wording with noise\n"
        f"  subsystem: {', '.join(schema.events)}\n"
        f"  event: {', '.join(e for evts in schema.events.values() for e in evts)}\n\n"
        "Read a JSON field with json_extract(label, '$.evt'). Join with predictions p JOIN samples s ON s.id = p.sample_id.\n"
        "Unless the question says otherwise use run_id = 'base' and split = 'test_final'. Return at most 20 rows, "
        "most important first, and give the columns short plain names."
    )


def question_to_sql(question: str) -> tuple[str, str, float]:
    """One SELECT statement for a plain question.  Returns (sql, model, milliseconds).  The caller runs it read-only."""
    answer, model, ms = chat(sql_prompt(), question[:MAX_QUESTION], max_tokens=800)
    m = re.search(r"```(?:sql)?\s*(.*?)```", answer, re.S | re.I)
    sql = (m.group(1) if m else answer).strip()
    start = re.search(r"\b(with|select)\b", sql, re.I)
    if not start:
        raise Unavailable("the model did not return a query")
    sql = sql[start.start():].split(";")[0].strip()
    return sql, model, ms
