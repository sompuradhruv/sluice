import json

from sluice import db


def test_metric_views_do_the_arithmetic(tmp_path):
    con = db.connect(tmp_path / "t.db")
    gold = [{"sub": "camera", "sev": "error", "evt": "frame_drop", "n": "3"},
            {"sub": "codec", "sev": "warn", "evt": "bitstream_error", "codec": "hevc"},
            {"sub": "display", "sev": "fatal", "evt": "te_timeout", "ms": "40"}]
    pred = [gold[0],                                                                  # exact
            {"sub": "codec", "sev": "warn", "evt": "bitstream_error", "codec": "avc"},  # wrong codec
            {"sub": "display", "sev": "fatal", "evt": "te_timeout", "n": "40"}]        # ms missing, n spurious
    for i, g in enumerate(gold):
        con.execute("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (i + 1, "test_id", g["sub"], g["evt"], "kernel", "t", 0, 0, 0, 5, "x", json.dumps(g), "v1"))
    db.start_run(con, "r", "base", {})
    db.insert_predictions(con, "r", [(i + 1, json.dumps(p), int(p == g), 1, 0, 0.9, 1.0) for i, (p, g) in enumerate(zip(pred, gold))])
    m = con.execute("SELECT * FROM run_split_metrics WHERE run_id='r'").fetchone()
    assert m["n"] == 3 and abs(m["exact_match"] - 1 / 3) < 1e-3
    f = {r["field"]: (r["tp"], r["fp"], r["fn"]) for r in con.execute("SELECT * FROM field_counts WHERE run_id='r'")}
    assert f["sub"] == (3, 0, 0) and f["codec"] == (0, 1, 1) and f["ms"] == (0, 0, 1) and f["n"] == (1, 1, 0)
    tp, fp, fn = (sum(v[i] for v in f.values()) for i in range(3))
    micro = con.execute("SELECT f1 FROM micro_f1 WHERE run_id='r'").fetchone()[0]
    assert abs(micro - 2 * tp / (2 * tp + fp + fn)) < 1e-3
