"""Whole-log mode: the line scan, the verdict logic and the scoring, without a model."""
from sluice import datagen
from sluice.mine import candidates, mine, score

LOG = """09-22 20:13:11.100  1200  1300 I ActivityManager: Displayed com.example/.Main
09-22 20:13:11.200  1200  1300 E CameraService: something broke
W/AudioFlinger(  412): write blocked for 85 ms
D/Zygote(  100): fork
<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed
<6>[ 5739.400000] usb 1-1: new high-speed USB device
<4>[ 5740.000000] thermal: throttling
plain text line with ERROR in it
"""


def test_candidates_are_warning_or_worse_in_three_formats():
    assert [n for n, _ in candidates(LOG)] == [2, 3, 5, 7]
    assert candidates("") == [] and candidates("no levels here\n") == []


def test_candidates_survive_windows_line_endings():
    assert [n for n, _ in candidates(LOG.replace("\n", "\r\n"))] == [2, 3, 5, 7]
    assert not candidates(LOG.replace("\n", "\r\n"))[0][1].endswith("\r")


def _fake(line):
    rel = 0.9 if "CameraService" in line or "exynos" in line else 0.1
    return {"record": {"sub": "camera", "sev": "error", "evt": "x"}, "confidence": 0.8, "relevance": rel}


def test_mine_applies_the_threshold():
    res = mine(_fake, LOG, threshold=0.5)
    assert res["lines"] == 8 and res["candidates"] == 4 and res["incidents"] == 2
    assert [r["line"] for r in res["rows"] if r["incident"]] == [2, 5]
    assert mine(_fake, LOG, threshold=None)["incidents"] == 4  # no gate: everything is kept
    assert res["truncated"] is False and res["examined"] == 4


def test_mine_limit_caps_the_work_and_says_so():
    res = mine(_fake, LOG, threshold=0.5, limit=2)
    assert res["candidates"] == 4 and res["examined"] == 2 and res["truncated"] is True
    assert [r["line"] for r in res["rows"]] == [2, 3]


def test_score_counts_detection_and_exactness_separately():
    res = mine(_fake, LOG, threshold=0.5)
    truth = [{"line": 2, "record": {"sub": "camera", "sev": "error", "evt": "x"}}, {"line": 7, "record": {"sub": "display", "sev": "warn", "evt": "y"}}]
    sc = score(res, truth)
    assert (sc["labelled"], sc["reported"], sc["true_positives"]) == (2, 2, 1)
    assert sc["precision"] == 0.5 and sc["recall"] == 0.5 and sc["exact_on_found"] == 1.0 and sc["end_to_end"] == 0.5


def test_generated_log_labels_point_at_candidate_lines():
    text, truth = datagen.Generator(7).log_file(200)
    lines = text.splitlines()
    assert len(lines) == 200 and truth
    cand = dict(candidates(text))
    for t in truth:
        assert t["line"] in cand, "a labelled incident must be at warning level or worse"
        for k in ("comp", "code", "dev"):
            if k in t["record"]:
                assert t["record"][k] in lines[t["line"] - 1]
    assert len(cand) > len(truth), "the log must also contain other components' warnings and errors"
