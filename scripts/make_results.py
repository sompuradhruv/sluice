"""Write docs/RESULTS.md from the database and fill the number tokens in docs/templates/*.md.

Nothing in the documentation is typed by hand: every figure is read from artifacts/sluice.db here.

    python scripts/make_results.py
"""
import json

import numpy as np
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sluice import db  # noqa: E402
from sluice.export import headline_stats, ood_template_overlap, risk_coverage, seed_summary  # noqa: E402

con = db.connect()
RUNS = {r["run_id"]: {"config": json.loads(r["config"]), "metrics": json.loads(r["metrics"]), "kind": r["kind"], "notes": r["notes"]}
        for r in con.execute("SELECT * FROM runs")}
SETS = [("test_id", "In distribution"), ("test_final", "Held-out, final"), ("test_fresh", "Held-out, dev B"), ("test_ood", "Held-out, dev A"), ("test_noisy", "Noisy")]
NAMES = {"base": "**Sluice**", "baseline": "Classical baseline", "base-unconstrained": "Sluice, constraint off", "nocopy": "No copy head",
         "nocopy-unconstrained": "No copy head, constraint off", "base-int8": "Sluice, int8 weights"}
pct = lambda v, d=1: "n/a" if v is None else f"{100 * v:.{d}f}%"
STATS, SEEDS = headline_stats(con), seed_summary(con)
pts = lambda v: f"{'+' if v >= 0 else '−'}{abs(100 * v):.1f}"
pval = lambda p: "p < 0.001" if p < 0.001 else f"p = {p:.3f}" if p < 0.1 else f"p = {p:.2f}"

# The comparison with a pretrained LLM is measured in notebooks/llm_comparison.ipynb, which writes this file.
# Nothing is reported from it unless that notebook has really been run (status "ok").
_llm_path = ROOT / "web" / "data" / "llm_comparison.json"
LLM = json.loads(_llm_path.read_text()) if _llm_path.exists() else {}
LLM = LLM if LLM.get("status") == "ok" else {}


def llm_derived():
    """Numbers worked out from the comparison file, so the documents never carry a hand-typed figure."""
    if not LLM:
        return {}
    sp = LLM["splits"]
    held = [sp[k]["finetuned_minus_sluice"]["diff"] for k in ("test_final", "test_fresh", "test_ood") if k in sp]
    out = {
        "params_m": f"{LLM['model_params'] / 1e6:.0f}",
        "params_ratio": f"{LLM['model_params'] / RUNS['base']['config']['params']:.0f}",
        "size_gb": f"{LLM['model_params'] * 2 / 1e9:.1f}",                       # 16 bits per weight
        "adapter_mb": f"{LLM['lora']['adapter_bytes_fp32'] / 1e6:.0f}",
        "trainable_pct": f"{100 * LLM['lora']['trainable_params'] / LLM['model_params']:.1f}%",
        "single_s": f"{LLM['single_request_ms_gpu'] / 1000:.1f}",
        "latency_ratio": f"{LLM['single_request_ms_gpu'] / LLM['sluice_cpu_ms']:.0f}",
        "batched_ms": f"{sum(x['llm_finetuned']['ms_per_incident'] for x in sp.values()) / len(sp):.0f}",
        "batched_ratio": f"{sum(x['llm_finetuned']['ms_per_incident'] for x in sp.values()) / len(sp) / LLM['sluice_cpu_ms']:.0f}",
        "valid_min": pct(min(x["llm_finetuned"]["valid"] for x in sp.values())),
        "invalid_max": pct(1 - min(x["llm_finetuned"]["valid"] for x in sp.values())),
        "invented_max": pct(max(x["llm_finetuned"]["invented"] for x in sp.values())),
        "sluice_invented_max": pct(max(x["sluice"]["invented"] for x in sp.values())),
        "prompted_max": pct(max(x["llm_prompted"]["exact"] for x in sp.values())),
        "prompted_valid_max": pct(max(x["llm_prompted"]["valid"] for x in sp.values())),
        "prompted_invented_min": pct(min(x["llm_prompted"]["invented"] for x in sp.values())),
        "held_gain_min": f"{100 * min(held):.0f}", "held_gain_max": f"{100 * max(held):.0f}",
    }
    r = LLM.get("real_logs_full")
    if r and r.get("examined"):
        top = max(r["components"], key=lambda c: c["kept"])
        unparsed = next((c["lines"] for c in r["components"] if c["component"] == "?"), 0)
        out.update({
            "real_lines": f"{r['lines']:,}", "real_candidates": f"{r['candidates']:,}", "real_examined": f"{r['examined']:,}", "real_kept": f"{r['kept']:,}",
            "real_kept_pct": pct(r["kept"] / r["examined"]), "real_top": top["component"], "real_top_kept": f"{top['kept']:,}",
            "real_top_share": pct(top["kept"] / r["kept"], 0) if r["kept"] else "n/a",
            "real_scaled": f"{round(r['kept'] / r['examined'] * r['candidates'], -2):,.0f}",
            "real_in_scope": f"{r['in_scope_candidates']:,}", "real_in_scope_kept": f"{r['in_scope_kept']:,}", "real_unparsed": f"{unparsed:,}",
            "real_distinct": f"{r['distinct_messages']:,}",
        })
    return out


LLMD = llm_derived()


