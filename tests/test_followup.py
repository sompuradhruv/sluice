"""Follow-up results: the gate refitted with real lines, the cascade, and the real log's own multimedia messages."""
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

LOGCAT = re.compile(r"\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}\s+\d+\s+\d+ [VDIWEF] ")   # the head of a line of the real log


def metrics(run):
    con = sqlite3.connect(ROOT / "artifacts" / "sluice.db")
    row = con.execute("SELECT metrics FROM runs WHERE run_id = ?", (run,)).fetchone()
    return json.loads(row[0]) if row else None


def fake_log(n=3000, seed=1):
    rnd = random.Random(seed)
    comps = ["ActivityManager", "SDK     ", "CameraService", "AudioTrack", "Thermal-daemon", "wpa_supplicant", "libteec ", "PowerManagerService", "Vold"]
    return "\n".join(f"12-17 19:{i % 60:02d}:{i % 60:02d}.{i % 1000:03d}  {600 + i % 9:4d} {2000 + i % 7:5d} {rnd.choice('WEID')} {rnd.choice(comps)}: "
                     f"{rnd.choice(['probe', 'stream', 'buffer', 'timeout'])} stage failed value {rnd.randint(0, 99999)} rc=-{i % 3}" for i in range(n))


# ---- the sampler: what the gate may learn from and what it is tested on never overlap --------------------------------
def test_sampler_fits_on_early_lines_of_some_components_and_tests_on_later_lines():
    import real_logs as R
    s = R.real_log_samples(fake_log(), fit_max=1000, test_n=200)
    half = s["half"]
    assert s["fit"] and s["test"] and s["media"]
    assert all(r["n"] <= half and not R.held(r["c"]) for r in s["fit"]), "fitting lines: first half of the log, first group of components"
    assert len({(r["c"], R.shape(r["t"])) for r in s["fit"]}) == len(s["fit"]), "one example per distinct message"
    assert all(r["n"] > half for r in s["test"]) and len(s["test"]) <= 200, "test lines: second half of the log"
    assert {r["held"] for r in s["test"]} == {0, 1}, "the test has components the fit saw and components it never saw"
    assert all(R.MEDIA.search(r["c"]) for r in s["media"])
    assert all(r["c"] == r["c"].strip() for r in s["test"]), "a tag padded with spaces is read without the padding"


def test_gate_never_fits_or_counts_false_alarms_on_multimedia_components(tmp_path):
    import real_logs as R
    from sluice import gate
    s = R.real_log_samples(fake_log(), fit_max=1000, test_n=300)
    s["source"] = "synthetic"
    path = tmp_path / "samples.json"
    path.write_text(json.dumps(s))
    real = gate.real_samples(path)
    assert real["fit"] and all(isinstance(t, str) for t in real["fit"])
    assert not any(re.search(r" [WE] (CameraService|AudioTrack)", t) for t in real["fit"])
    assert not any(gate.MEDIA.search(r["c"]) for r in real["test"]) and all(gate.MEDIA.search(r["c"]) for r in real["media_test"])
    assert len(real["test"]) + len(real["media_test"]) == len(s["test"])


def test_real_eval_reports_rates_for_seen_and_unseen_components(tmp_path):
    import real_logs as R
    from sluice import gate
    from sluice.runtime_np import NumpyModel
    s = R.real_log_samples(fake_log(900), fit_max=1000, test_n=60)
    s["source"] = "synthetic"
    (tmp_path / "s.json").write_text(json.dumps(s))
    real = gate.real_samples(tmp_path / "s.json")
    model = NumpyModel.load(ROOT / "web" / "model.json")
    never = dict(model.gate, threshold=2.0)          # a gate nothing can pass
    out = gate.real_eval(model, {"shipped": model.gate, "never": never}, real)
    assert out["n"] == len(real["test"]) == out["n_seen_components"] + out["n_unseen_components"]
    assert 0 <= out["n_seen_components_new_messages"] <= out["n_seen_components"]
    assert out["never"]["kept"] == 0 and out["never"]["false_alarm_rate"] == 0
    for k in ("false_alarm_rate", "false_alarm_rate_seen_components", "false_alarm_rate_unseen_components"):
        assert 0 <= out["shipped"][k] <= 1
    assert out["shipped"]["kept"] == sum(c["kept"] for c in out["shipped"]["worst_components"]) or len(out["shipped"]["worst_components"]) == 6


