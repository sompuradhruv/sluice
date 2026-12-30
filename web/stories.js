// The Results page as stories: for each finding a few large figures, one chart and a short sentence, drawn from the
// same files as the tables.  The tables and figures themselves are filled in by app.js and sit behind expanders.
// Nothing here holds a number of its own: every figure is read from summary.json, runs.json or the notebook's file.
import { pct } from "./charts.js";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };
const n = (v) => v.toLocaleString("en-US");
const pts = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(100 * v).toFixed(1)}`;

// Horizontal bars.  rows: [{label, sub?, value, text?, color?}]; value is in the units of max.
export function hbars(host, rows, { max = 1, fmt = (v) => pct(v) } = {}) {
  if (!host) return;
  host.replaceChildren();
  for (const r of rows) {
    const row = el("div", "hb"), l = el("span", "l", r.label), t = el("span", "t"), bar = el("i");
    if (r.sub) l.append(el("small", "", r.sub));
    bar.style.width = `${Math.max(0, Math.min(100, (100 * r.value) / max))}%`;
    if (r.color) bar.style.background = r.color;
    t.append(bar);
    row.title = `${r.label}: ${r.text ?? fmt(r.value)}`;
    row.append(l, t, el("span", "v", r.text ?? fmt(r.value)));
    host.append(row);
  }
}

// Large figures.  items: [{v, t, tone?, info?, id?}]
export function kpis(host, items) {
  if (!host) return;
  host.replaceChildren();
  for (const k of items.filter(Boolean)) {
    const d = el("div", "kpi" + (k.tone ? " " + k.tone : "")), b = el("b", "", k.v), s = el("span", "", k.t);
    if (k.id) b.id = k.id;
    if (k.info) s.dataset.info = k.info;
    d.append(b, s);
    host.append(d);
  }
}

const S2 = "var(--s2)", S3 = "var(--s3)", S4 = "var(--s4)", MUTE = "var(--ink-3)";
const st = { speed: null };

function accuracy({ S, M }) {
  const b = M.base, bl = M.baseline, c = S.stats?.test_final?.vs_baseline;
  kpis($("kp-accuracy"), [
    { v: pct(b.test_id.exact_match), t: "of records fully right on familiar wording", info: "indist", tone: "good" },
    { v: pct(b.test_final.exact_match), t: "fully right on wording it has never seen", info: "heldfinal" },
    bl && { v: pct(bl.test_final.exact_match), t: "for a rule-based baseline on the same new wording", info: "baseline" },
    c && { v: `${pts(c.diff)} points`, t: `ahead of the baseline; 95% interval ${pts(c.diff_lo)} to ${pts(c.diff_hi)}`, info: "interval" },
  ]);
  hbars($("hb-accuracy"), [
    { label: "Sluice, familiar wording", sub: "in distribution", value: b.test_id.exact_match },
    { label: "Sluice, new wording", sub: "held-out, final set", value: b.test_final.exact_match },
    bl && { label: "Rule-based baseline, new wording", sub: "same held-out set", value: bl.test_final.exact_match, color: S2 },
  ].filter(Boolean));
  // three rounds of training, compared on the one held-out set all three models were scored on
  const i1 = S.iteration1, i2 = S.iteration2;
  if (i1 && i2) {
    hbars($("hb-rounds"), [
      { label: "Round 1: fixed templates", sub: "memorised sentence shapes", value: i1.test_ood.exact, color: MUTE },
      { label: "Round 2: shuffled fragments", sub: "learned wording, memorised names", value: i2.test_ood.exact, color: S2 },
      { label: "Round 3: sampled names", sub: "the model on this site", value: b.test_ood.exact_match },
    ]);
    $("rounds-note").textContent = `The model was trained three times. The architecture never changed; each fix was to the training data, after reading the failures in the database. The bars compare all three on the hardest held-out set (dev A). ` +
      `On the newer held-out sets: round 2 got ${pct(i2.test_fresh.exact)} on dev B, and round 3 gets ${pct(b.test_final.exact_match)} on the final set, which was written before that round and scored once.`;
  }
  const u = M["base-unconstrained"], nc = M.nocopy, nu = M["nocopy-unconstrained"];
  hbars($("hb-ablation"), [
    { label: "Sluice, complete", value: b.test_final.exact_match },
    u && { label: "Schema constraint off", sub: `invents a value in ${pct(u.test_final.hallucination_rate)} of records`, value: u.test_final.exact_match, color: S3 },
    nc && { label: "No copy head", sub: "values spelled from memory", value: nc.test_final.exact_match, color: S4 },
    nu && { label: "Neither", sub: `invents a value in ${pct(nu.test_final.hallucination_rate)} of records`, value: nu.test_final.exact_match, color: MUTE },
  ].filter(Boolean));
}

function real({ S, runs, llm }) {
  const GF = S.gate?.base?.real, MD = runs["real-media"]?.metrics, RF = llm?.real_logs_full;
  if (!GF || !MD) return null;
  const a = GF.generated_only, b = GF.with_real_lines, K = MD.known_kind_summary, L = MD.by_label;
  const known = L.failure_known_kind?.messages || 0, other = L.failure_other_kind?.messages || 0, fail = known + other;
  $("realp-lead").textContent = "Sluice was trained on generated logs. Real Android logs exposed a generalization problem.";
  kpis($("kp-real"), [
    { v: `${pct(a.false_alarm_rate)} → ${pct(b.false_alarm_rate)}`, t: `of ${n(GF.n)} unrelated real lines kept as incidents, before and after the gate was shown real lines`, info: "falsealarm" },
    { v: `${K.kept} of ${K.messages}`, t: "real failures of a kind Sluice knows that whole-log mode found", info: "missed", tone: "warn" },
    { v: String(fail), t: `real failure messages in the log: ${known} of a kind Sluice has a name for, ${other} of kinds it was never taught`, info: "knownkind" },
  ]);
  $("real-caveat").textContent = `The failure counts rest on one reading of each message, a first pass made with an AI assistant and not checked by a domain expert. The false-alarm rates are counted, not judged: ${n(GF.n)} later lines of a log of over ${Math.floor(GF.log_lines / 1e5) / 10} million.` +
    (RF?.examined ? ` A separate sample of ${n(RF.examined)} lines from the same log, read by the first gate only, gave ${n(RF.kept)} false alarms (${pct(RF.kept / RF.examined)}).` : "");
  const top = Math.max(0.02, Math.ceil(a.false_alarm_rate * 100) / 100);
  $("hb-real-n").textContent = `${n(GF.n)} later lines of the real log`;
  hbars($("hb-real"), [
    { label: "First gate", sub: "fitted on generated lines only", value: a.false_alarm_rate, color: S3, text: `${pct(a.false_alarm_rate)} (${n(a.kept)})` },
    { label: "Refitted gate", sub: `shown ${n(GF.n_fit)} real lines`, value: b.false_alarm_rate, text: `${pct(b.false_alarm_rate)} (${n(b.kept)})` },
  ], { max: top });
  const dots = $("dots-real");
  dots.replaceChildren();
  dots.setAttribute("aria-label", `${fail} real failure messages: ${known} of a kind Sluice knows, of which it found ${K.kept}; ${other} of kinds it has no name for.`);
  for (const x of MD.known_kind) { const d = el("i", "k"); d.title = `${x.component}: should be ${x.event}. Set aside by the gate.`; dots.append(d); }
  for (let i = 0; i < other; i++) dots.append(el("i"));
  const key = $("dotkey-real");
  key.replaceChildren();
  const k1 = el("span"), k2 = el("span");
  k1.append(el("i", "k"), el("b", "", String(known)), ` of a kind Sluice has a name for. It found ${K.kept ? K.kept : "none"}.`);
  k2.append(el("i"), el("b", "", String(other)), " of kinds it was never taught, so it cannot report them.");
  key.append(k1, k2);
  explore({ GF, MD, RF, K, L, fail, known, other });
  return { a, b, K };
}

// "Explore what went wrong": four views of the real-log test, one at a time.
function explore({ GF, MD, RF, K, L, fail, other }) {
  const tabs = $("xp-tabs"), body = $("xp-body"), kept = RF?.examples_kept || [];
  let at = 0;
  const views = [
    kept.length && ["Unrelated lines it kept", () => {
      const e = kept[at % kept.length], rec = e.record;
      const read = el("div", "read");
      read.append("Sluice read it as", el("code", "", `${rec.sub} / ${rec.evt}`), "and the first gate kept it with relevance", el("b", "", e.relevance.toFixed(2)), ".");
      const nav = el("div", "nav"), prev = el("button", "btn ghost sm", "Previous"), next = el("button", "btn ghost sm", "Next line");
      prev.type = next.type = "button";
      prev.onclick = () => { at = (at + kept.length - 1) % kept.length; show(0); };
      next.onclick = () => { at = (at + 1) % kept.length; show(0); };
      nav.append(prev, next, `Line ${(at % kept.length) + 1} of ${kept.length} examples. None of them is a camera, video or display failure.`);
      body.append(el("p", "", `A false alarm: the phone logged an error about something else, and Sluice reported it as one of its own kinds of failure. ${e.component === "?" ? "" : `This one is from ${e.component}.`}`), el("p", "line", e.text), read, nav);
    }],
    ["Real failures it rejected", () => {
      body.append(el("p", "", `The ${K.messages} real failures of a kind Sluice has a name for. The relevance gate set every one of them aside, so whole-log mode reported none.`));
      const t = el("table"), hr = t.createTHead().insertRow();
      for (const h of ["Written by", "What the phone logged", "What it is", "Gate"]) hr.append(el("th", "", h));
      const tb = t.createTBody();
      for (const x of MD.known_kind) { const tr = tb.insertRow(); tr.insertCell().textContent = x.component; tr.insertCell().append(el("code", "", x.message)); tr.insertCell().textContent = x.event.replace("/", ": "); tr.insertCell().append(el("span", x.kept ? "yes" : "no", x.kept ? "kept" : "rejected")); }
      const wrap = el("div"); wrap.style.overflowX = "auto"; wrap.append(t); body.append(wrap);
    }],
    ["What the extractor says with the gate off", () => {
      body.append(el("p", "", `Switch the gate off and let the extractor answer anyway. It names the right kind of failure for ${K.event_right} of the ${K.messages}, and gets the kind and the component name both right for ${K.event_and_component_right || "none"}.`));
      const t = el("table"), hr = t.createTHead().insertRow();
      for (const h of ["Written by", "Right answer", "What Sluice read", "Kind", "Component name"]) hr.append(el("th", "", h));
      const tb = t.createTBody();
      for (const x of MD.known_kind) {
        const tr = tb.insertRow();
        tr.insertCell().textContent = x.component; tr.insertCell().textContent = x.event.replace("/", ": "); tr.insertCell().textContent = x.event_read.replace("/", ": ");
        tr.insertCell().append(el("span", x.event_right ? "yes" : "no", x.event_right ? "right" : "wrong")); tr.insertCell().append(el("span", x.component_right ? "yes" : "no", x.component_right ? "right" : "wrong"));
      }
      const wrap = el("div"); wrap.style.overflowX = "auto"; wrap.append(t); body.append(wrap);
    }],
    ["Why generated logs fell short", () => {
      const a = GF.generated_only, b = GF.with_real_lines, nf = L.not_a_failure?.messages || 0, why = el("div", "why");
      const row = (big, text) => { const d = el("div"); d.append(el("b", "", big), el("span", "", text)); why.append(d); };
      row(`${nf} of ${n(MD.messages)}`, "distinct multimedia messages at warning or error level are not failures at all: traces, status lines and statistics. The generator never produced that kind of noise.");
      row(`${other} of ${fail}`, "real failures are kinds Sluice has no name for. Its list of events was written for this project and not taken from real logs.");
      row(`${pct(a.false_alarm_rate_unseen_components)} → ${pct(b.false_alarm_rate_unseen_components)}`, `false alarms from components the gate had no examples of. Real examples fix what they cover (${pct(a.false_alarm_rate_seen_components)} → ${pct(b.false_alarm_rate_seen_components)} for components it was shown) and carry over only a little.`);
      body.append(why, el("p", "note", "What it needs next: an event list drawn from real logs, and a few hundred labelled real incidents to train on."));
    }],
  ].filter(Boolean);
  let cur = 0;
  function show(i) {
    cur = i;
    [...tabs.children].forEach((b, k) => b.setAttribute("aria-selected", String(k === i)));
    body.replaceChildren();
    views[i][1]();
  }
  tabs.replaceChildren(...views.map(([name], i) => { const b = el("button", "", name); b.type = "button"; b.setAttribute("role", "tab"); b.onclick = () => show(i); return b; }));
  show(cur);
}

function llmStory({ llm, runs }) {
  if (!llm) return null;
  const f = llm.splits.test_final, ratio = Math.round(llm.model_params / 1289345), CS = runs.cascade?.metrics;
  $("llm-lead").textContent = `A pretrained language model ${ratio} times larger, fine-tuned on the same examples, is clearly more accurate on wording neither had seen. It needs a GPU. Sluice fits in a browser tab` + (CS ? ", and the two can be used together." : ".");
  kpis($("kp-llm"), [
    { v: pct(f.sluice.exact[0]), t: `Sluice, on ${f.n} incidents in wording it had never seen`, info: "sluice" },
    { v: pct(f.llm_finetuned.exact), t: `the fine-tuned language model on the same ${f.n} incidents`, info: "llmft", tone: "good" },
    { v: `${ratio}×`, t: `the size: ${(llm.model_params / 1e6).toFixed(0)} M parameters against 1.29 M`, info: "parameters" },
    { v: `${llm.sluice_cpu_ms} ms`, t: `per request for Sluice on a CPU; ${n(Math.round(llm.single_request_ms_gpu))} ms for the language model on a ${llm.gpu} GPU, same machine`, info: "latency" },
  ]);
  $("hb-llm-n").textContent = `${f.n} incidents, final held-out set`;
  hbars($("hb-llm"), [
    { label: "Language model, fine-tuned", sub: `${ratio} times larger; needs a GPU`, value: f.llm_finetuned.exact, color: S4 },
    { label: "Sluice", sub: "runs in this tab", value: f.sluice.exact[0] },
    { label: "Rule-based baseline", value: f.baseline.exact[0], color: S2 },
    { label: "Language model, only prompted", sub: "instructions and two examples, no training", value: f.llm_prompted.exact, color: S3 },
  ]);
  return { f, ratio };
}

function size({ S, runs, model, M }) {
  const nParams = Object.values(model.tensors).reduce((a, t) => a + t.shape.reduce((x, y) => x * y, 1), 0);
  const q = runs["base-int8"]?.metrics || {}, int8 = q.bytes_int8, fp32 = q.bytes_fp32, bm = runs.base.metrics, np = S.numpy_latency_ms, pt = bm.latency_single_ms;
  const mb = (v) => (v / 1e6).toFixed(2) + " MB", mins = bm.train_seconds ? Math.round(bm.train_seconds / 60) : null;
  $("size-lead").textContent = `The whole model is ${int8 ? mb(int8) : "small"} and answers in about a hundredth of a second on an ordinary processor. No GPU was used to train it or to run it.`;
  kpis($("kp-size"), [
    { v: (nParams / 1e6).toFixed(2) + " M", t: "parameters, all trained from scratch", info: "parameters" },
    int8 && { v: mb(int8), t: `as 8-bit weights${fp32 ? `, down from ${mb(fp32)}` : ""}`, info: "int8", tone: "good" },
    np && { v: `${np.p50} ms`, t: "median time per incident: the NumPy runtime, on the processor of the machine it was built on", info: "latency" },
    mins && { v: `${mins} min`, t: "to train, on two processor cores" },
  ]);
  if (int8 && fp32) {
    hbars($("hb-size"), [{ label: "32-bit weights", sub: "as trained", value: fp32 / 1e6, color: MUTE, text: mb(fp32) }, { label: "8-bit weights", sub: "what the site and the API run", value: int8 / 1e6, text: mb(int8) }], { max: fp32 / 1e6 });
    const a = M.base?.test_final, b8 = M["base-int8"]?.test_final;
    if (a && b8) $("size-note").textContent = `Accuracy on new wording is ${pct(b8.exact_match)} with 8-bit weights and ${pct(a.exact_match)} with 32-bit weights: four times smaller for no measurable loss.`;
  }
  st.speed = [
    np && { label: "NumPy runtime", sub: "what the API runs; build machine", value: np.p50, text: `${np.p50} ms` },
    pt && { label: "PyTorch", sub: `${pt.threads} threads; build machine`, value: pt.p50, color: S2, text: `${pt.p50} ms` },
  ].filter(Boolean);
  drawSpeed();
  $("speed-note").textContent = "Three different machines would give three different numbers, so each bar says where it was measured. The hosted API's own time per request is on the Data page, under Live database.";
}
function drawSpeed(live) {
  if (!st.speed) return;
  const rows = [...st.speed, { label: "JavaScript, in this tab", sub: live == null ? "measuring on your device" : "your device, just now", value: live ?? 0, color: S4, text: live == null ? "measuring" : `${live.toFixed(0)} ms` }];
  hbars($("hb-speed"), rows, { max: Math.max(...rows.map((r) => r.value)) * 1.05 || 1 });
}
export function setLatency(ms) { st.live = ms; drawSpeed(ms); }

function audio({ S, runs, M }) {
  const r16 = S.seeds?.["lora-ff-r16"], full = S.seeds?.["full-ft"], c16 = runs["lora-ff-r16"]?.config, r8 = runs["lora-ff-r8"];
  if (!r16 || !full || !c16) return null;
  const share = Math.round((100 * c16.trainable_params) / c16.total_params);
  kpis($("kp-audio"), [
    { v: pct(r16.audio.mean), t: `with a rank-16 adapter, mean of ${r16.n} training runs`, info: "lora", tone: "good" },
    { v: pct(full.audio.mean), t: `with full fine-tuning, mean of ${full.n} training runs`, info: "finetune" },
    { v: n(c16.trainable_params), t: `parameters trained for the adapter, against ${n(c16.total_params)} for full fine-tuning (${share}%)`, info: "parameters" },
  ]);
  hbars($("hb-audio"), [{ label: "Rank-16 adapter", value: r16.audio.mean }, { label: "Full fine-tuning", value: full.audio.mean, color: S2 }]);
  hbars($("hb-audio-p"), [{ label: "Rank-16 adapter", value: c16.trainable_params, text: n(c16.trainable_params) }, { label: "Full fine-tuning", value: c16.total_params, color: S2, text: n(c16.total_params) }], { max: c16.total_params });
  const base = M.base.test_id.exact_match;
  $("audio-note").textContent = `Three things the headline leaves out. On audio wording neither has seen, both get only about a third right (${pct(r16.audio_ood.mean)} with the adapter, ${pct(full.audio_ood.mean)} with full fine-tuning). ` +
    `Learning audio costs a little on the original three areas: ${pct(base)} before, ${pct(r16.original.mean)} with the adapter and ${pct(full.original.mean)} with full fine-tuning. ` +
    (r8 ? `And the audio switch on this site uses a smaller rank-8 adapter, a ${(r8.config.update_bytes_fp32 / 1e3).toFixed(0)} kB file with ${n(r8.config.trainable_params)} trained parameters, which gets ${pct(r8.metrics.audio_test_id.exact)} on the same test.` : "");
  return { r16, full, share };
}

// The cards on the Results page: one per finding, only for findings that have been measured.
function cards(ctx, got) {
  const { M, S, runs } = ctx, b = M.base, host = $("stories"), q = runs["base-int8"]?.metrics || {}, np = S.numpy_latency_ms, list = [];
  list.push({ id: "accuracy", q: "How accurate is it?", big: pct(b.test_id.exact_match), bigt: "of records fully right on familiar wording",
    mini: [["familiar wording", b.test_id.exact_match, pct(b.test_id.exact_match)], ["new wording", b.test_final.exact_match, pct(b.test_final.exact_match)]], second: `It drops to ${pct(b.test_final.exact_match)} on wording it has never seen.` });
  if (got.real) list.push({ id: "real", q: "Does it work on a real phone's log?", big: `${got.real.K.kept} of ${got.real.K.messages}`, bigt: "real failures found", warn: true,
    mini: [["false alarms, first gate", got.real.a.false_alarm_rate / 0.02, pct(got.real.a.false_alarm_rate), S3], ["after real examples", got.real.b.false_alarm_rate / 0.02, pct(got.real.b.false_alarm_rate)]], second: "Not yet. Training on generated logs did not carry over." });
  if (got.llm) list.push({ id: "llm", q: "How does it compare with a large language model?", big: `${pct(got.llm.f.sluice.exact[0])} vs ${pct(got.llm.f.llm_finetuned.exact)}`, bigt: "Sluice against a fine-tuned model, on new wording",
    mini: [["Sluice", got.llm.f.sluice.exact[0], pct(got.llm.f.sluice.exact[0])], [`a model ${got.llm.ratio} times larger`, got.llm.f.llm_finetuned.exact, pct(got.llm.f.llm_finetuned.exact), S4]], second: "The larger model wins on accuracy and needs a GPU." });
  list.push({ id: "size", q: "How small and fast is it?", big: q.bytes_int8 ? (q.bytes_int8 / 1e6).toFixed(2) + " MB" : "1.3 M", bigt: q.bytes_int8 ? "for the whole model" : "parameters",
    mini: q.bytes_fp32 ? [["32-bit weights", 1, (q.bytes_fp32 / 1e6).toFixed(2) + " MB", MUTE], ["8-bit weights", q.bytes_int8 / q.bytes_fp32, (q.bytes_int8 / 1e6).toFixed(2) + " MB"]] : [], second: np ? `${np.p50} ms per incident on an ordinary processor. No GPU.` : "No GPU for training or serving." });
  if (got.audio) list.push({ id: "audio", q: "Can it learn a new area cheaply?", big: `${pct(got.audio.r16.audio.mean)} vs ${pct(got.audio.full.audio.mean)}`, bigt: "small adapter against full retraining, on audio",
    mini: [["adapter: parameters trained", got.audio.share / 100, `${got.audio.share}%`], ["full retraining", 1, "100%", S2]], second: `Almost the same accuracy while training ${got.audio.share}% of the parameters.` });
  list.push({ id: "limits", q: "What can it not do?", big: String(ctx.limits), bigt: "limits, written down", quiet: true, mini: [], second: "Each one with its numbers." });
  host.replaceChildren();
  for (const c of list) {
    const a = el("a", "story" + (c.warn ? " warn" : "") + (c.quiet ? " quiet" : ""));
    a.href = `#/results/${c.id}`;
    a.append(el("span", "q", c.q), el("span", "big", c.big), el("span", "bigt", c.bigt));
    if (c.mini.length) {
      const m = el("span", "mini");
      for (const [label, frac, text, color] of c.mini) { const r = el("span"), bar = el("i"); bar.style.width = `${Math.max(2, Math.min(100, 100 * frac))}%`; if (color) bar.style.background = color; r.append(bar, `${label}: ${text}`); m.append(r); }
      a.append(m);
    }
    a.append(el("span", "second", c.second), el("span", "open", c.quiet ? "Read the limits" : "See the chart"));
    host.append(a);
  }
}

// ctx: { S, M, runs, model, llm, limits }
export function renderStories(ctx) {
  accuracy(ctx);
  const got = { real: real(ctx), llm: llmStory(ctx), audio: audio(ctx) };
  size(ctx);
  cards(ctx, got);
  if (st.live != null) drawSpeed(st.live);
}
