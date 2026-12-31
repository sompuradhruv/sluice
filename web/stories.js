// The Results page: for each finding three or four large figures and at most one thing to play with.
// Nothing here holds a number of its own: every figure is read from summary.json, runs.json or the notebook's file.
export const pct = (v, d = 1) => (v == null ? "n/a" : (100 * v).toFixed(d) + "%");

const $ = (id) => document.getElementById(id);
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };
const n = (v) => v.toLocaleString("en-US");

// Horizontal bars.  rows: [{label, sub?, value, text?, color?, cls?}]; value is in the units of max.
export function hbars(host, rows, { max = 1, fmt = (v) => pct(v) } = {}) {
  if (!host) return;
  host.replaceChildren();
  for (const r of rows) {
    const row = el("div", "hb" + (r.cls ? " " + r.cls : "")), l = el("span", "l", r.label), t = el("span", "t"), bar = el("i");
    if (r.sub) l.append(el("small", "", r.sub));
    bar.style.width = `${Math.max(0, Math.min(100, (100 * r.value) / max))}%`;
    if (r.color) bar.style.background = r.color;
    t.append(bar);
    row.title = `${r.label}: ${r.text ?? fmt(r.value)}`;
    row.append(l, t, el("span", "v", r.text ?? fmt(r.value)));
    host.append(row);
  }
}

// Large figures.  items: [{v, t, tone?, info?, id?, bar?, color?}]; bar is a share from 0 to 1, drawn under the figure.
export function kpis(host, items) {
  if (!host) return;
  host.replaceChildren();
  for (const k of items.filter(Boolean)) {
    const d = el("div", "kpi" + (k.tone ? " " + k.tone : "")), b = el("b", "", k.v), s = el("span", "", k.t);
    if (k.id) d.id = k.id;
    if (k.info) s.dataset.info = k.info;
    d.append(b, s);
    if (k.bar != null) { const trk = el("i", "trk"), bar = el("i"); bar.style.width = `${Math.max(1, Math.min(100, 100 * k.bar))}%`; if (k.color) bar.style.background = k.color; trk.append(bar); d.append(trk); }
    host.append(d);
  }
}

const S2 = "var(--s2)", S3 = "var(--s3)", S4 = "var(--s4)", MUTE = "var(--ink-3)";
const st = { size: null, live: null };

function accuracy({ M }) {
  const b = M.base, bl = M.baseline;
  kpis($("kp-accuracy"), [
    { v: pct(b.test_id.exact_match), t: "on familiar wording", info: "indist", tone: "good", bar: b.test_id.exact_match },
    { v: pct(b.test_final.exact_match), t: "on new wording", info: "heldfinal", bar: b.test_final.exact_match },
    bl && { v: pct(bl.test_final.exact_match), t: "a rule program, on new wording", info: "baseline", bar: bl.test_final.exact_match, color: S2 },
  ]);
}

function real({ S, runs, llm }) {
  const GF = S.gate?.base?.real, MD = runs["real-media"]?.metrics, RF = llm?.real_logs_full;
  if (!GF || !MD) return null;
  const a = GF.generated_only, b = GF.with_real_lines, K = MD.known_kind_summary, L = MD.by_label;
  const known = L.failure_known_kind?.messages || 0, other = L.failure_other_kind?.messages || 0, fail = known + other;
  $("realp-on").hidden = false; $("sub-real").hidden = false;
  kpis($("kp-real"), [
    { v: `${pct(a.false_alarm_rate)} → ${pct(b.false_alarm_rate)}`, t: "false alarms, before and after it was shown real lines", info: "falsealarm" },
    { v: `${K.kept} of ${K.messages}`, t: "real failures it has a name for, found", info: "missed", tone: "warn" },
    { v: `${other} of ${fail}`, t: "real failures are kinds it was never taught", info: "knownkind" },
  ]);
  $("real-caveat").textContent = `${n(GF.n)} real lines from the Loghub Android log (Zhu et al., 2023). Failure counts are from one AI-assisted reading, not an expert's.`;
  explore({ MD, RF });
  return { a, b, K };
}