def extra_derived():
    """Numbers from the follow-up work: the gate refitted with real lines, the cascade, three LLM seeds, the real multimedia messages."""
    out = {}
    g = RUNS.get("gate", {}).get("metrics", {}).get("base", {})
    r = g.get("real")
    if r:
        a, b = r["generated_only"], r["with_real_lines"]
        out.update({"log_lines_m": f"{r['log_lines'] / 1e6:.2f}", "gate_n": f"{r['n']:,}", "gate_n_seen": f"{r['n_seen_components']:,}", "gate_n_unseen": f"{r['n_unseen_components']:,}", "gate_n_fit": f"{r['n_fit']:,}",
                    "gate_before": pct(a["false_alarm_rate"]), "gate_after": pct(b["false_alarm_rate"]), "gate_kept_before": f"{a['kept']:,}", "gate_kept_after": f"{b['kept']:,}",
                    "gate_seen_before": pct(a["false_alarm_rate_seen_components"]), "gate_seen_after": pct(b["false_alarm_rate_seen_components"]),
                    "gate_unseen_before": pct(a["false_alarm_rate_unseen_components"]), "gate_unseen_after": pct(b["false_alarm_rate_unseen_components"]),
                    "gate_worst": b["worst_components"][0]["component"] if b["worst_components"] else "none", "gate_worst_kept": str(b["worst_components"][0]["kept"]) if b["worst_components"] else "0",
                    "gate_held_kept": pct(g["held_out"]["incidents_kept"]), "gate_held_rejected": pct(g["held_out"]["unrelated_rejected"]),
                    "gate_n_new": f"{r['n_seen_components_new_messages']:,}", "gate_repeat": f"{r['n_seen_components'] - r['n_seen_components_new_messages']:,}",
                    "gate_held_kept_before": pct(r["first_gate_on_generated"]["base"]["incidents_kept"]), "gate_held_rejected_before": pct(r["first_gate_on_generated"]["base"]["unrelated_rejected"])})
    c = RUNS.get("cascade", {}).get("metrics")
    if c:
        row = lambda split, t: next(x for x in c["splits"][split]["table"] if x["threshold"] == t)
        f, n, b_, a_ = (c["splits"][k] for k in ("test_final", "test_noisy", "test_fresh", "test_ood"))
        out.update({"seeds": str(len(c["seeds"])), "llm_final_mean": pct(f["llm_mean"]), "llm_final_min": pct(f["llm_min"]), "llm_final_max": pct(f["llm_max"]),
                    "llm_deva_mean": pct(a_["llm_mean"]), "llm_deva_min": pct(a_["llm_min"]), "llm_deva_max": pct(a_["llm_max"]),
                    "casc_final_08_sent": pct(row("test_final", 0.8)["sent"], 0), "casc_final_08": pct(row("test_final", 0.8)["exact"]),
                    "casc_final_099_sent": pct(row("test_final", 0.99)["sent"], 0), "casc_final_099": pct(row("test_final", 0.99)["exact"]),
                    "casc_final_half": pct(f["curve"][10]), "casc_final_sluice": pct(f["sluice"]),
                    "casc_noisy_08_sent": pct(row("test_noisy", 0.8)["sent"], 0), "casc_noisy_08": pct(row("test_noisy", 0.8)["exact"]), "casc_noisy_llm": pct(n["llm_mean"]), "casc_noisy_sluice": pct(n["sluice"]),
                    "casc_devb_09_sent": pct(row("test_fresh", 0.9)["sent"], 0), "casc_devb_09": pct(row("test_fresh", 0.9)["exact"]), "casc_devb_llm": pct(b_["llm_mean"]),
                    "caught_final_08": pct(row("test_final", 0.8)["sluice_wrong_caught"], 0)})
        if c.get("speed"):
            out.update({"merged_ms": f"{int(c['speed']['single_request_ms_adapter_merged'] + 0.5):,}", "separate_ms": f"{int(c['speed']['single_request_ms_adapter_separate'] + 0.5):,}"})   # rounded half up, as the site does
            if LLM:   # an estimate from two measured times, not a measurement of a running cascade
                est = lambda sent: LLM["sluice_cpu_ms"] + sent * c["speed"]["single_request_ms_adapter_merged"]
                out.update({"casc_final_08_ms": f"{round(est(row('test_final', 0.8)['sent']), -1):,.0f}", "casc_noisy_08_ms": f"{round(est(row('test_noisy', 0.8)['sent']), -1):,.0f}",
                            "merged_ms_round": f"{round(c['speed']['single_request_ms_adapter_merged'], -1):,.0f}"})
    m = RUNS.get("real-media", {}).get("metrics")
    if m:
        L = m["by_label"]; k = m["known_kind_summary"]
        out.update({"media_messages": f"{m['messages']:,}", "media_lines": f"{m['lines']:,}", "media_known": str(L["failure_known_kind"]["messages"]), "media_other": str(L["failure_other_kind"]["messages"]),
                    "media_failures": str(L["failure_known_kind"]["messages"] + L["failure_other_kind"]["messages"]), "media_not": str(L["not_a_failure"]["messages"]),
                    "media_unclear": str(L.get("unclear", {}).get("messages", 0)), "media_kept": str(len(m["kept"])), "media_known_kept": str(k["kept"]), "media_known_kept_word": str(k["kept"]) if k["kept"] else "none", "media_event_right": str(k["event_right"]),
                    "media_full_right": str(k["event_and_component_right"]) if k["event_and_component_right"] else "none"})
    return out


XD = extra_derived()


def cascade_short():
    """Three test sets, one rule: enough for the README."""
    c = RUNS.get("cascade", {}).get("metrics")
    if not c:
        return "_Not measured yet._"
    i = c["thresholds"].index(0.8)
    rows = []
    for sp, name in (("test_noisy", "Noisy"), ("test_final", "Held-out, final"), ("test_ood", "Held-out, dev A")):
        x, t = c["splits"][sp], c["splits"][sp]["table"][i]
        rows.append([name, pct(x["sluice"]), f"**{pct(t['exact'])}**", pct(t["sent"], 0), pct(x["llm_mean"])])
    return md_table(["Test set", "Sluice alone", "Sluice, then the LLM when confidence is below 0.8", "Handed to the LLM", "LLM alone"], rows)


def cascade_table():
    c = RUNS.get("cascade", {}).get("metrics")
    if not c:
        return "_Not measured yet: run `notebooks/followup.ipynb`, then `python scripts/cascade.py`._"
    sets = [(sp, name) for sp, name in SETS if sp in c["splits"]]
    rows = [["Sluice alone", "0%"] + [pct(c["splits"][sp]["sluice"]) for sp, _ in sets]]
    for i, t in enumerate(c["thresholds"]):
        f = c["splits"]["test_final"]["table"][i]
        rows.append([f"Send to the LLM when confidence is below {t}", pct(f["sent"], 0)] + [f"{pct(c['splits'][sp]['table'][i]['exact'])} ({pct(c['splits'][sp]['table'][i]['sent'], 0)} sent)" for sp, _ in sets])
    rows.append(["Fine-tuned LLM alone", "100%"] + [pct(c["splits"][sp]["llm_mean"]) for sp, _ in sets])
    return md_table(["Rule", "Sent to the LLM, final held-out set"] + [name for _, name in sets], rows)


def llm_table():
    if not LLM:
        return "_Not measured yet: run `notebooks/llm_comparison.ipynb`._"
    rows = []
    for sp, name in SETS:
        x = LLM["splits"].get(sp)
        if x:
            d = x["finetuned_minus_sluice"]
            rows.append([name, pct(x["sluice"]["exact"][0]), f"**{pct(x['llm_finetuned']['exact'])}**", f"{pts(d['diff'])} ({pts(d['diff_lo'])} to {pts(d['diff_hi'])})",
                         pct(x["llm_prompted"]["exact"]), pct(x["baseline"]["exact"][0]), pct(x["llm_finetuned"]["valid"]), pct(x["llm_finetuned"]["invented"])])
    return md_table(["Exact match", "Sluice", "LLM, fine-tuned", "Difference, points (95% interval)", "LLM, prompted", "Baseline",
                     "Valid records, fine-tuned LLM", "Invented values, fine-tuned LLM"], rows)


def dig(obj, path):
    for p in path:
        obj = obj[p]
    return obj