def test_refit_is_refused_when_the_real_samples_are_missing(monkeypatch, tmp_path):
    """The shipped gate was fitted with real lines; refitting without them would silently ship a worse gate."""
    from sluice import gate
    if not json.loads((ROOT / "artifacts" / "gate.json").read_text())["base"]["metrics"].get("real_negatives"):
        pytest.skip("this copy's gate was fitted on generated lines only")
    monkeypatch.setattr(sys, "argv", ["gate", "--real", str(tmp_path / "missing.json")])
    with pytest.raises(SystemExit) as e:
        gate.main()
    assert "real_logs.py --full" in str(e.value)


def test_shipped_gate_is_the_refitted_one_and_did_better_on_real_lines():
    g = json.loads((ROOT / "artifacts" / "gate.json").read_text())["base"]
    real = g["metrics"].get("real")
    if not real:
        pytest.skip("the gate has not been scored on real lines in this copy")
    model = json.loads((ROOT / "web" / "model.json").read_text())
    assert model["gate"] == g["gate"], "the gate in the exported model is the one that was scored"
    first = json.loads((ROOT / "artifacts" / "gate_v1.json").read_text())["base"]["gate"]
    assert first["w"] != g["gate"]["w"]
    a, b = real["generated_only"], real["with_real_lines"]
    assert a["threshold"] == first["threshold"] and b["threshold"] == g["gate"]["threshold"]
    assert b["kept"] < a["kept"] and b["false_alarm_rate"] == round(b["kept"] / real["n"], 4)
    assert metrics("gate")["base"]["real"] == real, "the database holds the same figures as the gate file"


# ---- the cascade ----------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def cascade():
    m = metrics("cascade")
    if not m:
        pytest.skip("scripts/cascade.py has not been run for this copy")
    return m


def test_cascade_ends_at_each_model_alone_and_sends_more_as_the_threshold_rises(cascade):
    for split, x in cascade["splits"].items():
        assert x["curve"][0] == x["sluice"], "nothing handed over: Sluice alone"
        assert abs(x["curve"][-1] - x["llm_mean"]) < 1e-4, "everything handed over: the LLM alone"
        sent = [r["sent"] for r in x["table"]]
        assert sent == sorted(sent)
        assert all(r["lo"] <= r["exact"] <= r["hi"] for r in x["table"])
        assert x["llm_min"] <= x["llm_mean"] <= x["llm_max"]


def test_cascade_table_can_be_recomputed_from_the_stored_answers(cascade):
    follow = json.loads((ROOT / "web" / "data" / "llm_followup.json").read_text())
    runs = [r for r in follow["runs"] if "per_sample" in r]
    assert [r["seed"] for r in runs] == cascade["seeds"]
    con = sqlite3.connect(ROOT / "artifacts" / "sluice.db")
    for split in ("test_final", "test_noisy"):
        ids = [row[0] for row in runs[0]["per_sample"][split]]
        got = dict((i, (c, e)) for i, c, e in con.execute(f"SELECT sample_id, conf, exact FROM predictions WHERE run_id = 'base' AND sample_id IN ({','.join('?' * len(ids))})", ids))
        llm = np.mean([[row[1] for row in r["per_sample"][split]] for r in runs], axis=0)
        for row in cascade["splits"][split]["table"]:
            mixed = [llm[k] if got[i][0] < row["threshold"] else got[i][1] for k, i in enumerate(ids)]
            assert abs(np.mean(mixed) - row["exact"]) < 1e-4
            assert abs(np.mean([got[i][0] < row["threshold"] for i in ids]) - row["sent"]) < 1e-4


def test_notebook_file_is_split_into_a_published_part_and_a_private_part(tmp_path):
    import cascade as C
    line = "12-17 19:31:36.905  3218  6115 E SomeTag: something failed rc=-5"
    src = {"status": "ok", "n_eval": 2, "real_log": {"source": "x", "fit": [{"n": 1, "c": "SomeTag", "t": line}], "test": [], "media": []},
           "runs": [{"seed": 0, "per_sample": {"test_final": [[1, 1, 1, 0, 0], [2, 0, 1, 0, 0]]}, "outputs": {"test_final": ["{}", "{}"]}}]}
    (tmp_path / "down.json").write_text(json.dumps(src))
    C.take(tmp_path / "down.json", tmp_path / "site.json", tmp_path / "private" / "samples.json")
    site = (tmp_path / "site.json").read_text()
    assert "real_log" not in json.loads(site) and "outputs" not in json.loads(site)["runs"][0] and not LOGCAT.search(site)
    assert json.loads(site)["runs"][0]["per_sample"] == src["runs"][0]["per_sample"]
    assert json.loads((tmp_path / "private" / "samples.json").read_text())["fit"][0]["t"] == line