// Two things to look at from the real-log test: a line it wrongly flagged, and the failures it missed.
function explore({ MD, RF }) {
  const tabs = $("xp-tabs"), body = $("xp-body"), kept = RF?.examples_kept || [];
  let at = 0;
  const views = [
    kept.length && ["A false alarm", () => {
      const e = kept[at % kept.length], rec = e.record, read = el("div", "read"), nav = el("div", "nav"), next = el("button", "btn ghost sm", "Another one");
      read.append("Sluice called it", el("code", "", `${rec.sub} / ${rec.evt}`), ". It is neither.");
      next.type = "button";
      next.onclick = () => { at = (at + 1) % kept.length; show(0); };
      nav.append(next, `${(at % kept.length) + 1} of ${kept.length}`);
      body.append(el("p", "line", e.text), read, nav);
    }],
    ["Failures it missed", () => {
      const t = el("table"), hr = t.createTHead().insertRow(), tb = t.createTBody(), wrap = el("div");
      for (const h of ["Written by", "What the phone logged", "What it is"]) hr.append(el("th", "", h));
      for (const x of MD.known_kind) { const tr = tb.insertRow(); tr.insertCell().textContent = x.component; tr.insertCell().append(el("code", "", x.message)); tr.insertCell().textContent = x.event.split("/")[1] || x.event; }
      wrap.style.overflowX = "auto"; wrap.append(t); body.append(wrap);
    }],
  ].filter(Boolean);
  function show(i) {
    [...tabs.children].forEach((b, k) => b.setAttribute("aria-selected", String(k === i)));
    body.replaceChildren();
    views[i][1]();
  }
  tabs.replaceChildren(...views.map(([name], i) => { const b = el("button", "", name); b.type = "button"; b.setAttribute("role", "tab"); b.onclick = () => show(i); return b; }));
  show(0);
}

function llmStory({ llm, runs }) {
  if (!llm) return null;
  const f = llm.splits.test_final, ratio = Math.round(llm.model_params / 1289345), CS = runs.cascade?.metrics;
  $("llm-on").hidden = false; $("sub-llm").hidden = false;
  $("llm-lead").textContent = `A language model ${ratio} times larger is more accurate. It needs a GPU.`;
  kpis($("kp-llm"), [
    { v: pct(f.sluice.exact[0]), t: "Sluice, on new wording", info: "sluice" },
    { v: pct(f.llm_finetuned.exact), t: "the big model, same test", info: "llmft", tone: "good" },
    { v: `${llm.sluice_cpu_ms} ms vs ${n(Math.round(llm.single_request_ms_gpu))} ms`, t: "per request: Sluice on a CPU, the big model on a GPU", info: "latency" },
  ]);
  if (CS) cascade(CS);
  return { f, ratio };
}

// Using both: the small model answers first and hands its least-confident answers to the big one.  The slider reads the
// curve that scripts/cascade.py measured on the same 300 incidents per test set: accuracy at each share handed over.
function cascade(CS) {
  const range = $("cs-range"), sets = $("cs-set");
  let split = "test_final";
  $("casc-on").hidden = false;
  range.max = CS.shares.length - 1;
  const draw = () => {
    const s = CS.splits[split], i = +range.value, share = CS.shares[i], both = s.curve[i];
    $("cs-share").textContent = pct(share, 0);
    range.setAttribute("aria-valuetext", `${pct(share, 0)} handed over, ${pct(both)} right`);
    hbars($("hb-casc"), [
      { label: "Sluice alone", value: s.sluice, color: MUTE },
      { label: "Both together", sub: `${pct(share, 0)} of requests need the GPU`, value: both, cls: "mid" },
      { label: "Big model alone", sub: "every request needs the GPU", value: s.llm_mean, color: S4 },
    ]);
  };
  // start where the stored table says a confidence bar of 0.8 lands, the rule the write-up uses
  const at08 = (s) => { const t = s.table.find((x) => x.threshold === 0.8); return t ? CS.shares.reduce((b, v, k) => (Math.abs(v - t.sent) < Math.abs(CS.shares[b] - t.sent) ? k : b), 0) : 2; };
  range.value = at08(CS.splits[split]);
  range.addEventListener("input", draw);
  sets.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    split = b.dataset.s;
    sets.querySelectorAll("button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    range.value = at08(CS.splits[split]);
    draw();
  }));
  draw();
}

function size({ S, runs }) {
  const q = runs["base-int8"]?.metrics || {}, int8 = q.bytes_int8, bm = runs.base.metrics, np = S.numpy_latency_ms;
  const mins = bm.train_seconds ? Math.round(bm.train_seconds / 60) : null;
  st.size = [
    int8 && { v: (int8 / 1e6).toFixed(2) + " MB", t: "the whole model", info: "int8", tone: "good" },
    np && { v: `${np.p50} ms`, t: "per incident, on an ordinary processor", info: "latency" },
    { live: true },
    mins && { v: `${mins} min`, t: "to train, without a GPU" },
  ];
  drawSize();
}
function drawSize() {
  if (!st.size) return;
  kpis($("kp-size"), st.size.map((k) => (k && k.live ? { v: st.live == null ? "…" : `${st.live.toFixed(0)} ms`, t: st.live == null ? "measuring in this tab" : "per incident in this tab, measured just now" } : k)));
}
export function setLatency(ms) { st.live = ms; drawSize(); }

