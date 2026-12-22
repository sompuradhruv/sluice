"""REST API.

    uvicorn sluice.api:app --port 7860

Needs numpy, fastapi and uvicorn only (see requirements-serve.txt).  Serves the
static site from ``web/`` at ``/`` as well, so one process is both the demo and
its backend; CORS is open so a site hosted elsewhere can call it.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, db
from .schema import SCHEMAS
from .service import get_extractor

ROOT = Path(__file__).resolve().parent.parent
# The API is public and runs on a small shared instance, so every endpoint has a ceiling on the work one request can ask for.
MAX_MINE_LINES = 2000     # warning-or-worse lines examined per /mine call (about 20 s of compute at worst)
SQL_SECONDS = 3.0         # a read-only query is interrupted after this long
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


@app.get("/health")
def health():
    return {"status": "ok", "version": __version__, **get_extractor().info()}


@app.get("/schema")
def schema(adapter: str | None = None):
    return SCHEMAS["audio" if adapter == "audio" else "base"].to_json()


@app.post("/extract")
def extract(req: ExtractRequest):
    try:
        return get_extractor().extract([req.text], req.adapter, req.constrained)[0]
    except KeyError as e:
        raise HTTPException(404, str(e))


@app.post("/extract/batch")
def extract_batch(req: BatchRequest):
    try:
        return {"results": get_extractor().extract(req.texts, req.adapter, req.constrained)}
    except KeyError as e:
        raise HTTPException(404, str(e))


@app.post("/mine")
def mine_log(req: MineRequest):
    """Mine a whole log: one row per warning-or-worse line, with a record, a relevance score and a verdict."""
    try:
        return get_extractor().mine(req.text, req.adapter, MAX_MINE_LINES)
    except KeyError as e:
        raise HTTPException(404, str(e))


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
