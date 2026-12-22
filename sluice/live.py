"""The live database: what the running API records, and what the site's Data tab reads back.

Two tables:

``requests``
    One row per API call: when, which endpoint, what the model answered (event type, scores, timing).
    The text of a request is never stored.

``corrections``
    Records that a person confirmed or fixed on the site, with the text they belong to.  This is labelled
    data: ``python -m sluice.cli feedback pull`` adds it to the training database as the split ``feedback``.

Where it lives: PostgreSQL when ``DATABASE_URL`` is set (the hosted set-up, which keeps its data),
otherwise a SQLite file next to the evaluation database (local development; on a free host's disk that
file is lost whenever the service restarts).  Everything is written against SQLAlchemy Core, so the two
back ends run the same statements; the test suite runs them against both.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
from collections import Counter, deque
from pathlib import Path

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, MetaData, String, Table, Text, create_engine, delete, func, insert, select

from .schema import KEYS, ordered

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE = ROOT / "artifacts" / "live.db"
MAX_REQUEST_ROWS = 20_000   # the request log keeps the newest rows only
MAX_CORRECTIONS = 5_000     # a public form must not be able to fill the database
MAX_TEXT = 2_000

meta = MetaData()
requests = Table(
    "requests", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True), nullable=False, index=True),
    Column("endpoint", String(16), nullable=False),      # extract | batch | mine
    Column("adapter", String(16)),
    Column("constrained", Boolean),
    Column("n_items", Integer, nullable=False),          # texts in the call, or lines examined by /mine
    Column("n_incidents", Integer),                      # /mine: lines the relevance gate kept
    Column("sub", String(16)), Column("sev", String(8)), Column("evt", String(40)),   # /extract: the record's enum fields
    Column("confidence", Float), Column("relevance", Float), Column("valid", Boolean),
    Column("latency_ms", Float, nullable=False),         # model time on the server
)
corrections = Table(
    "corrections", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("text", Text, nullable=False),
    Column("adapter", String(16)),
    Column("predicted", Text, nullable=False),           # JSON: what the model said, recomputed by the server
    Column("corrected", Text, nullable=False),           # JSON: what the person says is right; schema-valid, values present in the text
    Column("agrees", Boolean, nullable=False),           # the person confirmed the model's record unchanged
    Column("fields_changed", String(120), nullable=False),
)


class Full(Exception):
    """The corrections table has reached its cap."""


def database_url(url: str | None = None) -> str:
    """The SQLAlchemy URL in use.  Accepts the ``postgres://`` / ``postgresql://`` strings hosts hand out."""
    url = (url if url is not None else os.environ.get("DATABASE_URL", "")).strip()
    if not url:
        return f"sqlite:///{os.environ.get('SLUICE_LIVE_DB') or DEFAULT_SQLITE}"
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def configured() -> dict:
    """What kind of live database is configured, without connecting to it."""
    pg = database_url().startswith("postgresql")
    return {"kind": "postgresql" if pg else "sqlite", "persistent": pg}