def test_followup_file_holds_verdicts_and_no_text_of_the_real_log():
    path = ROOT / "web" / "data" / "llm_followup.json"
    if not path.exists():
        pytest.skip("notebooks/followup.ipynb has not been run for this copy")
    raw = path.read_text()
    d = json.loads(raw)
    assert d["status"] == "ok" and "real_log" not in d and not LOGCAT.search(raw)
    for r in d["runs"]:
        assert "outputs" not in r
        for rows in r.get("per_sample", {}).values():
            assert all(len(row) == 5 and isinstance(row[0], int) for row in rows)


# ---- the real log's multimedia messages ------------------------------------------------------------------------------
def test_labels_use_known_events_and_quote_only_the_failures():
    from sluice import datagen
    d = json.loads((ROOT / "artifacts" / "real_media_labels.json").read_text())
    labels = d["labels"]
    assert "Loghub" in d["source"] and len({l["n"] for l in labels}) == len(labels)
    assert {l["label"] for l in labels} <= {"not_a_failure", "failure_other_kind", "failure_known_kind", "unclear"}
    events = {f"{sub}/{evt}" for sub in datagen.BASE_SUBS + ("audio",) for evt in datagen.events_of(sub)}
    for l in labels:
        if l["label"] == "failure_known_kind":
            assert l["event"] in events
        else:
            assert "event" not in l
        if "message" in l:
            assert l["label"].startswith("failure") and len(l["message"]) <= 160 and not LOGCAT.search(l["message"]), "short excerpts of failure messages only"


def test_real_media_run_counts_what_the_label_file_holds():
    m = metrics("real-media")
    if not m:
        pytest.skip("scripts/real_media.py has not been run for this copy")
    labels = json.loads((ROOT / "artifacts" / "real_media_labels.json").read_text())["labels"]
    for name, b in m["by_label"].items():
        mine = [l for l in labels if l["label"] == name]
        assert b["messages"] == len(mine) and b["lines"] == sum(l["lines"] for l in mine)
    assert m["messages"] == len(labels) and m["known_kind_summary"]["messages"] == m["by_label"]["failure_known_kind"]["messages"]
    assert sum(b["kept_messages"] for b in m["by_label"].values()) == len(m["kept"])


def test_the_real_log_itself_is_not_in_the_repository():
    assert "artifacts/external/" in (ROOT / ".gitignore").read_text().split()
    for path in (ROOT / "artifacts").glob("*.json"):
        assert not LOGCAT.search(path.read_text()), path.name


# ---- the site's fixed sentences agree with the measurements ----------------------------------------------------------
def test_sentences_on_the_site_match_the_numbers():
    app, guide = (ROOT / "web" / "app.js").read_text(), (ROOT / "web" / "guide.js").read_text()
    gate, media, casc = metrics("gate"), metrics("real-media"), metrics("cascade")
    if not (gate and gate["base"].get("real") and media and casc):
        pytest.skip("the follow-up runs are not all in this copy")
    r = gate["base"]["real"]
    a, b = r["generated_only"], r["with_real_lines"]
    assert r["log_lines"] > 1.5e6 and "over 1.5 million lines" in app
    assert "about one unrelated error line in sixty" in app and 55 <= 1 / a["false_alarm_rate"] <= 70
    assert "about one in a hundred" in app and 90 <= 1 / b["false_alarm_rate"] <= 115
    assert "about 3% of error lines from components it has no examples of" in app and 0.025 <= b["false_alarm_rate_unseen_components"] < 0.035
    k = media["known_kind_summary"]
    assert "It found none of the six real failures it has a name for." in app and "it set aside every real failure it could have named" in app and (k["messages"], k["kept"]) == (6, 0)
    noisy = next(x for x in casc["splits"]["test_noisy"]["table"] if x["threshold"] == 0.8)
    assert "one request in ten" in guide and 0.08 <= noisy["sent"] <= 0.12 and noisy["exact"] >= casc["splits"]["test_noisy"]["llm_mean"] - 0.005
    # the slider on the LLM page reads this curve: one accuracy for each share of requests handed over, none to all
    for split in casc["splits"].values():
        assert len(split["curve"]) == len(casc["shares"]) and split["curve"][0] == split["sluice"] and abs(split["curve"][-1] - split["llm_mean"]) < 1e-9
    assert "every time I trained it" in guide and all(v > casc["splits"]["test_final"]["sluice"] + 0.1 for v in casc["llm_seeds"]["test_final"]["exact"])
    held = casc["splits"]
    first = json.loads((ROOT / "web" / "data" / "llm_comparison.json").read_text())["splits"]
    gains = [first[s]["llm_finetuned"]["exact"] - first[s]["sluice"]["exact"][0] for s in ("test_final", "test_fresh", "test_ood")]
    assert "20 to 43 points more accurate on the held-out sets" in app and (round(100 * min(gains)), round(100 * max(gains))) == (20, 43) and held