function audio({ S, runs }) {
  const r16 = S.seeds?.["lora-ff-r16"], full = S.seeds?.["full-ft"], c16 = runs["lora-ff-r16"]?.config, r8 = runs["lora-ff-r8"];
  if (!r16 || !full || !c16) return null;
  const share = Math.round((100 * c16.trainable_params) / c16.total_params);
  kpis($("kp-audio"), [
    { v: pct(r16.audio.mean), t: "audio records right, with the small add-on", info: "lora", tone: "good", bar: r16.audio.mean },
    { v: pct(full.audio.mean), t: "with full retraining", info: "finetune", bar: full.audio.mean, color: S2 },
    { v: `${share}%`, t: "of the parameters had to be trained", info: "parameters", bar: share / 100 },
  ]);
  $("audio-note").textContent = `Means of ${r16.n} training runs. On audio wording neither has seen, both get about a third right` + (r8 ? `. The audio switch on this site uses a smaller add-on (${pct(r8.metrics.audio_test_id.exact)}).` : ".");
  return { r16, full, share };
}

// The cards on the Results page: one per finding, only for findings that have been measured.
function cards(ctx, got) {
  const { M, S, runs } = ctx, b = M.base, host = $("stories"), q = runs["base-int8"]?.metrics || {}, np = S.numpy_latency_ms, list = [];
  list.push({ id: "accuracy", q: "How accurate is it?", big: pct(b.test_id.exact_match), bigt: "right on familiar wording",
    mini: [["familiar wording", b.test_id.exact_match], ["new wording", b.test_final.exact_match, pct(b.test_final.exact_match)]] });
  if (got.real) list.push({ id: "real", q: "Does it work on a real phone's log?", big: `${got.real.K.kept} of ${got.real.K.messages}`, bigt: "real failures found", warn: true,
    mini: [["false alarms before", got.real.a.false_alarm_rate / 0.02, pct(got.real.a.false_alarm_rate), S3], ["after real examples", got.real.b.false_alarm_rate / 0.02, pct(got.real.b.false_alarm_rate)]] });
  if (got.llm) list.push({ id: "llm", q: "How does it compare with a big language model?", big: `${pct(got.llm.f.sluice.exact[0])} vs ${pct(got.llm.f.llm_finetuned.exact)}`, bigt: "on new wording",
    mini: [["Sluice", got.llm.f.sluice.exact[0]], [`a model ${got.llm.ratio} times larger`, got.llm.f.llm_finetuned.exact, "", S4]] });
  list.push({ id: "size", q: "How small and fast is it?", big: q.bytes_int8 ? (q.bytes_int8 / 1e6).toFixed(2) + " MB" : "1.3 M", bigt: np ? `${np.p50} ms per incident, no GPU` : "no GPU", mini: [] });
  if (got.audio) list.push({ id: "audio", q: "Can it learn a new area cheaply?", big: `${pct(got.audio.r16.audio.mean)} vs ${pct(got.audio.full.audio.mean)}`, bigt: "small add-on against full retraining",
    mini: [["add-on: parameters trained", got.audio.share / 100, `${got.audio.share}%`], ["full retraining", 1, "100%", S2]] });
  list.push({ id: "limits", q: "What can it not do?", big: String(ctx.limits), bigt: "limits, written down", quiet: true, mini: [] });
  host.replaceChildren();
  for (const c of list) {
    const a = el("a", "story" + (c.warn ? " warn" : "") + (c.quiet ? " quiet" : ""));
    a.href = `#/results/${c.id}`;
    a.append(el("span", "q", c.q), el("span", "big", c.big), el("span", "bigt", c.bigt));
    if (c.mini.length) {
      const m = el("span", "mini");
      for (const [label, frac, text, color] of c.mini) { const r = el("span"), bar = el("i"); bar.style.width = `${Math.max(2, Math.min(100, 100 * frac))}%`; if (color) bar.style.background = color; r.append(bar, text ? `${label}: ${text}` : label); m.append(r); }
      a.append(m);
    }
    host.append(a);
  }
}

// ctx: { S, M, runs, llm, limits }
export function renderStories(ctx) {
  accuracy(ctx);
  const got = { real: real(ctx), llm: llmStory(ctx), audio: audio(ctx) };
  size(ctx);
  cards(ctx, got);
  if (!got.real) $("realp-off").hidden = false;
  if (!got.llm) $("llm-off").hidden = false;
}
