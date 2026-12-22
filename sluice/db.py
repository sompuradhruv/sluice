"""SQLite store for everything the project measures.

One file holds the labelled data (train / val / test splits), every run's
configuration and metrics, per-sample predictions and training curves.  The
numbers in the README and on the site are SQL queries over this file, so a
result can always be traced back to the rows that produced it.

The schema lives in ``schema.sql`` so the browser build (sql.js) and Python
create identical databases.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from .schema import ordered

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
DEFAULT_DB = Path(__file__).resolve().parent.parent / "artifacts" / "sluice.db"
DATASET_VERSION = "v1"


def connect(path: str | Path = DEFAULT_DB) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=180)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_PATH.read_text())
    return con


def insert_samples(con, samples, n_tokens) -> None:
    rows = [
        (s.meta["split"], s.meta["sub"], s.meta["evt"], s.meta["fmt"], s.meta["template"], int(s.meta["ood"]),
         int(s.meta["noisy"]), s.meta["distractors"], n, s.text, json.dumps(ordered(s.record)), DATASET_VERSION)
        for s, n in zip(samples, n_tokens)
    ]
    con.executemany(
        "INSERT INTO samples(split,subsystem,event,format,template,is_ood,is_noisy,distractors,n_tokens,text,label,dataset_version)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()


def load_split(con, split: str) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM samples WHERE split=? ORDER BY id", (split,)).fetchall()


def start_run(con, run_id: str, kind: str, config: dict, notes: str = "") -> None:
    con.execute("DELETE FROM runs WHERE run_id=?", (run_id,))
    con.execute("DELETE FROM predictions WHERE run_id=?", (run_id,))
    con.execute("DELETE FROM train_log WHERE run_id=?", (run_id,))
    con.execute("INSERT INTO runs(run_id,kind,created_at,config,metrics,notes) VALUES (?,?,?,?,?,?)",
                (run_id, kind, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), json.dumps(config), "{}", notes))
    con.commit()


def ensure_run(con, run_id: str, kind: str, config: dict, notes: str = "") -> None:
    if not con.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone():
        start_run(con, run_id, kind, config, notes)


def update_metrics(con, run_id: str, metrics: dict) -> None:
    cur = json.loads(con.execute("SELECT metrics FROM runs WHERE run_id=?", (run_id,)).fetchone()[0])
    cur.update(metrics)
    con.execute("UPDATE runs SET metrics=? WHERE run_id=?", (json.dumps(cur), run_id))
    con.commit()


def log_step(con, run_id, step, loss, lr, val_exact=None, elapsed_s=None) -> None:
    con.execute("INSERT OR REPLACE INTO train_log(run_id,step,loss,lr,val_exact,elapsed_s) VALUES (?,?,?,?,?,?)",
                (run_id, step, loss, lr, val_exact, elapsed_s))
    con.commit()


def insert_predictions(con, run_id: str, rows: list[tuple]) -> None:
    """rows: (sample_id, pred_json, exact, valid, hallucinated, conf, latency_ms)"""
    con.executemany(
        "INSERT OR REPLACE INTO predictions(run_id,sample_id,pred,exact,valid,hallucinated,conf,latency_ms) VALUES (?,?,?,?,?,?,?,?)",
        [(run_id, *r) for r in rows])
    con.commit()
