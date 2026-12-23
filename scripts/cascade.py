"""Cascade: Sluice answers first; only the inputs it is least sure about go to the fine-tuned LLM.

Reads Sluice's stored predictions (confidence and correctness per test incident) from the evaluation database and
the fine-tuned LLM's verdict on the same incidents from web/data/llm_followup.json (three seeds, written by
notebooks/followup.ipynb).  Stores the run `cascade`.  Nothing is fitted here: the curve is every possible
confidence threshold, and the table uses round thresholds fixed in advance.

    python scripts/cascade.py
    python scripts/cascade.py --from ~/Downloads/sluice_followup.json     # first take in the file the notebook downloads
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sluice import db  # noqa: E402
from sluice.stats import bootstrap_ci  # noqa: E402

THRESHOLDS = (0.5, 0.8, 0.9, 0.95, 0.99)
SHARES = [i / 20 for i in range(21)]


def analyse(con, follow: dict) -> dict:
    runs = [r for r in follow["runs"] if "per_sample" in r]
    out = {"model": follow["model"], "seeds": [r["seed"] for r in runs], "n_eval": follow["n_eval"], "thresholds": list(THRESHOLDS), "shares": SHARES, "splits": {},
           "llm_seeds": {}, "speed": follow.get("speed")}
    for split in runs[0]["per_sample"]:
        ids = [row[0] for row in runs[0]["per_sample"][split]]
        assert all([row[0] for row in r["per_sample"][split]] == ids for r in runs), "every seed was scored on the same incidents"
        got = {i: (c, e) for i, c, e in con.execute(f"SELECT sample_id, conf, exact FROM predictions WHERE run_id = 'base' AND sample_id IN ({','.join('?' * len(ids))})", ids)}
        conf, sluice = np.array([got[i][0] for i in ids]), np.array([got[i][1] for i in ids], float)
        llm = np.array([[row[1] for row in r["per_sample"][split]] for r in runs], float)          # seeds x incidents
        order = np.argsort(conf, kind="stable")                                                     # least confident first
        curve = []
        for share in SHARES:
            sent = np.zeros(len(ids), bool); sent[order[:int(round(share * len(ids)))]] = True
            curve.append(round(float(np.where(sent, llm, sluice).mean()), 4))                       # mean over seeds and incidents
        table = []
        for t in THRESHOLDS:
            sent = conf < t
            mixed = np.where(sent, llm.mean(0), sluice)                                             # per incident, averaged over seeds
            lo, hi = bootstrap_ci(mixed)[1:]
            table.append({"threshold": t, "sent": round(float(sent.mean()), 4), "exact": round(float(mixed.mean()), 4), "lo": round(lo, 4), "hi": round(hi, 4),
                          "sluice_wrong_caught": round(float(sent[sluice == 0].mean()), 4) if (sluice == 0).any() else None})
        per_seed = [round(float(x), 4) for x in llm.mean(1)]
        out["splits"][split] = {"n": len(ids), "sluice": round(float(sluice.mean()), 4), "llm_mean": round(float(llm.mean()), 4), "llm_min": min(per_seed), "llm_max": max(per_seed),
                                "curve": curve, "table": table,
                                "diff_mean": round(float(llm.mean() - sluice.mean()), 4), "diff_per_seed": [round(float(x - sluice.mean()), 4) for x in llm.mean(1)]}
        out["llm_seeds"][split] = {"exact": per_seed, "valid": [r["splits"][split]["valid"] for r in runs], "invented": [r["splits"][split]["invented"] for r in runs]}
    out["train_minutes"] = [r["train_minutes"] for r in runs]
    return out


def take(path: Path, site_file: Path, samples_file: Path) -> None:
    """Split the file notebooks/followup.ipynb downloads into the part that is published and the part that is not.

    The LLM's verdict on every test incident goes to web/data/llm_followup.json.  The samples of the real phone log go
    to artifacts/external/, which is not committed: the log is free for research use and is not this project's to republish."""
    d = json.loads(Path(path).read_text())
    real = d.pop("real_log", None)
    for r in d.get("runs", []):
        r.pop("outputs", None)                    # the LLM's raw answers for one seed; the verdicts are what is used
    site_file.write_text(json.dumps(d))
    if real:
        samples_file.parent.mkdir(parents=True, exist_ok=True)
        samples_file.write_text(json.dumps(real))


def main():
    ap = argparse.ArgumentParser(description="Cascade of Sluice and the fine-tuned LLM, from their stored answers.")
    ap.add_argument("--from", dest="source", help="the sluice_followup.json that notebooks/followup.ipynb downloads; it is split and stored first")
    args = ap.parse_args()
    site_file = ROOT / "web" / "data" / "llm_followup.json"
    if args.source:
        take(Path(args.source).expanduser(), site_file, ROOT / "artifacts" / "external" / "real_samples.json")
    if not site_file.exists():
        raise SystemExit("Run notebooks/followup.ipynb on a GPU first, then  python scripts/cascade.py --from <the file it downloads>")
    con = db.connect()
    follow = json.loads(site_file.read_text())
    if follow.get("status") != "ok":
        raise SystemExit("web/data/llm_followup.json is not a real run of notebooks/followup.ipynb")
    m = analyse(con, follow)
    db.start_run(con, "cascade", "pipeline", {"first": "Sluice (run base), stored predictions", "second": f"{m['model']} fine-tuned with LoRA, seeds {m['seeds']}",
                                              "rule": "send an incident to the LLM when Sluice's confidence is below the threshold", "thresholds": "fixed in advance; nothing fitted"},
                 "Cascade of Sluice and a fine-tuned LLM on the same 300 incidents per test set. LLM verdicts from notebooks/followup.ipynb.")
    db.update_metrics(con, "cascade", m)
    for split, x in m["splits"].items():
        print(f"{split:11s} Sluice {x['sluice']:.1%}  LLM {x['llm_mean']:.1%} ({x['llm_min']:.1%} to {x['llm_max']:.1%})  " +
              "  ".join(f"conf<{r['threshold']}: send {r['sent']:.0%} -> {r['exact']:.1%}" for r in x["table"]))
        print("            curve at 0/10/20/30/50/100% sent:", [f"{x['curve'][i]:.1%}" for i in (0, 2, 4, 6, 10, 20)])


if __name__ == "__main__":
    main()
