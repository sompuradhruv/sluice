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

import argparse
import json
import re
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


# Components of a real log whose names suggest camera, codec, display or audio.  Their lines may be real incidents,
# so they are never used as "unrelated" examples and never counted as false alarms.
MEDIA = re.compile(r"camera|cam\d|codec|omx|stagefright|media|video|venc|vdec|jpeg|audio|surfaceflinger|hwcomposer|hwc|display|gralloc|dsi|mdss|vsync", re.I)


def _features(model: NumpyModel, lines: list[str]) -> np.ndarray:
    """[mean, max]-pooled encoder states only: all the gate needs, without running the decoder."""
    out = []
    for t in lines:
        src, flags = model.tok.encode(t, model.c["max_src"])
        mem = model.encode(src, flags)
        out.append(np.concatenate([mem.mean(0), mem.max(0)]))
    return np.stack(out)


def real_samples(path) -> dict:
    """Samples of a real log written by scripts/real_logs.py --full (or notebooks/followup.ipynb)."""
    d = json.loads(Path(path).read_text())
    return {"source": d["source"], "lines": d["lines"], "candidates": d["candidates"],
            "fit": [r["t"] for r in d["fit"] if not MEDIA.search(r["c"])],
            "test": [r for r in d["test"] if not MEDIA.search(r["c"])],
            "media_test": [r for r in d["test"] if MEDIA.search(r["c"])]}


_shape = lambda line: re.sub(r"[0-9a-fx]{4,}|\d+", "N", line.split(": ", 1)[-1])[:120]   # a message with its numbers blanked, as in scripts/real_logs.py


def real_eval(model: NumpyModel, gates: dict, real: dict) -> dict:
    """False alarms of each gate on later lines of a real log.  No line here comes from a camera, codec, display or audio component."""
    rows = real["test"]
    x = _features(model, [r["t"] for r in rows])
    held = np.array([r["held"] for r in rows], bool)
    xm = _features(model, [r["t"] for r in real["media_test"]]) if real["media_test"] else None
    shown = {_shape(t) for t in real["fit"]}
    new = np.array([_shape(r["t"]) not in shown for r in rows], bool)   # a message the refit was not shown, even from a component it has examples of
    out = {"source": real["source"], "log_lines": real["lines"], "log_candidates": real["candidates"], "n": len(rows), "n_seen_components": int((~held).sum()),
           "n_unseen_components": int(held.sum()), "n_seen_components_new_messages": int((~held & new).sum()), "n_fit": len(real["fit"]), "n_media_sounding": len(real["media_test"])}
    for name, g in gates.items():
        score = lambda z: 1 / (1 + np.exp(-(z @ np.asarray(g["w"]) + g["b"])))
        kept = score(x) >= g["threshold"]
        comp = {}
        for r, k in zip(rows, kept):
            c = comp.setdefault(r["c"], [0, 0]); c[0] += 1; c[1] += int(k)
        out[name] = {"threshold": g["threshold"], "kept": int(kept.sum()), "false_alarm_rate": round(float(kept.mean()), 4),
                     "false_alarm_rate_seen_components": round(float(kept[~held].mean()), 4), "false_alarm_rate_unseen_components": round(float(kept[held].mean()), 4),
                     "false_alarm_rate_seen_components_new_messages": round(float(kept[~held & new].mean()), 4) if (~held & new).any() else None,
                     "media_sounding_kept": int((score(xm) >= g["threshold"]).sum()) if xm is not None else None,
                     "worst_components": [{"component": c, "lines": n, "kept": k} for c, (n, k) in sorted(comp.items(), key=lambda kv: -kv[1][1])[:6] if k]}
    return out


