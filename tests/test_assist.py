"""The hosted language model: off by default, limited, and never trusted without a check.

No test here reaches a real service.  ``assist._post`` is replaced by a stand-in that answers the way an
OpenAI-compatible service does.
"""
import json
import urllib.error

import pytest

from sluice import assist, live

LOG = "<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110"
RIGHT = {"sub": "camera", "sev": "error", "comp": "exynos-is", "evt": "sensor_i2c_fail", "code": "-110", "dev": "imx766"}
KEY = "test-key-not-a-real-one"


def reply(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


@pytest.fixture
def client(trained, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sluice import api
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SLUICE_LIVE_DB", str(tmp_path / "api-live.db"))
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    for name, lim in (("LLM_ADDRESS_LIMIT", live.RateLimit(50, 60)), ("LLM_MINUTE_LIMIT", live.RateLimit(50, 60)), ("LLM_DAY_LIMIT", live.RateLimit(50, 86400))):
        monkeypatch.setattr(api, name, lim)
    live.reset()
    yield TestClient(api.app)
    live.reset()


@pytest.fixture
def model(monkeypatch):
    """Switch the language model on, with a stand-in service.  ``model.answers`` is what it will say next; ``model.calls`` what it was sent."""
    class Stand:
        answers, calls = [], []

    def fake_post(url, key, body):
        Stand.calls.append({"url": url, "key": key, "body": body})
        a = Stand.answers.pop(0) if len(Stand.answers) > 1 else Stand.answers[0]
        if isinstance(a, Exception):
            raise a
        return reply(a)

    Stand.answers, Stand.calls = [json.dumps(RIGHT)], []
    monkeypatch.setenv("LLM_API_KEY", KEY)
    monkeypatch.setattr(assist, "_post", fake_post)
    return Stand


def busy():
    return urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", {}, None)


def test_off_unless_the_server_has_a_key(client):
    assert client.get("/health").json()["llm"] == {"enabled": False}
    assert client.post("/second-opinion", json={"text": LOG}).status_code == 503
    assert client.post("/ask", json={"question": "how accurate is it?"}).status_code == 503


def test_health_names_the_model_and_never_the_key(client, model):
    h = client.get("/health").json()
    assert h["llm"] == {"enabled": True, "model": "openai/gpt-oss-20b", "provider": "api.groq.com"} and KEY not in json.dumps(h)


def test_second_opinion_is_checked_against_the_schema_and_the_text(client, model):
    model.answers = ["Here is the record:\n```json\n" + json.dumps(RIGHT) + "\n```"]
    out = client.post("/second-opinion", json={"text": LOG}).json()
    assert out["record"] == RIGHT and out["problems"] == [] and out["invented"] == [] and out["model"] == "openai/gpt-oss-20b"
    sent = model.calls[-1]
    assert sent["url"].endswith("/chat/completions") and sent["key"] == KEY and LOG in sent["body"]["messages"][-1]["content"]
    # a value that is not in the text, an event from the wrong part of the device, and a field that does not exist
    model.answers = [json.dumps({**RIGHT, "dev": "ov13b10", "evt": "vsync_missed", "mood": "bad"})]
    out = client.post("/second-opinion", json={"text": LOG}).json()
    assert out["invented"] == ["dev"] and "mood" not in out["record"]
    assert any("does not occur in the input" in p for p in out["problems"]) and any("belongs to" in p for p in out["problems"]) and any("unknown field" in p for p in out["problems"])
    model.answers = ["I cannot help with that."]
    assert client.post("/second-opinion", json={"text": LOG}).status_code == 503


def test_a_busy_model_falls_back_to_the_next_and_then_says_so(client, model, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "first, second")
    model.answers = [busy(), json.dumps(RIGHT)]
    out = client.post("/second-opinion", json={"text": LOG}).json()
    assert out["model"] == "second" and [c["body"]["model"] for c in model.calls] == ["first", "second"]
    model.answers = [busy()]
    r = client.post("/second-opinion", json={"text": LOG})
    assert r.status_code == 429
    model.answers = [urllib.error.HTTPError("https://example.invalid", 401, "Unauthorized", {}, None)]
    r = client.post("/second-opinion", json={"text": LOG})
    assert r.status_code == 503 and KEY not in r.text


def test_a_service_that_rejects_the_newer_request_form_is_asked_in_the_older_one(client, model):
    model.answers = [urllib.error.HTTPError("https://example.invalid", 400, "Bad Request", {}, None), "<think>maybe {\"sub\": \"codec\"}?</think>\n" + json.dumps(RIGHT)]
    out = client.post("/second-opinion", json={"text": LOG}).json()
    first, second = (c["body"] for c in model.calls)
    assert out["record"] == RIGHT, "what the model thought aloud is not its answer"
    assert first["model"] == second["model"] and "max_completion_tokens" in first and "max_tokens" in second and "reasoning_effort" not in second


def test_this_servers_own_limits_stop_calls_before_they_are_made(client, model, monkeypatch):
    from sluice import api
    monkeypatch.setattr(api, "LLM_ADDRESS_LIMIT", live.RateLimit(2, 60))
    codes = [client.post("/second-opinion", json={"text": LOG}).status_code for _ in range(3)]
    assert codes == [200, 200, 429] and len(model.calls) == 2
    monkeypatch.setattr(api, "LLM_ADDRESS_LIMIT", live.RateLimit(50, 60))
    monkeypatch.setattr(api, "LLM_DAY_LIMIT", live.RateLimit(1, 86400))
    codes = [client.post("/ask", json={"question": "how accurate is it?"}).status_code for _ in range(2)]
    assert codes[1] == 429 and len(model.calls) == 3
    assert client.post("/second-opinion", json={"text": "x" * (assist.MAX_TEXT + 1)}).status_code == 422


def test_a_question_becomes_one_read_only_query(client, model):
    model.answers = ["```sql\nSELECT split, exact_match FROM run_split_metrics WHERE run_id = 'base' AND split LIKE 'test%' ORDER BY exact_match DESC;\n```"]
    out = client.post("/ask", json={"question": "How accurate is it on each test?"}).json()
    assert out["columns"] == ["split", "exact_match"] and out["rows"][0][0] == "test_id" and out["sql"].lower().startswith("select") and ";" not in out["sql"]
    assert "run_split_metrics" in model.calls[-1]["body"]["messages"][0]["content"]
    # nothing but a single SELECT ever reaches the database, and the database is opened read-only
    model.answers = ["SELECT 1 AS one; DROP TABLE samples"]
    assert client.post("/ask", json={"question": "drop the samples table"}).json()["rows"] == [[1]]
    model.answers = ["DROP TABLE samples"]
    assert client.post("/ask", json={"question": "drop the samples table"}).status_code == 503
    model.answers = ["WITH gone AS (SELECT 1) DELETE FROM samples"]
    r = client.post("/ask", json={"question": "delete everything"})
    assert r.status_code == 422 and r.json()["detail"]["sql"].startswith("WITH")
    assert client.post("/sql", json={"sql": "SELECT COUNT(*) FROM samples"}).json()["rows"][0][0] > 1000


def test_calls_are_logged_without_their_text(client, model):
    client.post("/second-opinion", json={"text": LOG})
    model.answers = ["SELECT 1 AS one"]
    client.post("/ask", json={"question": "a private question"})
    s = client.get("/live/stats").json()
    assert s["requests"]["by_endpoint"] == {"second-opinion": 1, "ask": 1} and LOG not in str(s) and "private" not in str(s)


def test_the_prompts_carry_the_schema_and_two_checked_examples():
    from sluice.schema import BASE, validate
    prompt = assist.record_prompt()
    assert all(e in prompt for evts in BASE.events.values() for e in evts)
    for text, record in assist.EXAMPLES:
        assert text in prompt and validate(record, BASE, source=text) == []
    assert all(t in assist.sql_prompt() for t in ("samples(", "predictions(", "run_split_metrics(", "field_f1(", "test_final"))
