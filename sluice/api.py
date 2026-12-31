"""REST API: the backend of the site.

    uvicorn sluice.api:app --port 7860

Model endpoints (/extract, /extract/batch, /mine) run the exported int8 model through NumPy.
Two databases sit behind it:

* the evaluation database (``artifacts/sluice.db``, SQLite, read-only here): every sample, run and
  prediction of the experiments, queried through ``POST /sql``;
* the live database (``sluice/live.py``; PostgreSQL when ``DATABASE_URL`` is set): a log of the
  requests this API has served, and the records people confirmed or corrected through
  ``POST /feedback``.

Two more endpoints (/second-opinion, /ask) pass a question to a hosted language model when the server
has a key for one (``sluice/assist.py``).  Its answers are checked here before they are returned.

No PyTorch is needed (requirements-serve.txt).  The static site in ``web/`` is also served at ``/``,
so one process is enough locally; CORS is open so the site can live on another host.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, assist, db, live
from .schema import SCHEMAS, ordered, validate
from .service import get_extractor

ROOT = Path(__file__).resolve().parent.parent
# The API is public and runs on a small shared instance, so every endpoint has a ceiling on the work one request can ask for.
MAX_MINE_LINES = 2000     # warning-or-worse lines examined per /mine call (about 20 s of compute at worst)
SQL_SECONDS = 3.0         # a read-only query is interrupted after this long
FEEDBACK_LIMIT = live.RateLimit(30, 3600)   # corrections one address may submit per hour
# The hosted language model runs on somebody's free quota: a few calls a minute for one address, and a ceiling for everyone together.
LLM_ADDRESS_LIMIT = live.RateLimit(6, 60)
LLM_MINUTE_LIMIT = live.RateLimit(10, 60)
LLM_DAY_LIMIT = live.RateLimit(250, 86400)
app = FastAPI(title="Sluice", version=__version__, description="Structured incident extraction from multimedia pipeline logs.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])


class ExtractRequest(BaseModel):
    text: str = Field(..., description="One incident: one to a few log lines, or a ticket sentence.", max_length=4000)
    adapter: str | None = Field(None, description='LoRA adapter to apply, e.g. "audio". Omit for the base model.')
    constrained: bool = Field(True, description="Schema-constrained decoding. Turn off only to study the raw model.")


class BatchRequest(BaseModel):
    texts: list[str] = Field(..., max_length=256)
    adapter: str | None = None
    constrained: bool = True


class MineRequest(BaseModel):
    text: str = Field(..., description=f"A log excerpt: many lines. Lines at warning level or worse are examined, up to {MAX_MINE_LINES} per request.", max_length=4_000_000)
    adapter: str | None = None


class SqlRequest(BaseModel):
    sql: str = Field(..., max_length=2000)


class OpinionRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=assist.MAX_TEXT, description="One incident, as for /extract.")
    adapter: str | None = None


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=assist.MAX_QUESTION, description="A question about the test results, in plain words.")


class FeedbackRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=live.MAX_TEXT, description="The log text the record belongs to.")
    record: dict[str, str] = Field(..., description="The right record for that text: the model's own if it was correct, or the fixed one.")
    adapter: str | None = None


def _log(**kw) -> None:
    """Write one row to the request log.  Runs after the response has gone out and never fails a request."""
    store = live.get_live()
    if store is not None:
        try:
            store.log_request(**kw)
        except Exception as e:
            print(f"request log write failed ({type(e).__name__})")


@app.get("/health")
def health():
    return {"status": "ok", "version": __version__, **get_extractor().info(), "live_database": live.configured(), "llm": assist.info()}


@app.get("/schema")
def schema(adapter: str | None = None):
    return SCHEMAS["audio" if adapter == "audio" else "base"].to_json()


@app.post("/extract")
def extract(req: ExtractRequest, tasks: BackgroundTasks):
    try:
        out = get_extractor().extract([req.text], req.adapter, req.constrained)[0]
    except KeyError as e:
        raise HTTPException(404, str(e))
    tasks.add_task(_log, endpoint="extract", adapter=req.adapter, constrained=req.constrained, result=out, latency_ms=out["latency_ms"])
    return out


@app.post("/extract/batch")
def extract_batch(req: BatchRequest, tasks: BackgroundTasks):
    try:
        out = get_extractor().extract(req.texts, req.adapter, req.constrained)
    except KeyError as e:
        raise HTTPException(404, str(e))
    tasks.add_task(_log, endpoint="batch", adapter=req.adapter, constrained=req.constrained, n_items=len(out), latency_ms=sum(r["latency_ms"] for r in out))
    return {"results": out}


@app.post("/mine")
def mine_log(req: MineRequest, tasks: BackgroundTasks):
    """Mine a whole log: one row per warning-or-worse line, with a record, a relevance score and a verdict."""
    t0 = time.perf_counter()
    try:
        out = get_extractor().mine(req.text, req.adapter, MAX_MINE_LINES)
    except KeyError as e:
        raise HTTPException(404, str(e))
    tasks.add_task(_log, endpoint="mine", adapter=req.adapter, n_items=out["examined"], n_incidents=out["incidents"], latency_ms=(time.perf_counter() - t0) * 1000)
    return out


def _caller(request: Request) -> str:
    return (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip() or "unknown"


def _llm_gate(request: Request) -> None:
    """Refuse a language-model call before it is made: not configured, or over this server's own limits."""
    if not assist.info()["enabled"]:
        raise HTTPException(503, "no language model is configured on this server")
    if not LLM_ADDRESS_LIMIT.allow(_caller(request)):
        raise HTTPException(429, "too many questions from this address; try again in a minute")
    if not (LLM_MINUTE_LIMIT.allow("all") and LLM_DAY_LIMIT.allow("all")):
        raise HTTPException(429, "the language model's free quota is used up for now")