def fit_gate(model: NumpyModel, subs, n: int = 1500, seed: int = 100, real_negatives: list[str] | None = None) -> dict:
    """Fit two probes (mean; mean+max pooling), ship the second, and score both against plain confidence.

    real_negatives: warning and error lines of a real log that are not multimedia incidents.  They are added to the
    generated unrelated lines, because a gate fitted on generated ones alone raises false alarms on a real device log."""
    pos, neg = _run(model, _lines(seed, n, "incident_train", subs)), _run(model, _lines(seed + 1, n, "unrelated_train"))
    xs = [np.concatenate([pos[i], neg[i]]) for i in (0, 1)]
    y = np.r_[np.ones(n), np.zeros(n)]
    if real_negatives:
        extra = _features(model, real_negatives)
        xs = [np.concatenate([xs[0], extra[:, :extra.shape[1] // 2]]), np.concatenate([xs[1], extra])]
        y = np.r_[y, np.zeros(len(extra))]
    probes = [LogisticRegression(C=1.0, max_iter=3000).fit(xs[i], y) for i in (0, 1)]
    clf = probes[1]
    # Threshold: keep 95% of validation incidents (training-distribution lines, fresh values).  Chosen without the held-out lines.
    val = _run(model, _lines(seed + 4, 600, "incident_train", subs))
    thr = round(float(np.quantile(clf.predict_proba(val[1])[:, 1], 0.05)), 4)
    gate = {"pool": "mean+max", "w": [round(float(x), 6) for x in clf.coef_[0]], "b": round(float(clf.intercept_[0]), 6), "threshold": thr}
    model.gate = gate
    m = {"threshold": thr, "real_negatives": len(real_negatives or [])}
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


def first_gate_on_generated(first: dict) -> dict:
    """What the first gate (generated lines only) scored on the generated test lines, for the before/after comparison."""
    pick = lambda m: {"incidents_kept": m["held_out"]["incidents_kept"], "unrelated_rejected": m["held_out"]["unrelated_rejected"], "probe_auroc": m["held_out"]["probe_auroc"],
                      "incidents_kept_seen_wording": m["in_distribution"]["incidents_kept"]}
    return {k: pick(v["metrics"]) for k, v in first.items()}


def main():
    ap = argparse.ArgumentParser(description="Fit the relevance gate.")
    ap.add_argument("--real", default=str(ART / "external" / "real_samples.json"),
                    help="samples of a real log from scripts/real_logs.py --full; used as extra unrelated lines and for testing, if the file exists")
    args = ap.parse_args()
    real = real_samples(args.real) if Path(args.real).exists() else None
    if real is None and (ART / "gate.json").exists() and json.loads((ART / "gate.json").read_text())["base"]["metrics"].get("real_negatives"):
        raise SystemExit("The shipped gate was fitted with real log lines. Run  python scripts/real_logs.py --full  first, so that this refit uses them too.")
    extra = real["fit"] if real else None
    base = NumpyModel.load(WEB / "model.json")
    out = {"base": fit_gate(base, datagen.BASE_SUBS, real_negatives=extra)}
    print("base", json.dumps(out["base"]["metrics"], indent=1))
    ad = WEB / "adapter-audio.json"
    if ad.exists():
        audio = base.with_adapter(json.loads(ad.read_text()))
        out["audio"] = fit_gate(audio, datagen.BASE_SUBS + ("audio",), real_negatives=extra)
        print("audio adapter", json.dumps(out["audio"]["metrics"], indent=1))
    if real:   # the same later lines of the real log, scored by the first gate (generated lines only) and by this one
        first = {"base": fit_gate(base, datagen.BASE_SUBS)}
        if "audio" in out:
            first["audio"] = fit_gate(audio, datagen.BASE_SUBS + ("audio",))
        (ART / "gate_v1.json").write_text(json.dumps(first))   # kept for reference; it is refitted here every time, so it always belongs to this model
        out["base"]["metrics"]["real"] = real_eval(base, {"generated_only": first["base"]["gate"], "with_real_lines": out["base"]["gate"]}, real)
        out["base"]["metrics"]["real"]["first_gate_on_generated"] = first_gate_on_generated(first)
        print("real log", json.dumps(out["base"]["metrics"]["real"], indent=1))
    (ART / "gate.json").write_text(json.dumps(out))
    for path, key in ((WEB / "model.json", "base"), (ad, "audio")):  # embed in the exported files the runtimes load
        if path.exists() and key in out:
            doc = json.loads(path.read_text())
            doc["gate"] = out[key]["gate"]
            path.write_text(json.dumps(doc))
    con = db.connect()
    db.start_run(con, "gate", "probe", {"features": "mean and max of encoder states over tokens (256)", "classifier": "logistic regression, C=1", "threshold": "keeps 95% of validation incidents",
                                        "train": f"1500 incident lines + 1500 generated unrelated error lines + {len(extra or [])} real unrelated lines", "weights": "int8 base, frozen"},
                 "Relevance gate: linear probe on the frozen encoder. Held-out = final-set incident templates vs unrelated-line templates never used for fitting. "
                 "The pooling (mean vs mean+max) was chosen on these held-out lines, so the shipped probe's numbers are slightly optimistic.")
    db.update_metrics(con, "gate", {k: v["metrics"] for k, v in out.items()})


if __name__ == "__main__":
    main()