def _utc(ts) -> str | None:
    if ts is None:
        return None
    if ts.tzinfo is None:   # SQLite hands back naive datetimes; everything is written in UTC
        ts = ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class LiveDB:
    def __init__(self, url: str | None = None):
        self.url = database_url(url)
        pg = self.url.startswith("postgresql")
        # a serverless Postgres drops idle connections: check each one before use and do not keep them long
        # and no server-side prepared statements, which a pooled (PgBouncer) connection string may not carry across
        kw = {"pool_pre_ping": True, "pool_recycle": 240, "pool_size": 2, "max_overflow": 3, "connect_args": {"prepare_threshold": None}} if pg else {}
        self.engine = create_engine(self.url, **kw)
        meta.create_all(self.engine)
        self.kind = self.engine.dialect.name
        self.persistent = pg
        self._writes = 0
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- writing
    def log_request(self, endpoint: str, *, latency_ms: float, n_items: int = 1, n_incidents: int | None = None,
                    adapter: str | None = None, constrained: bool | None = None, result: dict | None = None) -> None:
        """Record one API call.  ``result`` is an /extract answer; only its enum fields and scores are kept."""
        rec = (result or {}).get("record", {})
        row = {"ts": dt.datetime.now(dt.timezone.utc), "endpoint": endpoint, "adapter": adapter, "constrained": constrained,
               "n_items": int(n_items), "n_incidents": n_incidents, "sub": rec.get("sub"), "sev": rec.get("sev"), "evt": rec.get("evt"),
               "confidence": (result or {}).get("confidence"), "relevance": (result or {}).get("relevance"),
               "valid": None if result is None else not result.get("problems"), "latency_ms": float(latency_ms)}
        with self.engine.begin() as c:
            c.execute(insert(requests).values(**row))
        with self._lock:
            self._writes += 1
            prune = self._writes % 500 == 0
        if prune:
            self.prune()

    def prune(self) -> int:
        """Drop all but the newest MAX_REQUEST_ROWS request rows."""
        with self.engine.begin() as c:
            top = c.scalar(select(func.max(requests.c.id))) or 0
            return c.execute(delete(requests).where(requests.c.id <= top - MAX_REQUEST_ROWS)).rowcount

    def add_correction(self, text: str, predicted: dict, corrected: dict, adapter: str | None = None) -> dict:
        """Store a confirmed or corrected record.  The caller has already validated ``corrected`` against the schema and the text."""
        predicted, corrected = ordered(predicted), ordered(corrected)
        changed = [k for k in KEYS if predicted.get(k) != corrected.get(k)]
        with self.engine.begin() as c:
            if (c.scalar(select(func.count()).select_from(corrections)) or 0) >= MAX_CORRECTIONS:
                raise Full(f"the corrections table holds its maximum of {MAX_CORRECTIONS} rows")
            new_id = c.execute(insert(corrections).values(
                ts=dt.datetime.now(dt.timezone.utc), text=text[:MAX_TEXT], adapter=adapter, predicted=json.dumps(predicted),
                corrected=json.dumps(corrected), agrees=not changed, fields_changed=",".join(changed))).inserted_primary_key[0]
        return {"id": int(new_id), "agrees": not changed, "fields_changed": changed}

    # ---------------------------------------------------------------- reading
    def stats(self, recent: int = 12) -> dict:
        """Aggregates for the site.  No request text exists to return, and correction texts are not exposed here."""
        day = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)
        r, k = requests.c, corrections.c
        with self.engine.connect() as c:
            total = c.scalar(select(func.count()).select_from(requests)) or 0
            by_endpoint = {e: n for e, n in c.execute(select(r.endpoint, func.count()).group_by(r.endpoint))}
            mined = c.execute(select(func.coalesce(func.sum(r.n_items), 0), func.coalesce(func.sum(r.n_incidents), 0)).where(r.endpoint == "mine")).one()
            n_evt = func.count().label("n")
            by_event = [{"evt": e, "n": n} for e, n in c.execute(select(r.evt, n_evt).where(r.evt.is_not(None)).group_by(r.evt).order_by(n_evt.desc(), r.evt).limit(8))]
            lat = sorted(x for (x,) in c.execute(select(r.latency_ms).where(r.endpoint == "extract").order_by(r.id.desc()).limit(500)))
            rows = c.execute(select(r.ts, r.endpoint, r.adapter, r.n_items, r.n_incidents, r.evt, r.confidence, r.relevance, r.latency_ms).order_by(r.id.desc()).limit(recent)).all()
            n_corr = c.scalar(select(func.count()).select_from(corrections)) or 0
            n_agree = c.scalar(select(func.count()).select_from(corrections).where(k.agrees.is_(True))) or 0
            fields = Counter(f for (s,) in c.execute(select(k.fields_changed).where(k.agrees.is_(False))) for f in s.split(",") if f)
            out = {
                "available": True, "kind": self.kind, "persistent": self.persistent,
                "requests": {"total": total, "last_24h": c.scalar(select(func.count()).select_from(requests).where(r.ts >= day)) or 0,
                             "since": _utc(c.scalar(select(func.min(r.ts)))), "by_endpoint": by_endpoint, "by_event": by_event,
                             "lines_mined": int(mined[0]), "incidents_mined": int(mined[1]),
                             "extract_latency_ms": {"p50": round(lat[len(lat) // 2], 2), "p95": round(lat[min(len(lat) - 1, int(len(lat) * 0.95))], 2), "n": len(lat)} if lat else None},
                "corrections": {"total": n_corr, "confirmed": n_agree, "corrected": n_corr - n_agree, "cap": MAX_CORRECTIONS,
                                "by_field": [{"field": f, "n": n} for f, n in sorted(fields.items(), key=lambda kv: (-kv[1], KEYS.index(kv[0]) if kv[0] in KEYS else 99))]},
                "recent": [{"ts": _utc(ts), "endpoint": ep, "adapter": ad, "n_items": ni, "n_incidents": nc, "evt": evt,
                            "confidence": cf, "relevance": rl, "latency_ms": round(ms, 2)} for ts, ep, ad, ni, nc, evt, cf, rl, ms in rows],
            }
        return out

    def export_corrections(self) -> list[dict]:
        """Every stored correction, oldest first.  For the owner (CLI), not for the public API."""
        with self.engine.connect() as c:
            return [{"id": i, "ts": _utc(ts), "text": text, "adapter": ad, "predicted": json.loads(p), "corrected": json.loads(q), "agrees": bool(a)}
                    for i, ts, text, ad, p, q, a in c.execute(select(corrections.c.id, corrections.c.ts, corrections.c.text, corrections.c.adapter,
                                                                     corrections.c.predicted, corrections.c.corrected, corrections.c.agrees).order_by(corrections.c.id))]


# -------------------------------------------------------------------- one shared instance, tolerant of an unreachable database
_live: LiveDB | None = None
_failed_at = 0.0
_guard = threading.Lock()


def get_live() -> LiveDB | None:
    """The shared LiveDB, or None while the database cannot be reached (retried once a minute).  Extraction never depends on it."""
    global _live, _failed_at
    with _guard:
        if _live is None and time.monotonic() - _failed_at > 60:
            try:
                _live = LiveDB()
            except Exception as e:   # wrong URL, database asleep or gone: the API keeps answering without a log
                _failed_at = time.monotonic()
                print(f"live database unavailable ({type(e).__name__}); requests are not being logged")
        return _live


def reset() -> None:
    """Forget the shared instance (tests)."""
    global _live, _failed_at
    with _guard:
        if _live is not None:
            _live.engine.dispose()
        _live, _failed_at = None, 0.0


class RateLimit:
    """At most ``n`` events per ``seconds`` for each key, kept in memory (one process serves the API)."""

    def __init__(self, n: int, seconds: float):
        self.n, self.seconds, self.hits, self.lock = n, seconds, {}, threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > 5000:   # forget keys that have gone quiet
                self.hits = {k: q for k, q in self.hits.items() if q and now - q[-1] < self.seconds}
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] >= self.seconds:
                q.popleft()
            if len(q) >= self.n:
                return False
            q.append(now)
            return True
