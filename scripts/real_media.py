"""What Sluice does with the real log's own multimedia messages.

Reads the hand labels in artifacts/real_media_labels.json and the log samples written by
`python scripts/real_logs.py --full` (or notebooks/followup.ipynb), runs the shipped model and gate on each
labelled message, and stores the run `real-media`.

    python scripts/real_media.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sluice import db, gate as G  # noqa: E402
from sluice.runtime_np import NumpyModel  # noqa: E402


def analyse(samples: dict, labels: dict) -> dict:
    base = NumpyModel.load(ROOT / "web" / "model.json")
    audio = base.with_adapter(json.loads((ROOT / "web" / "adapter-audio.json").read_text()))
    text = {r["n"]: r["t"] for r in samples["media"]}
    rows = [dict(l, text=text[l["n"]]) for l in labels["labels"] if l["n"] in text]
    assert len(rows) == len(labels["labels"]), "the samples file does not hold every labelled line"

    def read(row):
        m = audio if row.get("event", "").startswith("audio/") else base          # audio lines go through the audio adapter, as on the site
        x = G._features(m, [row["text"]])[0]
        rel = float(1 / (1 + np.exp(-(x @ np.asarray(m.gate["w"]) + m.gate["b"]))))
        return rel >= m.gate["threshold"], m.extract(row["text"])["record"]

    out = {"source": samples["source"], "messages": len(rows), "lines": sum(r["lines"] for r in rows), "by_label": {}, "kept": [], "known_kind": []}
    for r in rows:
        kept, rec = read(r)
        b = out["by_label"].setdefault(r["label"], {"messages": 0, "lines": 0, "kept_messages": 0, "kept_lines": 0})
        b["messages"] += 1; b["lines"] += r["lines"]; b["kept_messages"] += int(kept); b["kept_lines"] += r["lines"] * int(kept)
        if kept:
            out["kept"].append({"component": r["component"], "lines": r["lines"], "label": r["label"], "event_read": rec.get("evt")})
        if r["label"] == "failure_known_kind":
            sub, evt = r["event"].split("/")
            out["known_kind"].append({"component": r["component"], "lines": r["lines"], "message": r["message"], "event": r["event"], "kept": bool(kept),
                                      "event_read": f"{rec.get('sub')}/{rec.get('evt')}", "event_right": rec.get("sub") == sub and rec.get("evt") == evt,
                                      "component_right": rec.get("comp") == r["component"]})
    k = out["known_kind"]
    out["known_kind_summary"] = {"messages": len(k), "kept": sum(x["kept"] for x in k), "event_right": sum(x["event_right"] for x in k),
                                 "event_and_component_right": sum(x["event_right"] and x["component_right"] for x in k)}
    return out


def main():
    samples_path = ROOT / "artifacts" / "external" / "real_samples.json"
    if not samples_path.exists():
        raise SystemExit("Run  python scripts/real_logs.py --full  first: it downloads the log and writes the samples this script reads.")
    m = analyse(json.loads(samples_path.read_text()), json.loads((ROOT / "artifacts" / "real_media_labels.json").read_text()))
    con = db.connect()
    db.start_run(con, "real-media", "pipeline", {"labels": "artifacts/real_media_labels.json: one reading of each distinct message, a first pass made with an AI assistant, not checked by a domain expert",
                                                 "model": "shipped int8 weights and gate; failures labelled as audio are read with the audio adapter, everything else with the base model"},
                 "The real Android log's warning and error messages from camera, codec, display and audio components, labelled by hand, and what Sluice did with each.")
    db.update_metrics(con, "real-media", m)
    print(json.dumps({k: v for k, v in m.items() if k != "known_kind"}, indent=1))
    for x in m["known_kind"]:
        print(" ", x["event"], "| kept:", x["kept"], "| read as", x["event_read"], "|", x["message"][:70])


if __name__ == "__main__":
    main()