@app.post("/second-opinion")
def second_opinion(req: OpinionRequest, request: Request, tasks: BackgroundTasks):
    """Ask a hosted language model for its record of the same incident.

    The answer is checked like a saved correction: against the schema, and every copied value against the text.
    Problems are returned with it, not hidden.  This model was not part of the measured experiments.
    """
    try:
        schema = get_extractor().schema(req.adapter)
    except KeyError as e:
        raise HTTPException(404, str(e))
    _llm_gate(request)
    try:
        out = assist.second_opinion(req.text, schema)
    except assist.Busy as e:
        raise HTTPException(429, str(e))
    except assist.Unavailable as e:
        raise HTTPException(503, str(e))
    tasks.add_task(_log, endpoint="second-opinion", adapter=req.adapter, result=out, latency_ms=out["latency_ms"])
    return out


@app.post("/ask")
def ask(req: AskRequest, request: Request, tasks: BackgroundTasks):
    """Answer a plain question about the test results: a language model writes one SELECT, and it runs read-only."""
    _llm_gate(request)
    try:
        query, model, ms = assist.question_to_sql(req.question)
    except assist.Busy as e:
        raise HTTPException(429, str(e))
    except assist.Unavailable as e:
        raise HTTPException(503, str(e))
    try:
        out = read_only_query(query, 50)
    except (ValueError, sqlite3.Error) as e:
        raise HTTPException(422, {"message": "the query the model wrote did not run", "sql": query, "error": str(e)[:200]})
    tasks.add_task(_log, endpoint="ask", n_items=len(out["rows"]), latency_ms=ms)
    return {"question": req.question, "sql": query, **out, "model": model, "latency_ms": round(ms, 1)}


@app.post("/feedback")
def feedback(req: FeedbackRequest, request: Request):
    """Store a confirmed or corrected record as labelled data.

    The record must satisfy the schema and every copied value must occur in the text, so nothing
    malformed or invented can be stored.  The model's own answer is recomputed here, not trusted
    from the client.
    """
    if not FEEDBACK_LIMIT.allow(_caller(request)):
        raise HTTPException(429, "too many corrections from this address in the last hour")
    ex = get_extractor()
    try:
        schema = ex.schema(req.adapter)
    except KeyError as e:
        raise HTTPException(404, str(e))
    record = ordered({k: v.strip() for k, v in req.record.items() if v is not None and v.strip()})
    problems = validate(record, schema, source=req.text)
    if problems:
        raise HTTPException(422, "; ".join(problems))
    store = live.get_live()
    if store is None:
        raise HTTPException(503, "the live database is not reachable right now")
    predicted = ex.extract([req.text], req.adapter)[0]["record"]
    try:
        saved = store.add_correction(req.text, predicted, record, req.adapter)
    except live.Full as e:
        raise HTTPException(507, str(e))
    return {**saved, "stored_in": store.kind, "persistent": store.persistent}


@app.get("/live/stats")
def live_stats():
    """What the live database holds: request counts, timing, the most frequent events, corrections by field, recent calls."""
    store = live.get_live()
    if store is None:
        return {"available": False, **live.configured()}
    try:
        return store.stats()
    except Exception as e:
        print(f"live stats failed ({type(e).__name__})")
        return {"available": False, **live.configured()}


def read_only_query(sql: str, limit: int = 200) -> dict:
    """Run one SELECT against the evaluation database on a read-only connection."""
    if not sql.lstrip().lower().startswith(("select", "with")) or ";" in sql.rstrip().rstrip(";"):
        raise ValueError("one SELECT statement only")
    con = sqlite3.connect(f"file:{db.DEFAULT_DB}?mode=ro", uri=True, timeout=5)
    deadline = time.monotonic() + SQL_SECONDS
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 20000)  # non-zero return interrupts the query
    try:
        cur = con.execute(sql)
        cols = [c[0] for c in cur.description]
        return {"columns": cols, "rows": [list(r) for r in cur.fetchmany(limit)]}
    finally:
        con.close()


@app.post("/sql")
def sql(req: SqlRequest):
    try:
        return read_only_query(req.sql)
    except (ValueError, sqlite3.Error) as e:
        raise HTTPException(400, f"query stopped after {SQL_SECONDS:.0f} s" if "interrupted" in str(e) else str(e))


@app.get("/runs")
def runs():
    return read_only_query("SELECT run_id, split, n, exact_match, valid_rate, hallucination_rate FROM run_split_metrics ORDER BY run_id, split", 1000)


if (ROOT / "web").exists():
    app.mount("/", StaticFiles(directory=str(ROOT / "web"), html=True), name="site")
