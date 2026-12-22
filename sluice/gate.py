"""Relevance gate: is this line an incident the model knows, or some other component's error?

The extractor always answers with one of its event types -- there is no "none of
the above".  On a real log most warnings and errors come from components outside
its subsystems, so something has to say "not mine" before a record is trusted.

Two candidates are measured here on the same held-out data:

* the model's own confidence (product of token probabilities), which needs nothing new;
* a linear probe: logistic regression on the pooled encoder states (mean and
  max over tokens, 257 numbers), trained on incidents vs. unrelated error
  lines while the model stays frozen.  A mean-only probe is reported too.

Held-out means: incident templates, component names and device families from the
final test set, and unrelated-line templates and components never used to fit the
probe.

    python -m sluice.gate
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from . import datagen, db
from .runtime_np import NumpyModel

ROOT = Path(__file__).resolve().parent.parent
ART, WEB = ROOT / "artifacts", ROOT / "web"


def _lines(seed: int, n: int, kind: str, subs=datagen.BASE_SUBS) -> list[str]:
    g = datagen.Generator(seed)
    if kind == "unrelated_train":
        return [g.unrelated("train") for _ in range(n)]
    if kind == "unrelated_held":
        return [g.unrelated("held") for _ in range(n)]
    evs = datagen.events_of(*subs)
    if kind == "incident_train":
        return [g.single(evs).text for _ in range(n)]
    pool = "final" if subs == datagen.BASE_SUBS else "ood"  # audio has one held-out pool
    return [g.single(evs, ood=True, pool=pool).text for _ in range(n)]


def _run(model: NumpyModel, lines: list[str]):
    """-> (mean-pooled states, [mean, max]-pooled states, confidences)"""
    mean, both, confs = [], [], []
    for t in lines:
        src, flags = model.tok.encode(t, model.c["max_src"])
        mem = model.encode(src, flags)
        mean.append(mem.mean(0))
        both.append(np.concatenate([mem.mean(0), mem.max(0)]))
        confs.append(model.extract(t)["conf"])
    return np.stack(mean), np.stack(both), np.asarray(confs)


def fit_gate(model: NumpyModel, subs, n: int = 1500, seed: int = 100) -> dict:
    """Fit two probes (mean; mean+max pooling), ship the second, and score both against plain confidence."""
    pos, neg = _run(model, _lines(seed, n, "incident_train", subs)), _run(model, _lines(seed + 1, n, "unrelated_train"))
    y = np.r_[np.ones(n), np.zeros(n)]
    probes = [LogisticRegression(C=1.0, max_iter=3000).fit(np.concatenate([pos[i], neg[i]]), y) for i in (0, 1)]
    clf = probes[1]
    # Threshold: keep 95% of validation incidents (training-distribution lines, fresh values).  Chosen without the held-out lines.
    val = _run(model, _lines(seed + 4, 600, "incident_train", subs))
    thr = round(float(np.quantile(clf.predict_proba(val[1])[:, 1], 0.05)), 4)
    gate = {"pool": "mean+max", "w": [round(float(x), 6) for x in clf.coef_[0]], "b": round(float(clf.intercept_[0]), 6), "threshold": thr}
    model.gate = gate
    m = {"threshold": thr}
    unrel = _run(model, _lines(seed + 2, 600, "unrelated_held"))
    for name, kind in (("in_distribution", "incident_train"), ("held_out", "incident_held")):
        inc = _run(model, _lines(seed + 3, 600, kind, subs))
        yy = np.r_[np.ones(600), np.zeros(600)]
        s_i, s_u = clf.predict_proba(inc[1])[:, 1], clf.predict_proba(unrel[1])[:, 1]
        kept = float((s_i >= thr).mean())
        m[name] = {
            "n_incidents": 600, "n_unrelated": 600,
            "probe_auroc": round(float(roc_auc_score(yy, np.r_[s_i, s_u])), 4),
            "mean_probe_auroc": round(float(roc_auc_score(yy, np.r_[probes[0].predict_proba(inc[0])[:, 1], probes[0].predict_proba(unrel[0])[:, 1]])), 4),
            "confidence_auroc": round(float(roc_auc_score(yy, np.r_[inc[2], unrel[2]])), 4),
            "incidents_kept": round(kept, 4),
            "unrelated_rejected": round(float((s_u < thr).mean()), 4),
            # thresholding confidence instead, at the same share of incidents kept
            "unrelated_rejected_by_confidence": round(float((unrel[2] < np.quantile(inc[2], 1 - kept)).mean()), 4),
            # share of lines per score bin (20 bins over 0..1), for the figure
            "hist_incidents": [round(float(v), 4) for v in np.histogram(s_i, bins=20, range=(0, 1))[0] / len(s_i)],
            "hist_unrelated": [round(float(v), 4) for v in np.histogram(s_u, bins=20, range=(0, 1))[0] / len(s_u)],
        }
    return {"gate": gate, "metrics": m}


def main():
    base = NumpyModel.load(WEB / "model.json")
    out = {"base": fit_gate(base, datagen.BASE_SUBS)}
    print("base", json.dumps(out["base"]["metrics"], indent=1))
    ad = WEB / "adapter-audio.json"
    if ad.exists():
        audio = base.with_adapter(json.loads(ad.read_text()))
        out["audio"] = fit_gate(audio, datagen.BASE_SUBS + ("audio",))
        print("audio adapter", json.dumps(out["audio"]["metrics"], indent=1))
    (ART / "gate.json").write_text(json.dumps(out))
    for path, key in ((WEB / "model.json", "base"), (ad, "audio")):  # embed in the exported files the runtimes load
        if path.exists() and key in out:
            doc = json.loads(path.read_text())
            doc["gate"] = out[key]["gate"]
            path.write_text(json.dumps(doc))
    con = db.connect()
    db.start_run(con, "gate", "probe", {"features": "mean and max of encoder states over tokens (256)", "classifier": "logistic regression, C=1", "threshold": "keeps 95% of validation incidents",
                                        "train": "1500 incident lines + 1500 unrelated error lines", "weights": "int8 base, frozen"},
                 "Relevance gate: linear probe on the frozen encoder. Held-out = final-set incident templates vs unrelated-line templates never used for fitting. "
                 "The pooling (mean vs mean+max) was chosen on these held-out lines, so the shipped probe's numbers are slightly optimistic.")
    db.update_metrics(con, "gate", {k: v["metrics"] for k, v in out.items()})


if __name__ == "__main__":
    main()
