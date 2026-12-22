"""The live database (request log + corrections) and the endpoints that write to it.

Runs against SQLite always, and against PostgreSQL as well when SLUICE_TEST_PG names a throwaway
database, e.g.  SLUICE_TEST_PG=postgresql://user@localhost:5433/sluice_test pytest tests/test_live.py
"""
import os

import pytest
from sqlalchemy import func, select

from sluice import live

LOG = "<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110"
RIGHT = {"sub": "camera", "sev": "error", "comp": "exynos-is", "evt": "sensor_i2c_fail", "code": "-110", "dev": "imx766"}
BACKENDS = ["sqlite"] + (["postgresql"] if os.environ.get("SLUICE_TEST_PG") else [])


@pytest.fixture(params=BACKENDS)
def store(request, tmp_path):
    url = f"sqlite:///{tmp_path / 'live.db'}" if request.param == "sqlite" else os.environ["SLUICE_TEST_PG"]
    s = live.LiveDB(url)
    with s.engine.begin() as c:   # a shared Postgres database may hold rows from an earlier test
        c.execute(live.requests.delete())
        c.execute(live.corrections.delete())
    yield s
    s.engine.dispose()


def test_url_forms_hosts_hand_out():
    assert live.database_url("postgres://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert live.database_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert live.database_url("").startswith("sqlite:///")


def test_request_log_keeps_scores_and_never_text(store):
    result = {"record": RIGHT, "confidence": 0.97, "relevance": 0.99, "problems": [], "latency_ms": 11.5}
    store.log_request("extract", latency_ms=11.5, adapter=None, constrained=True, result=result)
    store.log_request("mine", latency_ms=800.0, n_items=120, n_incidents=9, adapter="audio")
    assert not any("text" in c.name for c in live.requests.columns), "the request log has no column that could hold log text"
    s = store.stats()
    assert s["kind"] == store.kind and s["persistent"] == (store.kind == "postgresql")
    assert s["requests"]["total"] == 2 and s["requests"]["last_24h"] == 2
    assert s["requests"]["by_endpoint"] == {"extract": 1, "mine": 1}
    assert s["requests"]["by_event"] == [{"evt": "sensor_i2c_fail", "n": 1}]
    assert (s["requests"]["lines_mined"], s["requests"]["incidents_mined"]) == (120, 9)
    assert s["requests"]["extract_latency_ms"] == {"p50": 11.5, "p95": 11.5, "n": 1}
    assert s["requests"]["since"].endswith("Z")
    assert [r["endpoint"] for r in s["recent"]] == ["mine", "extract"], "newest first"
    assert s["recent"][1]["evt"] == "sensor_i2c_fail" and s["recent"][0]["n_incidents"] == 9


def test_corrections_record_what_changed(store):
    a = store.add_correction(LOG, RIGHT, dict(RIGHT), None)
    assert a["agrees"] is True and a["fields_changed"] == []
    wrong = {**RIGHT, "evt": "request_timeout", "dev": "imx76"}
    b = store.add_correction(LOG, wrong, RIGHT, None)
    assert b["agrees"] is False and b["fields_changed"] == ["evt", "dev"] and b["id"] > a["id"]
    c = store.stats()["corrections"]
    assert (c["total"], c["confirmed"], c["corrected"]) == (2, 1, 1)
    assert {f["field"]: f["n"] for f in c["by_field"]} == {"evt": 1, "dev": 1}
    rows = store.export_corrections()
    assert [r["id"] for r in rows] == [a["id"], b["id"]] and rows[1]["corrected"] == RIGHT and rows[1]["text"] == LOG


def test_corrections_table_is_capped(store, monkeypatch):
    monkeypatch.setattr(live, "MAX_CORRECTIONS", 2)
    store.add_correction(LOG, RIGHT, RIGHT)
    store.add_correction(LOG, RIGHT, RIGHT)
    with pytest.raises(live.Full):
        store.add_correction(LOG, RIGHT, RIGHT)


def test_request_log_is_pruned_to_the_newest_rows(store, monkeypatch):
    for _ in range(7):
        store.log_request("extract", latency_ms=1.0)
    monkeypatch.setattr(live, "MAX_REQUEST_ROWS", 3)
    assert store.prune() == 4
    with store.engine.connect() as c:
        assert c.scalar(select(func.count()).select_from(live.requests)) == 3


def test_rate_limit():
    rl = live.RateLimit(2, 3600)
    assert rl.allow("a") and rl.allow("a") and not rl.allow("a") and rl.allow("b")


# ---------------------------------------------------------------- through the API
@pytest.fixture
def client(trained, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sluice import api
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SLUICE_LIVE_DB", str(tmp_path / "api-live.db"))
    monkeypatch.setattr(api, "FEEDBACK_LIMIT", live.RateLimit(50, 3600))
    live.reset()
    yield TestClient(api.app)
    live.reset()


def test_api_logs_requests_and_reports_them(client):
    assert client.get("/health").json()["live_database"] == {"kind": "sqlite", "persistent": False}
    assert client.get("/live/stats").json()["requests"]["total"] == 0
    assert client.post("/extract", json={"text": LOG}).json()["record"] == RIGHT
    client.post("/extract/batch", json={"texts": [LOG, LOG]})
    client.post("/mine", json={"text": LOG + "\n" + LOG})
    s = client.get("/live/stats").json()
    assert s["available"] and s["requests"]["by_endpoint"] == {"extract": 1, "batch": 1, "mine": 1}
    assert s["requests"]["by_event"][0] == {"evt": "sensor_i2c_fail", "n": 1}
    assert s["requests"]["lines_mined"] == 2 and LOG not in str(s)


def test_feedback_stores_only_valid_grounded_records(client):
    ok = client.post("/feedback", json={"text": LOG, "record": RIGHT})
    assert ok.status_code == 200 and ok.json()["agrees"] is True and ok.json()["stored_in"] == "sqlite"
    fixed = client.post("/feedback", json={"text": LOG, "record": {**RIGHT, "evt": "request_timeout", "code": ""}}).json()
    assert fixed["agrees"] is False and fixed["fields_changed"] == ["evt", "code"], "an emptied field counts as removed"
    invented = client.post("/feedback", json={"text": LOG, "record": {**RIGHT, "dev": "imx999"}})
    assert invented.status_code == 422 and "does not occur in the input" in invented.json()["detail"]
    off_schema = client.post("/feedback", json={"text": LOG, "record": {**RIGHT, "evt": "made_up"}})
    assert off_schema.status_code == 422
    assert client.post("/feedback", json={"text": "x" * 2001, "record": RIGHT}).status_code == 422
    c = client.get("/live/stats").json()["corrections"]
    assert (c["total"], c["confirmed"], c["corrected"]) == (2, 1, 1)


def test_feedback_is_rate_limited_per_address(client, monkeypatch):
    from sluice import api
    monkeypatch.setattr(api, "FEEDBACK_LIMIT", live.RateLimit(3, 3600))
    codes = [client.post("/feedback", json={"text": LOG, "record": RIGHT}, headers={"x-forwarded-for": "203.0.113.7"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert client.post("/feedback", json={"text": LOG, "record": RIGHT}, headers={"x-forwarded-for": "203.0.113.8"}).status_code == 200


def test_api_answers_when_the_live_database_is_unreachable(trained, monkeypatch):
    from fastapi.testclient import TestClient
    from sluice import api
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/none")
    live.reset()
    c = TestClient(api.app)
    assert c.post("/extract", json={"text": LOG}).json()["record"] == RIGHT
    assert c.get("/live/stats").json() == {"available": False, "kind": "postgresql", "persistent": True}
    assert c.post("/feedback", json={"text": LOG, "record": RIGHT}).status_code == 503
    live.reset()


def test_cli_feedback_export(tmp_path, monkeypatch, capsys):
    import json
    from sluice.cli import main
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SLUICE_LIVE_DB", str(tmp_path / "cli-live.db"))
    live.LiveDB().add_correction(LOG, RIGHT, RIGHT)
    main(["feedback", "export"])
    row = json.loads(capsys.readouterr().out.strip())
    assert row["corrected"] == RIGHT and row["text"] == LOG and row["agrees"] is True