def md_table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" if i == 0 else "---:" for i in range(len(head))) + "|"]
    return "\n".join(out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def sql_table(sql, head=None, fmt=None):
    cur = con.execute(sql)
    cols = head or [c[0] for c in cur.description]
    rows = [[(fmt[i](v) if fmt and i in fmt else ("" if v is None else v)) for i, v in enumerate(r)] for r in cur.fetchall()]
    return md_table(cols, rows), sql


def headline():
    rows = []
    for rid, name in NAMES.items():
        if rid in RUNS and "test_id" in RUNS[rid]["metrics"] and rid != "base-int8":
            rows.append([name] + [pct(RUNS[rid]["metrics"].get(s, {}).get("exact")) for s, _ in SETS])
    return md_table(["Exact match"] + [n for _, n in SETS], rows)


def cheatsheet():
    b, c = RUNS["base"]["metrics"], RUNS["base"]["config"]
    rows = [["Parameters", f"{c['params']:,}"], ["Layers / width / heads", f"{c['enc_layers']} enc + {c['dec_layers']} dec / {c['d']} / {c['heads']}"],
            ["Vocabulary", c["vocab"]], ["Training", f"{c['steps']} steps, batch {c['bs']}, {b['train_seconds'] / 60:.0f} min on 2 CPU cores"]]
    for s, n in SETS:
        rows.append([f"Exact match, {n.lower()}", f"{pct(b[s]['exact'])} (baseline {pct(RUNS['baseline']['metrics'][s]['exact'])})"])
    rows.append(["Field F1, held-out final", f"{pct(b['test_final']['micro_f1'])} (baseline {pct(RUNS['baseline']['metrics']['test_final']['micro_f1'])})"])
    u = RUNS["base-unconstrained"]["metrics"]
    rows.append(["Constraint off: hallucinated value, held-out final", pct(u["test_final"]["halluc"])])
    rows.append(["Constraint off: invalid record, held-out final", pct(1 - u["test_final"]["valid"])])
    q = RUNS.get("base-int8")
    if q:
        rows.append(["int8 size / float32 size", f"{q['metrics']['bytes_int8'] / 1e6:.2f} MB / {q['metrics']['bytes_fp32'] / 1e6:.2f} MB"])
        rows.append(["int8 exact match, in distribution / held-out final", f"{pct(q['metrics']['test_id']['exact'])} / {pct(q['metrics']['test_final']['exact'])}"])
    rows.append(["PyTorch latency, single request", f"{b['latency_single_ms']['p50']} ms median, {b['latency_single_ms']['p95']} ms p95"])
    if "test_final" in STATS:
        rows.append(["95% interval, held-out final", f"{pct(STATS['test_final']['base'][1])} to {pct(STATS['test_final']['base'][2])}"])
        c = STATS["test_final"]["vs_baseline"]
        rows.append(["Sluice minus baseline, held-out final", f"{pts(c['diff'])} points ({pts(c['diff_lo'])} to {pts(c['diff_hi'])}), McNemar {pval(c['p'])}"])
    n = RUNS.get("nocopy")
    if n and "test_final" in n["metrics"]:
        rows.append(["No copy head: in distribution / held-out final", f"{pct(n['metrics']['test_id']['exact'])} / {pct(n['metrics']['test_final']['exact'])}"])
    g = RUNS.get("gate", {}).get("metrics", {}).get("base")
    if g:
        rows.append(["Relevance gate AUROC, seen / held-out wording", f"{g['in_distribution']['probe_auroc']:.3f} / {g['held_out']['probe_auroc']:.3f} (decoder confidence: {g['held_out']['confidence_auroc']:.3f})"])
        rows.append(["Gate at threshold, held-out: incidents kept / unrelated rejected", f"{pct(g['held_out']['incidents_kept'])} / {pct(g['held_out']['unrelated_rejected'])}"])
    mn = RUNS.get("mine", {}).get("metrics")
    if mn:
        rows.append(["Whole-log mode: precision / recall / found and exactly right", f"{pct(mn['precision'])} / {pct(mn['recall'])} / {pct(mn['end_to_end'])}"])
    ra = RUNS.get("real-android", {}).get("metrics")
    if ra:
        rows.append(["Real Android log, 2,000-line sample: unrelated warnings and errors kept by the gate", f"{ra['kept']} of {ra['candidates']}"])
    if LLMD.get("real_kept"):
        rows.append(["Real Android log, full, first gate: unrelated warnings and errors kept", f"{LLMD['real_kept']} of {LLMD['real_examined']} sampled ({LLMD['real_kept_pct']}); {LLMD['real_top_kept']} are one {LLMD['real_top']} message"])
    if "gate_after" in XD:
        rows.append([f"Gate refitted with {XD['gate_n_fit']} real lines: false alarms on {XD['gate_n']} later real lines, before / after", f"{XD['gate_before']} / {XD['gate_after']}"])
        rows.append(["Same, components it had examples of / components it never saw", f"{XD['gate_seen_before']} to {XD['gate_seen_after']} / {XD['gate_unseen_before']} to {XD['gate_unseen_after']}"])
    if "media_known" in XD:
        rows.append(["Real log's multimedia messages, read and labelled: distinct / failures / of a kind Sluice knows", f"{XD['media_messages']} / {XD['media_failures']} / {XD['media_known']}"])
        rows.append(["Of those known-kind real failures: kept by the gate / right event with the gate off / event and component both right", f"{XD['media_known_kept']} / {XD['media_event_right']} / {XD['media_full_right']} of {XD['media_known']}"])
    if LLM:
        f = LLM["splits"]["test_final"]
        d = f["finetuned_minus_sluice"]
        rows.append([f"Pretrained LLM ({LLM['model'].split('/')[-1]}), fine-tuned with LoRA: held-out final", f"{pct(f['llm_finetuned']['exact'])} against {pct(f['sluice']['exact'][0])} for Sluice on the same {f['n']} incidents ({pts(d['diff'])} points, {pts(d['diff_lo'])} to {pts(d['diff_hi'])})"])
        if "llm_final_mean" in XD:
            rows.append([f"Same, {XD['seeds']} more fine-tuning runs: held-out final", f"{XD['llm_final_min']} to {XD['llm_final_max']}, mean {XD['llm_final_mean']} (dev A: {XD['llm_deva_min']} to {XD['llm_deva_max']})"])
            rows.append(["Cascade, hand over when confidence is below 0.8: noisy", f"{XD['casc_noisy_08']} with {XD['casc_noisy_08_sent']} handed to the LLM (Sluice alone {XD['casc_noisy_sluice']}, LLM alone {XD['casc_noisy_llm']})"])
            rows.append(["Cascade, same rule: held-out final", f"{XD['casc_final_08']} with {XD['casc_final_08_sent']} handed over; {XD['casc_final_half']} with half handed over (Sluice alone {XD['casc_final_sluice']}, LLM alone {XD['llm_final_mean']})"])
            rows.append(["Share of Sluice's errors on held-out final with confidence below 0.8", XD["caught_final_08"]])
        rows.append(["Same LLM, only prompted: held-out final", pct(f["llm_prompted"]["exact"])])
        rows.append(["LLM size / LoRA adapter / fine-tuning time", f"{LLMD['params_m']} M parameters ({LLMD['params_ratio']} times Sluice) / {LLM['lora']['trainable_params']:,} trainable ({LLMD['trainable_pct']}) / {LLM['train_minutes']} min on a {LLM['gpu']}"])
        rows.append(["One incident: fine-tuned LLM on the GPU / Sluice on the same machine's CPU", f"{LLM['single_request_ms_gpu']:,.0f} ms ({LLMD['batched_ms']} ms each in batches of 32) / {LLM['sluice_cpu_ms']} ms"])
        if "merged_ms" in XD:
            rows.append(["Same LLM with the adapter merged into the weights", f"{XD['merged_ms']} ms ({XD['separate_ms']} ms unmerged in that session)"])
        rows.append(["Fine-tuned LLM without a constraint: valid records / invented values, worst test set", f"{LLMD['valid_min']} / {LLMD['invented_max']}"])
    l = RUNS.get("lora-ff-r8")
    if l:
        rows.append(["Audio adapter (rank 8, attention + FFN)", f"{l['config']['trainable_params']:,} parameters, {l['config']['update_bytes_fp32'] / 1e3:.0f} kB"])
        rows.append(["Audio exact match with adapter / held-out", f"{pct(l['metrics']['audio_test_id']['exact'])} / {pct(l['metrics']['audio_test_ood']['exact'])}"])
        if "lora-ff-r8" in SEEDS:
            sd = SEEDS["lora-ff-r8"]
            rows.append([f"Same, over {sd['n']} seeds", f"mean {pct(sd['audio']['mean'])}, range {pct(sd['audio']['min'])} to {pct(sd['audio']['max'])}"])
        rows.append(["Original subsystems with adapter on", pct(l["metrics"]["test_id"]["exact"])])
    f = RUNS.get("full-ft")
    if f:
        rows.append(["Full fine-tune, audio / original", f"{pct(f['metrics']['audio_test_id']['exact'])} / {pct(f['metrics']['test_id']['exact'])}"])
    return md_table(["Quantity", "Value"], rows)


def token(m):
    kind, _, arg = m.group(1).partition(":")
    p = arg.split(".")
    if kind == "params":
        return f"{RUNS['base']['config']['params']:,}"
    if kind == "params_m":
        return f"{RUNS['base']['config']['params'] / 1e6:.2f}"
    if kind == "table":
        return {"headline": headline, "cheatsheet": cheatsheet, "llm": llm_table, "cascade": cascade_table, "cascade_short": cascade_short}[arg]()
    if kind == "x":   # {{x:gate_after}}
        return XD.get(arg, "not measured")
    if kind in ("llm", "llmpct", "llmpts", "llmd"):   # {{llmpct:splits.test_final.llm_finetuned.exact}}, {{llmd:params_ratio}}
        if not LLM:
            return "not measured"
        try:
            if kind == "llmd":
                return LLMD[arg]
            v = LLM
            for key in p:
                v = v[int(key)] if isinstance(v, list) else v[key]
            return pct(v) if kind == "llmpct" else pts(v) if kind == "llmpts" else (f"{v:,}" if isinstance(v, int) else str(v))
        except (KeyError, IndexError, ValueError):
            return "n/a"
    if kind == "evt":     # {{evt:baseline}} -> share of final held-out incidents whose kind of failure that run names right
        v = con.execute("SELECT AVG(json_extract(s.label, '$.evt') = json_extract(p.pred, '$.evt')) FROM predictions p JOIN samples s ON s.id = p.sample_id "
                        "WHERE p.run_id = ? AND s.split = 'test_final'", (arg,)).fetchone()[0]
        return pct(v)
    try:
        if kind == "ci":      # {{ci:test_final.base}} -> "68.8% to 74.7%"
            sp, who = arg.split(".")
            return f"{pct(STATS[sp][who][1])} to {pct(STATS[sp][who][2])}"
        if kind == "diff":    # {{diff:test_final}} -> "+12.8 points (95% interval +9.5 to +16.1, p < 0.001)"
            c = STATS[arg]["vs_baseline"]
            return f"{pts(c['diff'])} points (95% interval {pts(c['diff_lo'])} to {pts(c['diff_hi'])}, {pval(c['p'])})"
        if kind == "seed":    # {{seed:lora-ff-r8.audio.mean}}, {{seed:lora-ff-r8.audio.range}}, {{seed:lora-ff-r8.n}}
            run, *rest = arg.rsplit(".", 2) if arg.count(".") >= 2 else arg.rsplit(".", 1)
            if rest == ["n"]:
                return str(SEEDS[run]["n"])
            v = SEEDS[run][rest[0]]
            return f"{pct(v['min'])} to {pct(v['max'])}" if rest[1] == "range" else pct(v[rest[1]])
    except KeyError:
        return "n/a"
    run = max((k for k in RUNS if arg.startswith(k + ".")), key=len, default=None)  # run ids may contain dots
    if run is None:
        return "n/a"
    p = [run] + arg[len(run) + 1:].split(".")
    try:
        if kind == "pct":
            return pct(dig(RUNS[p[0]]["metrics"], p[1:]))
        if kind == "raw":
            v = dig(RUNS[p[0]]["metrics"], p[1:])
            return f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else str(v)
        if kind == "mins":
            return f"{dig(RUNS[p[0]]['metrics'], p[1:]) / 60:.0f}"
        v = dig(RUNS[p[0]]["config"], p[1:])
        return f"{v / 1e3:.0f}" if kind == "kb" else (f"{v:,}" if isinstance(v, int) else str(v))
    except KeyError:
        return "n/a"


def render_templates():
    for src in sorted((ROOT / "docs" / "templates").glob("*.md")):
        dst = ROOT / "README.md" if src.name == "README.md" else ROOT / "docs" / src.name
        dst.write_text(re.sub(r"\{\{([^}]+)\}\}", token, src.read_text()))
        print("wrote", dst.relative_to(ROOT))


def results():
    out = ["# Results", "", "Generated by `scripts/make_results.py` from `artifacts/sluice.db`. Each table is followed by the query "
           "behind it; run any of them with `python -m sluice.cli db \"...\"` or in the console on the site.", ""]

    def section(title, body, sql=None, note=None, anchor=None):
        out.extend([f"## {title}" + (f" <a id=\"{anchor}\"></a>" if anchor else ""), ""])
        if note:
            out.extend([note, ""])
        out.extend([body, ""])
        if sql:
            out.extend(["```sql", sql.strip(), "```", ""])

    order = "CASE m.split WHEN 'test_id' THEN 1 WHEN 'test_final' THEN 2 WHEN 'test_fresh' THEN 3 WHEN 'test_ood' THEN 4 ELSE 5 END"
    t, q = sql_table(f"""
SELECT m.run_id, m.split, m.n, m.exact_match, f.f1 AS field_f1, m.valid_rate, m.hallucination_rate
FROM run_split_metrics m JOIN micro_f1 f USING (run_id, split)
WHERE m.split IN ('test_id','test_final','test_fresh','test_ood','test_noisy')
  AND m.run_id IN ('base','baseline','base-unconstrained','nocopy','nocopy-unconstrained','base-int8')
ORDER BY CASE m.run_id WHEN 'base' THEN 0 WHEN 'baseline' THEN 1 WHEN 'base-unconstrained' THEN 2 WHEN 'nocopy' THEN 3 WHEN 'nocopy-unconstrained' THEN 4 ELSE 5 END, {order}""",
                    fmt={3: pct, 4: pct, 5: pct, 6: pct})
    section("Headline", t, q, "Test sets, 900 incidents each:\n\n"
            "* `test_id`: in distribution. New values, phrasing the model has seen.\n"
            "* `test_final`: **held-out, final.** 36 templates, component names and device families written after iteration 2 and before the final model was trained. Scored once; nothing was changed afterwards.\n"
            "* `test_fresh`: held-out, development set B. Plain domain wording. Read during error analysis after iteration 2.\n"
            "* `test_ood`: held-out, development set A. Deliberately free paraphrase, written before any training. Read during error analysis after iteration 1.\n"
            "* `test_noisy`: typos, shouting and two to four unrelated lines; none of these in training.\n\n"
            "Runs: `base` is Sluice; `baseline` the TF-IDF + regex pipeline; `base-unconstrained` the same weights with the schema state machine off; "
            "`nocopy` a model trained without the copy head (if present); `base-int8` the weights the browser runs.")

    if STATS:
        rows = []
        for sp, name in SETS:
            if sp in STATS:
                st, c = STATS[sp], STATS[sp]["vs_baseline"]
                rows.append([name, f"{pct(st['base'][0])} ({pct(st['base'][1])} to {pct(st['base'][2])})", f"{pct(st['baseline'][0])} ({pct(st['baseline'][1])} to {pct(st['baseline'][2])})",
                             f"{pts(c['diff'])} ({pts(c['diff_lo'])} to {pts(c['diff_hi'])})", c["only_a_right"], c["only_b_right"], pval(c["p"])])
        section("Uncertainty", md_table(["Test set", "Sluice (95% interval)", "Baseline (95% interval)", "Difference, points", "Only Sluice right", "Only baseline right", "McNemar"], rows),
                "SELECT a.exact, b.exact FROM predictions a JOIN predictions b ON b.sample_id = a.sample_id AND b.run_id = 'baseline' "
                "JOIN samples s ON s.id = a.sample_id WHERE a.run_id = 'base' AND s.split = ?",
                "Percentile bootstrap over the 900 incidents of each set (4,000 resamples, `sluice/stats.py`); the difference is paired on the same incidents, "
                "and the last column is an exact McNemar test on the incidents where the two systems disagree. "
                "These intervals describe sampling of test incidents. The base model was trained once, so they say nothing about run-to-run variation.")

    nc = RUNS.get("nocopy")
    if nc and "test_final" in nc["metrics"]:
        b_, u_, nu_ = RUNS["base"]["metrics"], RUNS["base-unconstrained"]["metrics"], RUNS.get("nocopy-unconstrained", {}).get("metrics", {})
        rows = [["Copy head (Sluice)"] + [pct(b_[s]["exact"]) for s, _ in SETS] + [pct(u_["test_final"]["halluc"])],
                ["No copy head"] + [pct(nc["metrics"][s]["exact"]) for s, _ in SETS] + [pct(nu_["test_final"]["halluc"]) if "test_final" in nu_ else "n/a"]]
        section("Ablation: the copy head", md_table(["Exact match, constrained"] + [n for _, n in SETS] + ["Invented value, constraint off (final)"], rows),
                "SELECT run_id, split, exact_match, hallucination_rate FROM run_split_metrics WHERE run_id IN ('base', 'nocopy', 'base-unconstrained', 'nocopy-unconstrained')",
                "Same data, same optimiser settings, same number of steps; the only change is that the output distribution is a plain vocabulary softmax "
                "(`python -m sluice.train --run nocopy --no-copy`). Both rows use the schema constraint, so the no-copy model's values are still forced to be "
                "spans of the input: it has to spell each value token by token from the vocabulary instead of pointing at it. One training run each.")

    gate = RUNS.get("gate", {}).get("metrics", {})
    if gate.get("base"):
        rows = []
        for key, name in (("base", "Base model"), ("audio", "With the audio adapter merged")):
            if key in gate:
                for cond, cname in (("in_distribution", "seen wording"), ("held_out", "held-out wording")):
                    m = gate[key][cond]
                    rows.append([f"{name}, {cname}", f"{m['probe_auroc']:.3f}", f"{m['mean_probe_auroc']:.3f}", f"{m['confidence_auroc']:.3f}", pct(m["incidents_kept"]), pct(m["unrelated_rejected"]), pct(m["unrelated_rejected_by_confidence"])])
        section("Relevance gate", md_table(["", "AUROC, probe", "AUROC, mean-only probe", "AUROC, decoder confidence", "Incidents kept", "Unrelated rejected", "Unrelated rejected by confidence"], rows),
                "SELECT metrics FROM runs WHERE run_id = 'gate'",
                "The extractor always answers with one of its event types, so a whole-log run needs something that says \"not mine\". "
                "The gate is a logistic regression on the frozen encoder's pooled states (mean and max over tokens), fitted on 1,500 incident lines and 1,500 unrelated "
                "warning and error lines (`sluice/gate.py`). Each row scores 600 incident lines against 600 unrelated lines from templates and components that were not used to fit it. "
                f"The threshold ({gate['base']['threshold']:.2f} for the base model) keeps 95% of validation incidents and was set without the held-out lines. "
                "*Rejected by confidence* thresholds the decoder's confidence instead, at the same share of incidents kept. "
                "The choice of pooling (mean and max instead of mean alone) was made on the held-out lines, so the probe column is slightly optimistic for held-out wording.")
    mn = RUNS.get("mine", {}).get("metrics")
    if mn:
        section("Whole-log mode, end to end", md_table(["Lines", "Warning or worse", "Labelled incidents", "Reported", "Correctly reported", "Precision", "Recall", "Exact, of found", "Found and exact"],
                [[f"{mn['lines']:,}", f"{mn['candidates']:,}", mn["labelled"], mn["reported"], mn["true_positives"], pct(mn["precision"]), pct(mn["recall"]), pct(mn["exact_on_found"]), pct(mn["end_to_end"])]]),
                "SELECT metrics FROM runs WHERE run_id = 'mine'",
                f"{mn['files']} generated logcat files: routine info/debug chatter, about 10% incident lines in held-out (final-set) wording and about 15% warnings and errors from "
                "unrelated components in held-out wording (`Generator.log_file`). Every line at warning level or worse goes through the model alone; the gate decides whether its record is reported. "
                "*Found and exact* is the end-to-end figure: the share of labelled incidents that were reported with every field right.")

    ra = RUNS.get("real-android", {}).get("metrics")
    if ra and ra.get("candidates"):
        section("Whole-log mode on a real Android log", md_table(["Component", "Warning and error lines", "Kept by the gate", "Highest relevance"],
                [[c["component"], c["lines"], c["kept"], f"{c['max_relevance']:.2f}"] for c in ra["components"]]),
                "SELECT metrics FROM runs WHERE run_id = 'real-android'",
                f"The {ra['lines']:,}-line Android sample of the Loghub collection (Zhu et al., ISSRE 2023; https://github.com/logpai/loghub), a real framework log from a phone. "
                f"No line of it was used for training or for fitting the gate. {ra['candidates']} lines are at warning level or worse ({ra['distinct_messages']} distinct messages); "
                f"{ra['in_scope_candidates']} of them come from a camera, codec or display component. The gate set aside {ra['rejected']} and kept {ra['kept']} "
                f"(threshold {ra['threshold']:.2f}, highest score {ra['max_relevance']:.2f}); the decoder's own confidence reached 0.5 on {ra['confidence_at_least_half']} of them. "
                "This measures false alarms on real unrelated warnings and errors. It says nothing about finding real incidents, because the sample contains none. "
                "Reproduce with `python scripts/real_logs.py` (downloads the log; it is not redistributed here).")

    if LLM:
        llm, D = LLM, LLMD
        section("Against a pretrained LLM", llm_table(),
                "web/data/llm_comparison.json (written by notebooks/llm_comparison.ipynb)",
                f"{llm['model']} ({D['params_m']} M parameters, {D['params_ratio']} times Sluice), prompted with the schema and two examples, then fine-tuned with a rank-{llm['lora']['rank']} LoRA adapter "
                f"({llm['lora']['trainable_params']:,} trainable parameters, {D['trainable_pct']} of the model) on {llm['n_train']:,} training incidents for {llm['epochs']} epoch: "
                f"{llm['train_minutes']} minutes on a {llm['gpu']}, peak GPU memory {llm.get('train_peak_gpu_gb', 'n/a')} GB. "
                f"{llm['n_eval']} incidents per test set, drawn once with seed {llm['seed']}, the same ones for every system, so Sluice's figures differ slightly from the 900-incident table above. "
                f"The difference is paired, with a 95% bootstrap interval. The settings were fixed before the run and the final held-out set was scored once; it is one fine-tuning run. "
                f"The LLM decodes freely, without Sluice's schema constraint: *valid* is the share of its outputs that parse and pass the schema, *invented* the share with a copied field whose value is not in the input. "
                f"Speed, on the same Colab machine: the fine-tuned LLM takes {llm['single_request_ms_gpu']:,.0f} ms for one incident on the {llm['gpu']} and about {D['batched_ms']} ms per incident in batches of 32 "
                f"(adapter not merged, plain `generate`; not optimised); Sluice takes {llm['sluice_cpu_ms']} ms on that machine's CPU. Measured {llm['date']} with transformers {llm['versions']['transformers']} and peft {llm['versions']['peft']}.")
    cs = RUNS.get("cascade", {}).get("metrics")
    if cs:
        seeds = cs["llm_seeds"]
        section("The fine-tuned LLM over three seeds",
                md_table(["Exact match"] + [f"Seed {s}" for s in cs["seeds"]] + ["Mean", "Sluice, same incidents"],
                         [[name] + [pct(v) for v in seeds[sp]["exact"]] + [f"**{pct(cs['splits'][sp]['llm_mean'])}**", pct(cs["splits"][sp]["sluice"])] for sp, name in SETS if sp in seeds]),
                "SELECT json_extract(metrics, '$.llm_seeds') FROM runs WHERE run_id = 'cascade'  -- per-incident verdicts: web/data/llm_followup.json",
                f"The fine-tuning of the comparison above, repeated with seeds {', '.join(map(str, cs['seeds'][:-1]))} and {cs['seeds'][-1]}: the seed sets the adapters' starting values and the order of the training data. "
                f"About {np.mean(cs['train_minutes']):.1f} minutes each. The spread between seeds is several points on the held-out sets, so single-run differences of that size should not be read as real. "
                + (f"The run in the table above used seed {LLM['seed']} as well, with the same order of training data, and got {pct(LLM['splits']['test_final']['llm_finetuned']['exact'])} on the final held-out set "
                   f"where seed {cs['seeds'][0]} here got {pct(seeds['test_final']['exact'][0])}: training on a GPU does not repeat bit for bit. " if LLM and LLM.get("seed") == cs["seeds"][0] else "")
                + (f"One request at a time takes {XD['separate_ms']} ms with the adapter as a separate layer and {XD['merged_ms']} ms with it merged into the weights (Tesla T4)." if "merged_ms" in XD else ""))
        section("Cascade: Sluice first, the LLM for what it is unsure about", cascade_table(),
                "SELECT metrics FROM runs WHERE run_id = 'cascade'  (scripts/cascade.py)",
                f"Each test incident goes to Sluice; if its confidence is below the threshold, the fine-tuned LLM's answer is used instead (mean over the three seeds of the previous section). The thresholds were fixed in advance and nothing was fitted. "
                f"On noisy but familiar input, sending {XD['casc_noisy_08_sent']} of incidents to the LLM gives {XD['casc_noisy_08']}, as good as the LLM alone ({XD['casc_noisy_llm']}). "
                f"On unseen wording it helps less: sending {XD['casc_final_08_sent']} of the final held-out set gives {XD['casc_final_08']}, and half of it {XD['casc_final_half']}, against {XD['llm_final_mean']} for the LLM alone. "
                f"The reason is that Sluice is often confidently wrong on wording it has not seen: a confidence threshold of 0.8 catches {XD['caught_final_08']} of its errors on that set. "
                f"Worked out from the two models' stored answers; they were not run together as one service. "
                f"Reproduce: run `notebooks/followup.ipynb` on a GPU, then `python scripts/cascade.py --from sluice_followup.json`, which publishes the LLM's verdicts and keeps the real-log samples out of the repository.")
    if LLM:
        llm, D = LLM, LLMD
        r = llm.get("real_logs_full")
        if r and r.get("examined"):
            name = lambda c: "(tag not parsed)" if c["component"] == "?" else c["component"]
            kept_first = sorted(r["components"], key=lambda c: (-c["kept"], -c["lines"]))[:12]
            section("Whole-log mode on the full real Android log, with the first gate",
                    md_table(["Component", "Sounds like camera, codec or display", "Lines examined", "Kept by the gate", "Highest relevance"],
                             [[name(c), "yes" if c["in_scope"] else "", f"{c['lines']:,}", f"{c['kept']:,}", f"{c['max_relevance']:.2f}"] for c in kept_first]) + "\n\n" +
                    md_table(["Line the gate kept", "Record Sluice extracted", "Relevance"],
                             [["`" + e["text"][:150].replace("|", "/") + "`", "`" + json.dumps(e["record"]) + "`", f"{e['relevance']:.2f}"] for e in r["examples_kept"][:6]]),
                    "web/data/llm_comparison.json, key real_logs_full (written by notebooks/llm_comparison.ipynb, part 4)",
                    f"Android_v1 of the Loghub collection (Zhu et al., ISSRE 2023; https://github.com/logpai/loghub): {D['real_lines']} lines from a real phone, {D['real_candidates']} at warning level or worse. "
                    f"An evenly spaced sample of {D['real_examined']} of those ({D['real_distinct']} distinct messages) went through the model and the gate. The gate kept {D['real_kept']} ({D['real_kept_pct']}). "
                    + (f"None of the kept lines came from a component whose name suggests camera, codec or display, so by that measure all are false alarms (the second table shows what it mistook for incidents); "
                       f"{D['real_top_kept']} of the {D['real_kept']} ({D['real_top_share']}) are from `{D['real_top']}`. At that rate the whole log would raise about {D['real_scaled']} false alarms, "
                       f"That gate had been fitted on about thirty synthetic kinds of unrelated error only; the next section refits it with real ones. "
                       if r["kept"] and r["in_scope_kept"] == 0 else f"{D['real_in_scope_kept']} of the kept lines came from components whose names suggest camera, codec or display. ") +
                    f"{D['real_in_scope']} sampled lines came from components that sound in scope (mostly user-interface classes with \"Panel\" in the name) and the gate kept {D['real_in_scope_kept']} of them. "
                    f"The log has no labels; whether it contains incidents of a kind Sluice knows was checked afterwards by reading its multimedia messages (two sections below). "
                    f"The later sections count slightly fewer lines for the same file: they count newline characters, while this run counted with `str.splitlines`, which also breaks on a few control characters. "
                    f"The component could not be read for {D['real_unparsed']} lines whose tag is padded with spaces (a parsing slip in this run, fixed in `scripts/real_logs.py` since); "
                    f"it affects the grouping above and the in-scope count, not the gate's decisions. The table lists the components with the most kept lines.")
    gr = RUNS.get("gate", {}).get("metrics", {}).get("base", {}).get("real")
    if gr:
        a, b = gr["generated_only"], gr["with_real_lines"]
        section("Relevance gate refitted with real lines",
                md_table(["Later lines of the real log (none from a camera, codec, display or audio component)", "Lines", "Kept by the first gate", "Kept by the refitted gate"],
                         [["All", f"{gr['n']:,}", f"{a['kept']:,} ({pct(a['false_alarm_rate'])})", f"{b['kept']:,} ({pct(b['false_alarm_rate'])})"],
                          ["From components the refit saw examples of", f"{gr['n_seen_components']:,}", pct(a["false_alarm_rate_seen_components"]), pct(b["false_alarm_rate_seen_components"])],
                          ["The same, counting only messages it was not shown", f"{gr['n_seen_components_new_messages']:,}", pct(a["false_alarm_rate_seen_components_new_messages"]), pct(b["false_alarm_rate_seen_components_new_messages"])],
                          ["From components it never saw", f"{gr['n_unseen_components']:,}", pct(a["false_alarm_rate_unseen_components"]), pct(b["false_alarm_rate_unseen_components"])]]),
                "SELECT json_extract(metrics, '$.base.real') FROM runs WHERE run_id = 'gate'",
                f"The first gate was fitted on generated lines only and raised false alarms on a real phone log (previous section). It was refitted with {gr['n_fit']:,} real warning and error lines added as unrelated examples: "
                f"one per distinct message, from the first half of the Loghub Android log, from half of its components (chosen by a hash of the name), none from a multimedia component. "
                f"Both gates were then scored on the same {gr['n']:,} lines from the second half of the log. On components the refit had examples of, false alarms go to "
                f"{pct(b['false_alarm_rate_seen_components'])}; on components it never saw they only fall from {pct(a['false_alarm_rate_unseen_components'])} to {pct(b['false_alarm_rate_unseen_components'])}, "
                f"and {XD['gate_worst_kept']} of the remaining {b['kept']} are from `{XD['gate_worst']}`. So real examples fix what they cover and do not generalise to unseen kinds of message. "
                f"A phone repeats itself: {gr['n_seen_components'] - gr['n_seen_components_new_messages']:,} of the {gr['n_seen_components']:,} later lines from known components carry a message the refit had already been shown (numbers aside), "
                f"so that row mostly measures recognising the same message again; the row for messages it was not shown is the stricter test, and with {gr['n_seen_components_new_messages']} lines a small one. "
                f"On the generated test lines the refit changes little: {XD['gate_held_kept']} of held-out incidents kept ({XD['gate_held_kept_before']} before), {XD['gate_held_rejected']} of generated unrelated lines rejected ({XD['gate_held_rejected_before']} before). "
                f"A kept line counts as a false alarm here because its component is not a camera, codec, display or audio one. "
                f"Reproduce: `python scripts/real_logs.py --full`, then `python -m sluice.gate`.")
    rm = RUNS.get("real-media", {}).get("metrics")
    if rm:
        L = rm["by_label"]
        name = {"not_a_failure": "Not a failure (traces, status and statistics logged at error level)", "failure_other_kind": "A failure of a kind Sluice has no event for",
                "failure_known_kind": "A failure of a kind in Sluice's event list", "unclear": "Unclear"}
        section("The real log's own multimedia messages",
                md_table(["Reading of the message", "Distinct messages", "Lines", "Messages kept by the gate"],
                         [[name[k], v["messages"], f"{v['lines']:,}", v["kept_messages"]] for k, v in sorted(L.items(), key=lambda kv: -kv[1]["messages"])]) + "\n\n" +
                md_table(["Message", "Kind, by reading", "Kept by the gate", "Sluice read it as"],
                         [["`" + x["message"][:70].replace("|", "/") + "`", x["event"], "yes" if x["kept"] else "no", x["event_read"]] for x in rm["known_kind"]]),
                "SELECT metrics FROM runs WHERE run_id = 'real-media'; labels in artifacts/real_media_labels.json",
                f"The real Android log has {rm['lines']:,} warning and error lines from components whose names suggest camera, codec, display or audio: {rm['messages']} distinct messages. "
                f"Each was labelled by reading it (one reading, a first pass made with an AI assistant and not checked by a domain expert; the labels are in the repository to be checked). "
                f"{XD['media_failures']} report a failure. Only {XD['media_known']} of those are of a kind in Sluice's event list, which was written for this project and not derived from real logs. "
                f"The gate kept {XD['media_known_kept']} of those {XD['media_known']}; without the gate, Sluice names the right event for {XD['media_event_right']} and gets event and component name both right for {XD['media_full_right']} (for the three it named correctly, it stopped copying the component name one token early, `VideoCapabiliti`; the real lines have no labels for the other fields). Failures labelled as audio are read with the audio adapter, everything else with the base model. "
                f"So on this real log whole-log mode finds none of the incidents it could in principle have found. The event list and the training data would have to come from real logs. "
                f"Reproduce: `python scripts/real_logs.py --full`, then `python scripts/real_media.py`.")

    import re
    from sluice import datagen as dg
    words = lambda t: {w for w in re.findall(r"[a-z]{3,}", re.sub(r"\{\w+\}", " ", t).lower())}
    rows = []
    for pool, name in (("final", "Held-out, final"), ("fresh", "Held-out, dev B"), ("ood", "Held-out, dev A")):
        ov = []
        for e, spec in dg.E.items():
            if spec["sub"] != "audio" and pool in spec:
                seen = set().union(*(words(x) for x in spec["train"] + dg.CUES[e]))
                ov += [len(words(x) & seen) / max(1, len(words(x))) for x in spec[pool]]
        rows.append([name, len(ov), pct(sum(ov) / len(ov), 0)])
    section("How far the held-out sets are from training", md_table(["Set", "Templates", "Mean shared vocabulary"], rows),
            note="Share of a held-out template's words (three letters or more) that occur in the training messages of the same event. "
                 "An objective check that the final set was not written to be easier than development set B.")

    for split, name in (("test_final", "held-out, final"), ("test_ood", "held-out, dev A")):
        t, q = sql_table(f"""
SELECT a.field, a.tp + a.fn AS labelled, a.precision AS sluice_p, a.recall AS sluice_r, a.f1 AS sluice_f1, b.f1 AS baseline_f1
FROM field_f1 a JOIN field_f1 b ON b.field = a.field AND b.split = a.split AND b.run_id = 'baseline'
WHERE a.run_id = 'base' AND a.split = '{split}' ORDER BY a.f1""", fmt={2: pct, 3: pct, 4: pct, 5: pct})
        section(f"Field-level scores, {name}", t, q)

    held = ",".join("'%s'" % x for x in sorted(dg.HELD_OUT_TAGS))
    t, q = sql_table(f"""
SELECT s.split, CASE WHEN json_extract(s.label, '$.comp') IN ({held}) THEN 'held-out name' ELSE 'name seen in training' END AS component_name,
       COUNT(*) AS n, ROUND(AVG(json_extract(p.pred, '$.comp') = json_extract(s.label, '$.comp')), 4) AS component_correct
FROM predictions p JOIN samples s ON s.id = p.sample_id
WHERE p.run_id = 'base' AND s.split IN ('test_final', 'test_fresh', 'test_ood') GROUP BY 1, 2 ORDER BY 1, 2""", fmt={3: pct})
    i2 = RUNS.get("base-iter2", {}).get("metrics", {}).get("test_fresh", {})
    section("Copying component names it has never seen", t, q,
            f"In iteration 2 this was {pct(i2.get('comp_acc_held_out_names'))} for held-out names against {pct(i2.get('comp_acc_seen_names'))} for seen ones (dev B): "
            "the names were a closed list in training and the model memorised them. Iteration 3 samples a third of the names at random.")

    t, q = sql_table("""
SELECT s.split,
       ROUND(AVG(u.hallucinated), 4) AS hallucinated_constraint_off, ROUND(AVG(1 - u.valid), 4) AS invalid_constraint_off,
       ROUND(AVG(c.hallucinated), 4) AS hallucinated_constraint_on,  ROUND(AVG(1 - c.valid), 4) AS invalid_constraint_on,
       ROUND(AVG(u.exact), 4) AS exact_off, ROUND(AVG(c.exact), 4) AS exact_on
FROM predictions u JOIN predictions c ON c.sample_id = u.sample_id AND c.run_id = 'base'
JOIN samples s ON s.id = u.sample_id
WHERE u.run_id = 'base-unconstrained' AND s.split LIKE 'test%' GROUP BY s.split""", fmt={i: pct for i in range(1, 7)})
    section("What the schema constraint prevents", t, q, "Same weights, decoded with and without the state machine.")

    lora = [(k, v) for k, v in RUNS.items() if v["kind"] in ("lora", "full_ft") and "audio_test_id" in v["metrics"]]
    if lora:
        rows = []
        for k, v in sorted(lora, key=lambda kv: (kv[1]["config"]["trainable_params"], kv[0])):
            c, m = v["config"], v["metrics"]
            rows.append([f"`{k}`", c["targets"], c["r"] or "", c["lr"], c["n_audio"], "yes" if c["replay"] else "no", f"{c['trainable_params']:,}",
                         pct(m["audio_test_id"]["exact"]), pct(m["audio_test_ood"]["exact"]), pct(m["test_id"]["exact"])])
        section("Fine-tuning study: adding the audio subsystem", md_table(
            ["Run", "Adapted", "Rank", "LR", "Audio labels", "Replay", "Trainable", "Audio", "Audio held-out", "Original 3"], rows),
            "SELECT run_id, config, metrics FROM runs WHERE kind IN ('lora', 'full_ft')",
            f"Base model: {pct(RUNS['base']['metrics']['test_id']['exact'])} on the original subsystems, "
            f"{pct(RUNS['base-on-audio']['metrics']['audio_test_id']['exact'])} on audio (it has never seen audio). "
            "400 steps, batch 32; each row is one run (ids ending `-s1`, `-s2` repeat a configuration with another seed). *Replay* mixes an equal number of base incidents into the adaptation data. "
            "*Original 3* is exact match on `test_id` with the adapted weights. *Audio held-out* uses free-paraphrase templates (the audio counterpart of dev A).")

    if SEEDS:
        rows = [[f"`{k}`", v["n"], f"{pct(v['audio']['mean'])} ({pct(v['audio']['min'])} to {pct(v['audio']['max'])})", f"{pct(v['audio_ood']['mean'])} ({pct(v['audio_ood']['min'])} to {pct(v['audio_ood']['max'])})",
                 f"{pct(v['original']['mean'])} ({pct(v['original']['min'])} to {pct(v['original']['max'])})"] for k, v in sorted(SEEDS.items(), key=lambda kv: RUNS[kv[0]]["config"]["trainable_params"])]
        section("Fine-tuning study: spread over seeds", md_table(["Configuration", "Runs", "Audio, mean (range)", "Audio held-out, mean (range)", "Original 3, mean (range)"], rows),
                "SELECT run_id, json_extract(config, '$.seed'), metrics FROM runs WHERE kind IN ('lora', 'full_ft')",
                "The configurations the conclusions rest on, repeated with three seeds (the seed changes the adapter initialisation, the batch order and which base incidents are replayed). "
                "Everything else in the sweep is a single run.")

    rc = {s: risk_coverage(con, "base", s) for s, _ in SETS}
    keep = [i for i, p in enumerate(rc["test_id"]) if round(p["coverage"] * 100) % 10 == 0]
    section("Accuracy against coverage", md_table(["Coverage"] + [n for _, n in SETS] + ["Threshold (held-out, final)"],
            [[pct(rc["test_id"][i]["coverage"], 0)] + [pct(rc[s][i]["accuracy"]) for s, _ in SETS] + [f"{rc['test_final'][i]['threshold']:.3f}"] for i in keep]),
            "SELECT p.conf, p.exact FROM predictions p JOIN samples s ON s.id = p.sample_id WHERE p.run_id = 'base' AND s.split = ? ORDER BY p.conf DESC",
            "Predictions ranked by confidence (product of the model's token probabilities). Each row keeps the most confident share and reports exact match on it; "
            "the rest would be escalated.")

    tpl = ood_template_overlap(con)
    lab = {"test_final": "final", "test_fresh": "dev B", "test_ood": "dev A"}
    section("Held-out templates", md_table(["Set", "Template", "Shared vocabulary", "Event accuracy", "Exact match", "n"],
            [[lab[t["set"]], f"`{t['text']}`", pct(t["overlap"], 0), pct(t["evt_acc"], 0), pct(t["exact"], 0), t["n"]]
             for t in sorted(tpl, key=lambda t: (list(lab).index(t["set"]), t["evt_acc"]))]), anchor="held-out-templates",
            note="*Shared vocabulary*: share of the template's content words that occur in the training messages (templates and cue phrases) of the same event.")

    i1, i2 = RUNS.get("base-iter1"), RUNS.get("base-iter2")
    if i1 and i2:
        b, bl = RUNS["base"]["metrics"], RUNS["baseline"]["metrics"]
        g = lambda m, s: pct(m[s]["exact"]) if s in m else "not built yet"
        cols = ("test_id", "test_ood", "test_fresh", "test_noisy")
        section("Iteration log", md_table(["", "In distribution", "Held-out, dev A", "Held-out, dev B", "Noisy"],
                [["1. Templates only", *(g(i1["metrics"], s) for s in cols)],
                 ["2. + fragment-composed messages, variable context, token dropout", *(g(i2["metrics"], s) for s in cols)],
                 ["3. + sampled component and device names, partial cues (final)", *(g(b, s) for s in cols)],
                 ["Classical baseline, iteration-3 data", *(g(bl, s) for s in cols)]]),
                note="Each iteration came out of reading failures in this database, and each changed the training data, not the architecture. "
                     "The test sets are regenerated with each dataset version (same templates, new sampled values), so rows are not on byte-identical inputs. "
                     "Iterations 1 and 2 survive only as these headline numbers (runs `base-iter1`, `base-iter2`).")

    b = RUNS["base"]
    q8 = RUNS.get("base-int8", {}).get("metrics", {})
    rows = [["Parameters", f"{b['config']['params']:,}"], ["Training time", f"{b['metrics']['train_seconds'] / 60:.1f} min, 2 CPU cores"],
            ["PyTorch latency, one request", f"{b['metrics']['latency_single_ms']['p50']} ms median / {b['metrics']['latency_single_ms']['p95']} ms p95"]]
    if q8:
        rows += [["Weights float32", f"{q8['bytes_fp32'] / 1e6:.2f} MB"], ["Weights int8", f"{q8['bytes_int8'] / 1e6:.2f} MB"]]
    section("Size and speed", md_table(["", ""], rows))
    (ROOT / "docs" / "RESULTS.md").write_text("\n".join(out))
    print("wrote docs/RESULTS.md")


if __name__ == "__main__":
    results()
    render_templates()
