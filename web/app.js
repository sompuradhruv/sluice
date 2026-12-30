// The Sluice site.  No framework and no third-party requests.
// Pages: Start, Try it, Results (stories.js draws the large figures), How it works (diagram.js), Data, API.
//
// It is the front end of the API named in config.js: extraction, whole-log mining, SQL and the live-database view go
// to the server when it answers.  A JavaScript port of the model (engine.js) draws the token view, and takes over
// completely while the API is asleep or absent, as does a copy of the evaluation database loaded into the tab
// (sql.js, SQLite compiled to JavaScript, in vendor/).  Figures come from charts.js.
import { Engine, candidates } from "./engine.js";
import { figure, groupedBars, dumbbell, lines, scatter, histPair, pct, C, T, readTheme } from "./charts.js";
import { setupGuide, onRoute as guideRoute, INFO } from "./guide.js";
import { renderStories, hbars, setLatency } from "./stories.js";
import { renderDiagram, renderFields } from "./diagram.js";

const $ = (id) => document.getElementById(id);
const J = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(`${u}: HTTP ${r.status}`); return r.json(); });
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };
const FIELD_SPLIT = "test_final";
const KEYS = ["sub", "sev", "comp", "evt", "code", "dev", "codec", "res", "fps", "ms", "n"];
const COPY = new Set(["comp", "code", "dev", "codec", "res", "fps", "ms", "n"]);
const CFG = window.SLUICE_CONFIG || {};
const LOCAL = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
const API = (CFG.api || "").trim().replace(/\/+$/, "") || (LOCAL ? location.origin : "");  // a local uvicorn serves both site and API
const st = { base: null, audio: null, examples: [], exIdx: 0, last: null, db: null, apiUp: false, file: null, mined: null, mining: false, abort: false,
  seq: 0, figArgs: null, pendingFig: null, liveAt: 0, dbRan: false };
const serverMode = () => st.apiUp && $("run-where").value === "server";
const post = (path, body) => fetch(API + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
  .then(async (r) => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`); return r.json(); });
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

// ------------------------------------------------------------------ playground: one incident
const engine = () => ($("sw-adapter").checked && st.audio ? st.audio : st.base);

function led(state, label) { $("led").dataset.s = state; $("led-t").textContent = label; }

function fieldSpans(res) {
  // For each copy field: the source token positions its value was lifted from.
  const out = {}, src = res.src.ids;
  let i = 0;
  while (i < res.steps.length) {
    const s = res.steps[i];
    if (s.kind !== "key") { i++; continue; }
    const vals = [];
    let j = i + 1;
    while (j < res.steps.length && res.steps[j].kind === "value") vals.push(res.steps[j++]);
    if (COPY.has(s.field) && vals.length) {
      let anchor = 0;
      vals[0].copy.forEach((w, p) => { if (w > vals[0].copy[anchor]) anchor = p; });
      const ids = vals.map((v) => v.id), hits = [];
      for (let p = 0; p + ids.length <= src.length; p++) if (ids.every((t, k) => src[p + k] === t)) hits.push(p);
      if (hits.length) {
        const best = hits.reduce((b, p) => (Math.abs(p - anchor) < Math.abs(b - anchor) ? p : b), hits[0]);
        out[s.field] = Array.from({ length: ids.length }, (_, k) => best + k);
      }
    }
    i = j;
  }
  return out;
}

function renderSource(res, text, spans) {
  const host = $("srcview");
  host.replaceChildren();
  host.style.whiteSpace = "pre-wrap";
  host.style.overflowWrap = "anywhere";
  const owner = new Map();
  for (const [f, ps] of Object.entries(spans)) ps.forEach((p) => owner.set(p, f));
  let prev = 0;
  res.src.spans.forEach(([a, b], i) => {
    if (a > prev) host.append(text.slice(prev, a));
    const s = el("span", "st", text.slice(a, b));
    if (res.src.ids[i] === 4) s.classList.add("ts");
    if (owner.has(i)) { s.classList.add("val"); s.dataset.f = owner.get(i); s.title = `copied into "${owner.get(i)}"`; }
    s.dataset.i = i;
    host.append(s);
    prev = b;
  });
  if (prev < text.length) { const rest = el("span", "st ts", text.slice(prev)); host.append(rest); }
}

function highlightAttention(copy) {
  document.querySelectorAll("#srcview .st[data-i]").forEach((s) => {
    const w = copy ? copy[+s.dataset.i] : 0;
    s.style.boxShadow = w > 0.02 ? `inset 0 -3px 0 color-mix(in srgb, var(--copy-line) ${Math.round(100 * Math.min(1, 0.25 + w))}%, transparent)` : "";
  });
}

function renderDecode(res, eng) {
  const host = $("outview");
  host.replaceChildren();
  res.steps.forEach((s, i) => {
    const t = el("span", "ot " + (s.kind === "key" ? "key" : s.kind === "eos" ? "eos" : ""));
    if (s.overridden) t.classList.add("ovr");
    t.append(el("span", "", s.kind === "key" ? s.field : s.kind === "eos" ? "end" : s.str));
    const bar = el("i");
    if (s.kind === "value") bar.style.setProperty("--c", `${Math.round((1 - s.gate) * 100)}%`); else bar.style.visibility = "hidden";
    t.append(bar);
    if (!reduced) { t.style.opacity = 0; t.style.transition = "opacity .18s"; setTimeout(() => (t.style.opacity = 1), 18 * i); }
    t.tabIndex = 0;
    const show = () => {
      highlightAttention(s.copy);
      const tip = $("tip");
      tip.replaceChildren();
      const what = s.kind === "key" ? `opens field ${s.field}` : s.kind === "eos" ? "ends the record" : `"${s.str}" in ${s.field}`;
      tip.append(el("b", "", `Step ${i + 1}: `), `${what}. Probability ${(s.p * 100).toFixed(1)}%. `);
      if (s.kind === "value") tip.append(`${Math.round((1 - s.gate) * 100)}% of that came through the copy head (the gold underlines above show where it looked). `);
      if ($("sw-constrain").checked) tip.append(`The schema allowed ${s.nAllowed} of ${eng.config.vocab} tokens here. `);
      if (s.overridden) tip.append(el("b", "", `The model's first choice was "${s.topStr}" (${(s.topP * 100).toFixed(0)}%); the constraint rejected it.`));
    };
    t.addEventListener("pointerenter", show);
    t.addEventListener("focus", show);
    t.addEventListener("pointerleave", () => highlightAttention(null));
    host.append(t);
  });
}

// Character ranges of the input that were copied into the record, in reading order.
function copiedRanges(res, spans) {
  const out = [];
  for (const [f, ps] of Object.entries(spans)) if (ps.length) out.push({ f, a: res.src.spans[ps[0]][0], b: res.src.spans[ps[ps.length - 1]][1] });
  return out.sort((x, y) => x.a - y.a);
}

// The input text with every copied value marked: <mark data-f="dev">imx766</mark>.  tag adds the field's short name.
function renderLinked(host, text, ranges, tag = true) {
  host.replaceChildren();
  let prev = 0;
  for (const r of ranges) {
    if (r.a < prev) continue;
    host.append(text.slice(prev, r.a));
    const m = el("mark", "", text.slice(r.a, r.b));
    m.dataset.f = r.f; m.tabIndex = 0; m.title = `Copied into ${FIELD_NAMES[r.f]}`;
    if (tag) m.append(el("sup", "", r.f));
    host.append(m);
    prev = r.b;
  }
  host.append(text.slice(prev));
}

// Point at a value in the log or a field in the record: both light up, and on a wide screen a line joins them.
function setLink(field) {
  document.querySelectorAll("#linkview mark, #rec .frow").forEach((e) => e.classList.toggle("on", !!field && e.dataset.f === field));
  document.querySelectorAll("#srcview .st").forEach((s) => (s.style.outline = field && s.dataset.f === field ? "2px solid var(--ink)" : ""));
  const svg = $("wire"), NS = "http://www.w3.org/2000/svg";
  svg.replaceChildren();
  if (!field) return;
  const m = document.querySelector(`#linkview mark[data-f="${field}"]`), v = document.querySelector(`#rec .frow[data-f="${field}"] .v`);
  if (!m || !v) return;
  const box = $("pane-one").getBoundingClientRect(), a = m.getBoundingClientRect(), b = v.getBoundingClientRect();
  if (b.left < a.right + 24) return;                    // the columns are stacked: no room for a line
  const x1 = a.right - box.left + 2, y1 = a.top + a.height / 2 - box.top, x2 = b.left - box.left - 8, y2 = b.top + b.height / 2 - box.top, mx = (x1 + x2) / 2;
  const mk = (t, at) => { const e = document.createElementNS(NS, t); for (const k in at) e.setAttribute(k, at[k]); svg.append(e); };
  mk("path", { d: `M${x1},${y1}C${mx},${y1} ${mx},${y2} ${x2},${y2}` });
  mk("circle", { cx: x1, cy: y1, r: 3.5 }); mk("circle", { cx: x2, cy: y2, r: 3.5 });
}

function showFieldInfo(k, res) {
  const box = $("fieldinfo"), copied = COPY.has(k);
  box.hidden = false;
  box.replaceChildren(el("b", "", FIELD_NAMES[k]), el("span", "tag " + (copied ? "copy" : "enum"), copied ? "copied from the log" : "picked from a list"), el("br"),
    (INFO[k]?.[1] || st.model?.field_doc?.[k] || "") + ` The model's confidence in this field: ${((res.fieldConf[k] ?? 0) * 100).toFixed(0)}%.`);
}

function renderRecord(res, spans) {
  const host = $("rec");
  host.replaceChildren();
  const bad = new Set(res.problems.map((p) => (p.match(/^(\w+)=/) || p.match(/field "(\w+)"/) || [])[1]).filter(Boolean));
  for (const k of KEYS) {
    if (!(k in res.record)) continue;
    const row = el("div", "frow");
    row.dataset.f = k; row.tabIndex = 0; row.setAttribute("role", "button");
    row.setAttribute("aria-label", `${FIELD_NAMES[k]}: ${res.record[k]}. Select for an explanation.`);
    const name = el("span", "k", FIELD_NAMES[k] || k);
    name.title = `Field "${k}" in the record`;
    row.append(name);
    const v = el("span", "v" + (COPY.has(k) ? " copy" : "") + (bad.has(k) ? " bad" : ""), res.record[k] || "(empty)");
    row.append(v);
    const c = el("span", "c"), ci = el("i");
    ci.style.width = `${Math.round((res.fieldConf[k] ?? 0) * 100)}%`;
    c.title = `confidence ${((res.fieldConf[k] ?? 0) * 100).toFixed(1)}%`;
    c.append(ci);
    row.append(c);
    row.addEventListener("pointerenter", () => setLink(k));
    row.addEventListener("pointerleave", () => setLink(null));
    row.addEventListener("focus", () => setLink(k));
    row.addEventListener("blur", () => setLink(null));
    row.addEventListener("click", () => showFieldInfo(k, res));
    row.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); showFieldInfo(k, res); } });
    host.append(row);
  }
  if (!host.children.length) host.append(el("div", "frow", "No record."));
}

// The same input decoded with the schema constraint and without it, side by side.
function renderCompare() {
  const box = $("cmp");
  if (box.hidden || !st.last) return;
  const { text, eng } = st.last, on = eng.extract(text, { constrained: true }), off = eng.extract(text, { constrained: false });
  const diff = KEYS.filter((k) => (on.record[k] ?? null) !== (off.record[k] ?? null)), p = el("p");
  if (!diff.length && !off.problems.length) p.append(el("b", "", "Same record either way. "), "On this input the model's own first choices already fit the form, so the constraint had nothing to correct. Try another example.");
  else p.append(el("b", "", `Without the constraint, ${diff.length || "no"} field${diff.length === 1 ? "" : "s"} would differ. `),
    off.problems.length ? `Left to itself the model breaks the form: ${off.problems.join("; ")}.` : "Left to itself the model still writes a valid record, but a different one.");
  box.replaceChildren(p);
  if (!diff.length) return;
  const t = el("table"), hr = t.createTHead().insertRow(), tb = t.createTBody();
  for (const h of ["Field", "Constraint on", "Constraint off"]) hr.append(el("th", "", h));
  for (const k of KEYS) {
    if (on.record[k] == null && off.record[k] == null) continue;
    const tr = tb.insertRow();
    if (diff.includes(k)) tr.className = "d";
    tr.insertCell().textContent = k; tr.insertCell().textContent = on.record[k] ?? "(absent)"; tr.insertCell().textContent = off.record[k] ?? "(absent)";
  }
  box.append(t);
}

function run() {
  const eng = engine();
  if (!eng) return;
  const text = $("log").value, constrained = $("sw-constrain").checked, adapter = $("sw-adapter").checked && st.audio ? "audio" : null;
  if (!text.trim()) { $("status").textContent = "Paste a log line first."; return; }
  closeFix();
  const res = eng.extract(text, { constrained });
  const spans = fieldSpans(res);
  st.last = { res, text, eng, adapter, constrained, server: null };
  renderRecord(res, spans);
  renderSource(res, text, spans);
  renderDecode(res, eng);
  const ranges = copiedRanges(res, spans);
  renderLinked($("linkview"), text, ranges);
  $("linkbox").hidden = !ranges.length;
  setLink(null);
  $("fieldinfo").hidden = true;
  renderCompare();
  renderApiExample();
  const known = st.examples.find((e) => e.text === text);
  const msg = $("status");
  msg.replaceChildren();
  if (res.problems.length) {
    led("bad", "Invalid");
    msg.append(`Not a valid record: ${res.problems.join("; ")}.`);
  } else {
    led("ok", "Valid");
    msg.append(ranges.length ? "Valid record. Every amber value was copied from the input. " : "Valid record. ");
  }
  const thr = eng.gate?.threshold;
  if (!known && res.relevance != null && res.relevance < thr) msg.append(`The relevance check scores this input ${res.relevance.toFixed(2)}, under its bar of ${thr.toFixed(2)}: it does not look like a failure Sluice knows, and whole-log mode would set it aside. The extractor always answers anyway, here with ${(res.conf * 100).toFixed(0)}% confidence, which is why the two scores are kept apart.`);
  if (known) {
    const diff = KEYS.filter((k) => (known.label[k] ?? null) !== (res.record[k] ?? null));
    if (!diff.length) msg.append("Matches the label for this test incident.");
    else msg.append(`Differs from the label in ${diff.map((k) => `${k} (label: ${known.label[k] ?? "absent"})`).join(", ")}.`);
    if (known.subsystem === "audio") msg.append($("sw-adapter").checked ? " This is an audio line, read with the audio adapter switched on." : " This is an audio incident and the base model has never seen audio: switch the audio adapter on under Advanced settings.");
  }
  const ov = res.steps.filter((s) => s.overridden).length;
  $("meter").textContent = `${res.src.ids.length} tokens in, ${res.steps.length} out; confidence ${(res.conf * 100).toFixed(0)}%` + (res.relevance != null ? `, relevance ${res.relevance.toFixed(2)}` : "") + (constrained && ov ? `; the constraint stepped in ${ov} time${ov === 1 ? "" : "s"}` : "");
  $("fb").hidden = !(st.apiUp && constrained && !res.problems.length);
  $("fb-msg").textContent = ""; $("fb-msg").className = "";
  const via = $("via"), local = `Computed in this tab in ${res.ms.total.toFixed(0)} ms`, apiS = $("api").dataset.s;
  if (!serverMode()) { via.textContent = local + (st.apiUp ? "; the API was not asked." : apiS === "wake" ? "; the API is still waking up." : apiS === "down" ? "; the API is not answering." : "."); return; }
  // ask the API; its answer is the one of record, and the request lands in the live database
  const my = ++st.seq, t0 = performance.now();
  via.textContent = "Asking the API server…";
  post("/extract", { text, adapter, constrained }).then((r) => {
    if (my !== st.seq) return;
    const rt = performance.now() - t0, same = JSON.stringify(r.record) === JSON.stringify(res.record);
    st.last.server = r;
    via.replaceChildren(el("b", "", "Answered by the API server"), ` in ${rt.toFixed(0)} ms (${r.latency_ms.toFixed(0)} ms of model time). `);
    if (same) via.append(`The model in this tab gives the same record (${res.ms.total.toFixed(0)} ms) and draws the token view below.`);
    else { via.append("It differs from the record computed in this tab, shown here; the server's is ", el("code", "", JSON.stringify(r.record)), "."); led("bad", "Mismatch"); }
    st.liveAt = 0;
  }).catch((e) => { if (my === st.seq) via.textContent = `The API call failed (${e.message}). ${local}.`; });
}

// ------------------------------------------------------------------ corrections: a confirmed or fixed record becomes labelled data
function closeFix() { $("fixform").hidden = true; $("rec").hidden = false; }

function sayFb(text, cls = "") { const m = $("fb-msg"); m.textContent = text; m.className = cls; }

async function sendFeedback(record) {
  if (!st.last) return;
  sayFb("Saving…");
  try {
    const r = await post("/feedback", { text: st.last.text, record, adapter: st.last.adapter });
    closeFix();
    sayFb(`Saved as ${r.agrees ? "a confirmed label" : `a correction (${r.fields_changed.join(", ")})`}, row ${r.id} in the live ${r.stored_in === "postgresql" ? "PostgreSQL" : "SQLite"} database.`, "ok");
    $("fb").hidden = true;
    st.liveAt = 0;
  } catch (e) { sayFb(`Not saved: ${e.message}.`, "bad"); }
}

function openFix() {
  if (!st.last) return;
  const form = $("fixform"), schema = st.last.eng.schema, rec = st.last.res.record, enums = schema.enums, events = schema.events || {};
  form.replaceChildren();
  const inputs = {};
  for (const k of KEYS) {
    const lab = el("label", "", k);
    let inp;
    if (enums[k]) {
      inp = el("select");
      for (const v of enums[k]) { const o = el("option", "", v); o.value = v; inp.append(o); }
      inp.value = rec[k] ?? enums[k][0];
    } else {
      inp = el("input"); inp.type = "text"; inp.value = rec[k] ?? ""; inp.placeholder = "absent"; inp.maxLength = 80; inp.spellcheck = false;
    }
    inp.name = k; inputs[k] = inp;
    lab.append(inp); form.append(lab);
  }
  // the event list follows the subsystem, as in the decoder
  const syncEvents = () => {
    const allowed = events[inputs.sub.value] || enums.evt, keep = inputs.evt.value;
    inputs.evt.replaceChildren(...allowed.map((v) => { const o = el("option", "", v); o.value = v; return o; }));
    inputs.evt.value = allowed.includes(keep) ? keep : allowed[0];
  };
  inputs.sub.addEventListener("change", syncEvents); syncEvents();
  form.append(el("p", "hint", "Values other than sub, sev and evt must appear in the input text exactly; leave a field empty if the input does not state it."));
  const acts = el("div", "go"), save = el("button", "btn sm", "Save correction"), cancel = el("button", "btn ghost sm", "Cancel");
  save.type = "submit"; cancel.type = "button"; cancel.addEventListener("click", () => { closeFix(); sayFb(""); });
  acts.append(save, cancel); form.append(acts);
  form.onsubmit = (e) => {
    e.preventDefault();
    const out = {}, squashed = st.last.text.replace(/\s+/g, "");
    for (const k of KEYS) { const v = inputs[k].value.trim(); if (v) out[k] = v; }
    const missing = KEYS.filter((k) => COPY.has(k) && out[k] && !squashed.includes(out[k].replace(/\s+/g, "")));
    if (missing.length) { sayFb(`Not in the input text: ${missing.map((k) => `${k} = ${out[k]}`).join(", ")}.`, "bad"); return; }
    sendFeedback(out);
  };
  $("rec").hidden = true; form.hidden = false; sayFb("");
  inputs.sub.focus();
}

// ------------------------------------------------------------------ examples: one set for the start page and for Try it
const HOME_LINE = "<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110";
// Errors from other parts of a phone, written by this project's generator.  Only the ones the relevance check sets aside are offered.
const UNRELATED = ["E/PowerHal( 4786): failed to set interactive hint: -71", "03-14 20:21:05.820 31303 23952 E WifiService: Failed to connect to network 50927: reason=3",
  "09-27 21:11:06.595 19017 21235 E installd: failed to dexopt package, status 1", "<3>[ 6891.107352] sdhci: timeout waiting for hardware interrupt"];
const CAT_NAMES = { camera: "Camera", codec: "Video codec", display: "Display", audio: "Audio", unrelated: "Unrelated line" };

function buildCats() {
  const right = (e) => KEYS.every((k) => (e.label[k] ?? null) === (st.base.extract(e.text).record[k] ?? null));
  const by = (sub) => st.examples.filter((e) => e.subsystem === sub).map((e) => ({ e, ok: sub === "audio" ? 1 : +right(e), fin: +(e.split === "test_final") }))
    .sort((a, b) => b.ok - a.ok || b.fin - a.fin).map((x) => x.e.text);
  const thr = st.base.gate?.threshold ?? 0;
  st.cats = { camera: [HOME_LINE, ...by("camera")], codec: by("codec"), display: by("display"), audio: by("audio"),
    unrelated: UNRELATED.filter((t) => { const r = st.base.extract(t).relevance; return r != null && r < thr; }) };
  st.cat = "camera"; st.catAt = { camera: 0, codec: 0, display: 0, audio: 0, unrelated: 0 };
}
const isExampleText = (v) => !v.trim() || Object.values(st.cats || {}).some((l) => l.includes(v));

function showExample(cat, at = st.catAt[cat]) {
  const list = st.cats[cat];
  if (!list?.length) return;
  st.cat = cat; st.catAt[cat] = ((at % list.length) + list.length) % list.length;
  $("log").value = list[st.catAt[cat]];
  document.querySelectorAll("#examples button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.cat === cat)));
  // audio lines need the adapter: switch it on for them, and back off when leaving if this is what switched it on
  const sw = $("sw-adapter");
  if (cat === "audio" && st.audio && !sw.checked) { sw.checked = true; st.autoAdapter = true; }
  else if (cat !== "audio" && st.autoAdapter) { sw.checked = false; st.autoAdapter = false; }
  run();
}
function clearExample() { document.querySelectorAll("#examples button").forEach((b) => b.setAttribute("aria-pressed", "false")); }

function setupBoard() {
  const host = $("examples");
  for (const cat of Object.keys(CAT_NAMES)) {
    if (!st.cats[cat].length || (cat === "audio" && !st.audio)) continue;
    const b = el("button", "", CAT_NAMES[cat]);
    b.type = "button"; b.dataset.cat = cat; b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => showExample(cat));
    host.append(b);
  }
  $("run").addEventListener("click", run);
  $("shuffle").addEventListener("click", () => showExample(st.cat, st.catAt[st.cat] + 1));
  $("reset").addEventListener("click", () => showExample(st.cat));
  $("sw-constrain").addEventListener("change", run);
  $("sw-adapter").addEventListener("change", () => { st.autoAdapter = false; run(); });
  $("run-where").addEventListener("change", () => { privacyNote(); run(); });
  $("fb-ok").addEventListener("click", () => st.last && sendFeedback(st.last.res.record));
  $("fb-fix").addEventListener("click", openFix);
  $("log").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") run(); });
  $("log").addEventListener("input", clearExample);
  $("copy").addEventListener("click", async () => {
    if (!st.last) return;
    try { await navigator.clipboard.writeText(JSON.stringify(st.last.res.record, null, 2)); $("copy").textContent = "Copied"; }
    catch { $("copy").textContent = "Copy blocked"; }
    setTimeout(() => ($("copy").textContent = "Copy JSON"), 1400);
  });
  $("cmp-btn").addEventListener("click", () => {
    const box = $("cmp"); box.hidden = !box.hidden;
    $("cmp-btn").setAttribute("aria-expanded", String(!box.hidden));
    $("cmp-btn").textContent = box.hidden ? "Compare: schema constraint off" : "Hide the comparison";
    renderCompare();
  });
  // values in the log light up their field, and the other way round
  const lv = $("linkview"), over = (e) => { const m = e.target.closest?.("mark[data-f]"); if (m) setLink(m.dataset.f); }, out = (e) => { if (e.target.closest?.("mark[data-f]")) setLink(null); };
  lv.addEventListener("pointerover", over); lv.addEventListener("pointerout", out); lv.addEventListener("focusin", over); lv.addEventListener("focusout", out);
  lv.addEventListener("click", (e) => { const m = e.target.closest("mark[data-f]"); if (m && st.last) showFieldInfo(m.dataset.f, st.last.res); });
  document.addEventListener("click", (e) => { const a = $("adv"); if (a.open && !a.contains(e.target)) a.open = false; });
  if (!$("log").value) showExample("camera", 0); else run();
}

// ------------------------------------------------------------------ start page: the same model, on one line at a time
const HOME_NAMES = { sub: "Part of the device", sev: "How serious", evt: "What happened", comp: "Written by", dev: "Hardware part", code: "Error code", codec: "Video format", res: "Resolution", fps: "Frames per second", ms: "Time, in ms", n: "Count" };
const HOME_ORDER = ["sub", "sev", "evt", "comp", "dev", "code", "codec", "res", "fps", "ms", "n"];
function setupHome() {
  const demo = $("h-demo"), at = { camera: 0, codec: 0, display: 0, unrelated: 0 }, thr = st.base.gate?.threshold ?? 0;
  let cat = "camera", shown = HOME_LINE;
  const show = () => {
    const list = st.cats[cat];
    if (!list.length) return;
    const text = (shown = list[at[cat] % list.length]), res = st.base.extract(text), aside = res.relevance != null && res.relevance < thr;
    renderLinked($("h-log"), text, aside ? [] : copiedRanges(res, fieldSpans(res)), false);
    const dl = $("h-rec");
    dl.replaceChildren();
    if (aside) {
      const dd = el("dd", "setaside");
      dd.append(el("b", "", "Set aside: not a failure Sluice knows"), `This line is about another part of the phone. The relevance check scored it ${res.relevance.toFixed(2)}; anything under ${thr.toFixed(2)} is not reported.`);
      dl.append(dd);
    } else for (const k of HOME_ORDER) {
      if (!(k in res.record)) continue;
      const dt = el("dt", "", HOME_NAMES[k]), dd = el("dd");
      if (INFO[k]) dt.dataset.info = k;
      dd.dataset.k = k;
      if (COPY.has(k)) { const m = el("mark", "", res.record[k]); m.dataset.f = k; m.tabIndex = 0; dd.append(m); } else dd.textContent = res.record[k];
      dl.append(dt, dd);
    }
    $("h-hint").textContent = aside ? "Most error lines in a real log are like this one. Telling them from the failures that matter is half the job."
      : "Amber values are copied straight from the text, not spelled from memory. Point at one to see where it came from.";
  };
  $("h-ex").querySelectorAll("button").forEach((b) => {
    if (!st.cats[b.dataset.cat]?.length) { b.hidden = true; return; }
    b.addEventListener("click", () => { cat = b.dataset.cat; $("h-ex").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); show(); });
  });
  $("h-next").addEventListener("click", () => { at[cat]++; show(); });
  $("h-open").addEventListener("click", () => { setMode("one"); $("log").value = shown; clearExample(); run(); });
  const light = (f) => demo.querySelectorAll("mark[data-f]").forEach((m) => m.classList.toggle("on", !!f && m.dataset.f === f));
  const over = (e) => { const m = e.target.closest?.("mark[data-f]"); if (m) light(m.dataset.f); }, out = (e) => { if (e.target.closest?.("mark[data-f]")) light(null); };
  demo.addEventListener("pointerover", over); demo.addEventListener("pointerout", out); demo.addEventListener("focusin", over); demo.addEventListener("focusout", out);
  show();
}

// ------------------------------------------------------------------ whole-log mode
const MAX_FILE = 4e6, MAX_CAND = 5000, SHOWN = 600;
const tick = () => new Promise((r) => setTimeout(r, 0));
const nfmt = (n) => n.toLocaleString("en-US");

function setMode(mode) {
  for (const m of ["one", "file"]) { $("mode-" + m).setAttribute("aria-selected", String(m === mode)); $("pane-" + m).hidden = m !== mode; }
  $("sw-constrain").disabled = mode === "file";  // whole-log mode always decodes under the schema
}

function privacyNote() {
  $("privacy").textContent = serverMode()
    ? "With the API server selected, the text you extract is sent to it. The API keeps a log of each request's event type, scores and timing, never the text. Saving a label or a correction does store that text."
    : st.apiUp ? "Running in this tab only: nothing you paste leaves your browser, and nothing is logged."
    : "Running in this tab: nothing you paste leaves your browser.";
}

function setFile(name, text, truth = null) {
  st.file = { name, text, truth };
  st.mined = null;
  $("sorted").hidden = true;
  $("flog").value = text.length > 3e5 ? text.slice(0, 3e5) : text;
  const n = text.split(/\r?\n/).length;
  $("fmeter").textContent = `${name}: ${nfmt(n)} lines` + (text.length > 3e5 ? " (the box shows the first 300 kB; the whole file will be read)" : "") + ".";
  stats(n, candidates(text).length, 0, 0);
}

function stats(lines, cand, inc, rej) {
  $("s-lines").textContent = nfmt(lines); $("s-cand").textContent = nfmt(cand); $("s-inc").textContent = nfmt(inc); $("s-rej").textContent = nfmt(rej);
}

async function readFile(f) {
  if (!f) return;
  if (f.size > MAX_FILE) { $("fmeter").textContent = `${f.name} is ${(f.size / 1e6).toFixed(1)} MB; this tab reads files up to ${MAX_FILE / 1e6} MB. The command-line tool has no limit: python -m sluice.cli mine ${f.name}`; return; }
  setFile(f.name, await f.text());
}

// A small pool of module workers, each with its own copy of the engine.  Resolves to null where workers
// are not available (the caller then reads the log on the main thread, a few lines per frame).
let poolP = null;
function getPool() {
  if (poolP) return poolP;
  poolP = new Promise((resolve) => {
    const n = Math.min(4, Math.max(1, (navigator.hardwareConcurrency || 2) - 1)), ws = [];
    let ready = 0, over = false;
    const fail = () => { if (over) return; over = true; ws.forEach((w) => w.terminate()); resolve(null); };
    const timer = setTimeout(fail, 10000);
    try {
      for (let i = 0; i < n; i++) {
        const w = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
        w.onerror = fail;
        w.onmessage = (e) => {
          if (e.data.type === "error") fail();
          else if (e.data.type === "ready" && ++ready === n && !over) { over = true; clearTimeout(timer); resolve(ws); }
        };
        w.postMessage({ type: "init", model: new URL("./model.json", import.meta.url).href, adapter: st.audio ? new URL("./adapter-audio.json", import.meta.url).href : null });
        ws.push(w);
      }
    } catch { fail(); }
  });
  return poolP;
}

// Hands the candidate lines to the pool four at a time; results land in line order.
function minePool(ws, cands, useAudio, onProgress) {
  return new Promise((resolve, reject) => {
    const out = new Array(cands.length);
    let next = 0, done = 0, live = 0;
    const feed = (w) => {
      if (st.abort || next >= cands.length) { if (!live) resolve(out); return; }
      const a = next, b = Math.min(cands.length, a + 4);
      next = b; live++;
      w.onmessage = (e) => {
        if (e.data.type === "error") { reject(new Error(e.data.message)); return; }
        live--;
        e.data.out.forEach((r, k) => (out[a + k] = r));
        done += b - a;
        onProgress(done, a, e.data.out);
        feed(w);
      };
      w.postMessage({ type: "lines", audio: useAudio, lines: cands.slice(a, b).map((c) => c.text) });
    };
    ws.forEach(feed);
  });
}

async function mineLog() {
  if (st.mining) { st.abort = true; return; }
  const text = st.file ? st.file.text : $("flog").value;
  if (!text.trim()) { $("fmeter").textContent = "Load the sample log, choose a file or paste some log lines first."; return; }
  const useAudio = $("sw-adapter").checked && !!st.audio, eng = useAudio ? st.audio : st.base;
  const where = serverMode() ? "server" : "browser", thr = eng.gate ? eng.gate.threshold : null;
  const all = candidates(text), cands = all.slice(0, MAX_CAND), nLines = text.split(/\r?\n/).length, rows = [], t0 = performance.now();
  st.mining = true; st.abort = false;
  $("mine").textContent = "Stop"; led("busy", "Reading");
  $("prog").style.width = "0%";
  let inc = 0, pool = null, capped = false;
  try {
    if (where === "server") {
      $("fmeter").textContent = `Sending ${nfmt(nLines)} lines to ${API} …`;
      const r = await post("/mine", { text, adapter: useAudio ? "audio" : null });
      for (const x of r.rows) rows.push({ line: x.line, text: x.text, record: x.record, confidence: x.confidence, relevance: x.relevance, incident: x.incident });
      inc = r.incidents; capped = !!r.truncated; st.liveAt = 0;
    } else if ((pool = await getPool())) {
      const keepOf = (r) => thr == null || r.relevance == null || r.relevance >= thr;
      const out = await minePool(pool, cands, useAudio, (done, at, part) => {
        inc += part.filter(keepOf).length;
        $("prog").style.width = `${(100 * done) / cands.length}%`;
        stats(nLines, all.length, inc, done - inc);
        $("fmeter").textContent = `Reading line ${nfmt(cands[Math.min(cands.length - 1, at + part.length - 1)].line)} of ${nfmt(nLines)} …`;
      });
      out.forEach((r, i) => { if (r) rows.push({ line: cands[i].line, text: cands[i].text, record: r.record, confidence: r.conf, relevance: r.relevance, incident: keepOf(r) }); });
    } else {
      let paint = performance.now();
      for (let i = 0; i < cands.length && !st.abort; i++) {
        const c = cands[i], r = eng.extract(c.text), keep = thr == null || r.relevance == null || r.relevance >= thr;
        rows.push({ line: c.line, text: c.text, record: r.record, confidence: r.conf, relevance: r.relevance, incident: keep });
        inc += keep;
        if (performance.now() - paint > 80 || i === cands.length - 1) {
          $("prog").style.width = `${(100 * (i + 1)) / cands.length}%`;
          stats(nLines, all.length, inc, rows.length - inc);
          $("fmeter").textContent = `Reading line ${nfmt(c.line)} of ${nfmt(nLines)} …`;
          await tick(); paint = performance.now();
        }
      }
    }
    const ms = performance.now() - t0;
    inc = rows.filter((r) => r.incident).length;
    st.mined = { name: st.file?.name || "pasted text", lines: nLines, candidates: all.length, rows, threshold: thr, ms, where, threads: pool ? pool.length : 0, adapter: useAudio ? "audio" : null, truth: st.file?.truth || null,
      partial: st.abort || capped || (where !== "server" && all.length > cands.length) };
    $("prog").style.width = "100%";
    stats(nLines, all.length, inc, rows.length - inc);
    renderSorted();
    renderFound();
    led("ok", "Done");
  } catch (e) {
    $("fmeter").textContent = `Could not read the log: ${e.message}`;
    led("bad", "Error");
  }
  st.mining = false;
  $("mine").textContent = "Find incidents";
}

// Compare a mined row with the sample log's labels: "match" | "differs" | "false alarm" | "missed" | null
function verdict(row, gold) {
  const g = gold.get(row.line);
  if (row.incident) return !g ? "false alarm" : KEYS.every((k) => (g[k] ?? null) === (row.record[k] ?? null)) ? "match" : "differs";
  return g ? "missed" : null;
}

// How the file was sorted: one bar for the whole file, and the kinds of incident found.
function renderSorted() {
  const m = st.mined, box = $("sorted");
  box.hidden = !m;
  if (!m) return;
  const inc = m.rows.filter((r) => r.incident), rej = m.rows.length - inc.length, quiet = Math.max(0, m.lines - m.rows.length);
  const parts = [["a", quiet, "not examined: below warning level"], ["b", rej, "examined and set aside"], ["c", inc.length, "incidents"]];
  $("stack").replaceChildren(...parts.map(([cls, v]) => { const i = el("i", cls); i.style.flex = `${v} 0 0`; i.hidden = !v; return i; }));
  $("stack").setAttribute("aria-label", parts.map(([, v, t]) => `${nfmt(v)} ${t}`).join(", "));
  $("stackkey").replaceChildren(...parts.map(([cls, v, t]) => { const s = el("span"); s.append(el("i", cls), `${nfmt(v)} ${t}`); return s; }));
  const by = Object.entries(inc.reduce((a, r) => ((a[r.record.evt] = (a[r.record.evt] || 0) + 1), a), {})).sort((a, b) => b[1] - a[1]).slice(0, 6);
  barList($("byevent"), by.map(([label, n]) => ({ label, n })), "");
  // the filters offer what this file actually contains
  for (const [id, key, all] of [["f-sub", "sub", "All subsystems"], ["f-sev", "sev", "All severities"], ["f-evt", "evt", "All events"]]) {
    const sel = $(id), keep = sel.value, vals = [...new Set(m.rows.map((r) => r.record[key]).filter(Boolean))].sort();
    sel.replaceChildren(Object.assign(el("option", "", all), { value: "" }), ...vals.map((v) => Object.assign(el("option", "", v), { value: v })));
    sel.value = vals.includes(keep) ? keep : "";
  }
}

function renderFound() {
  const m = st.mined, host = $("found");
  if (!m) return;
  const gold = m.truth ? new Map(m.truth.map((t) => [t.line, t.record])) : null;
  const showRej = $("show-rej").checked, fs = $("f-sub").value, fv = $("f-sev").value, fe = $("f-evt").value;
  const rows = m.rows.filter((r) => (showRej || r.incident) && (!fs || r.record.sub === fs) && (!fv || r.record.sev === fv) && (!fe || r.record.evt === fe));
  host.replaceChildren();
  const inc = m.rows.filter((r) => r.incident), per = m.rows.length ? m.ms / m.rows.length : 0;
  let msg = `${m.name}: ${nfmt(inc.length)} incident${inc.length === 1 ? "" : "s"} in ${(m.ms / 1000).toFixed(1)} s` + (m.where === "server" ? " on the API server" : `, ${per.toFixed(0)} ms per examined line in this tab` + (m.threads > 1 ? ` on ${m.threads} worker threads` : "")) + ".";
  if (m.partial) msg += st.abort ? " Stopped early; the list covers the lines read so far." : ` Only the first ${nfmt(m.rows.length)} of ${nfmt(m.candidates)} warning-or-worse lines were examined` + (m.where === "server" ? " (the API's limit per request)." : ".");
  if (gold) {
    const v = m.rows.map((r) => verdict(r, gold)), c = (x) => v.filter((y) => y === x).length, found = c("match") + c("differs");
    msg += ` Against this file's ${gold.size} labelled incidents: ${found} found, ${c("match")} with every field right, ${c("missed")} missed, ${c("false alarm")} false alarm${c("false alarm") === 1 ? "" : "s"}.`;
  }
  $("fmeter").textContent = msg;
  $("dl-csv").disabled = $("dl-json").disabled = !m.rows.length;
  if (!rows.length) {
    host.append(el("p", "empty", !m.rows.length ? "This text has no lines at warning level or worse in a format the reader knows (logcat threadtime, logcat brief, or kernel with a <level> prefix)."
      : fs || fv || fe ? "Nothing matches these filters. Set them back to “All”." : "No line cleared the relevance threshold. Tick “Show lines set aside” to see what was examined."));
    return;
  }
  const head = el("div", "head");
  for (const h of ["Line", "Severity", "What happened", "Subsystem", "Copied values", gold ? "Label check" : "Relevance"]) head.append(el("span", "", h));
  host.append(head);
  for (const r of rows.slice(0, SHOWN)) {
    const box = el("div", "inc" + (r.incident ? "" : " rej")), b = el("button"), rec = r.record, sv = el("span", "sv"), last = el("span", "rl");
    b.type = "button"; b.setAttribute("aria-expanded", "false"); b.title = r.text;
    sv.append(el("i", "sev " + (rec.sev || "")), rec.sev || "");
    if (gold) { const v = verdict(r, gold); if (v) last.append(el("span", "mark " + (v === "match" ? "ok" : "miss"), v)); }
    if (r.relevance != null) last.append(r.relevance.toFixed(2));
    b.append(el("span", "ln", String(r.line)), sv, el("span", "ev", rec.evt || ""), el("span", "sb", rec.sub || ""),
      el("span", "cp", ["comp", "code", "dev", "codec", "res", "fps", "ms", "n"].filter((k) => rec[k] != null).map((k) => rec[k]).join("   ")), last);
    b.addEventListener("click", () => toggleDetail(box, b, r));
    box.append(b);
    host.append(box);
  }
  if (rows.length > SHOWN) host.append(el("p", "empty", `${nfmt(rows.length - SHOWN)} more rows are in the download.`));
}

// One row opened: the original line with its copied values marked, and the record beside it.
function toggleDetail(box, b, r) {
  const open = box.classList.toggle("open");
  b.setAttribute("aria-expanded", String(open));
  box.querySelector(".det")?.remove();
  if (!open) return;
  const det = el("div", "det"), eng = st.mined.adapter && st.audio ? st.audio : st.base, res = eng.extract(r.text), lv = el("div", "linkview"), dl = el("dl");
  renderLinked(lv, r.text, copiedRanges(res, fieldSpans(res)));
  for (const k of KEYS) if (r.record[k] != null) dl.append(el("dt", "", FIELD_NAMES[k]), el("dd", COPY.has(k) ? "c" : "", r.record[k]));
  const thr = st.mined.threshold;
  dl.append(el("dt", "", "Relevance"), el("dd", "", r.relevance == null ? "not scored" : `${r.relevance.toFixed(2)}: ${r.incident ? "kept" : "set aside"}` + (thr != null ? ` (the bar is ${thr.toFixed(2)})` : "")),
    el("dt", "", "Confidence"), el("dd", "", pct(r.confidence, 0)));
  const acts = el("div", "acts"), go = el("button", "btn ghost sm", "Open in the one-incident view");
  go.type = "button";
  go.addEventListener("click", () => { setMode("one"); $("log").value = r.text; clearExample(); run(); $("board").scrollIntoView({ block: "start" }); });
  acts.append(go);
  det.append(lv, dl, acts);
  box.append(det);
}

function download(name, type, body) {
  const a = el("a"); a.href = URL.createObjectURL(new Blob([body], { type })); a.download = name; document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

function setupFileMode() {
  $("mode-one").addEventListener("click", () => setMode("one"));
  $("mode-file").addEventListener("click", () => setMode("file"));
  for (const id of ["mode-one", "mode-file"]) $(id).addEventListener("keydown", (e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { const o = id === "mode-one" ? "mode-file" : "mode-one"; $(o).focus(); $(o).click(); } });
  const box = $("flog");
  box.addEventListener("input", () => { st.file = { name: "pasted text", text: box.value, truth: null }; st.mined = null; stats(box.value ? box.value.split(/\r?\n/).length : 0, candidates(box.value).length, 0, 0); });
  box.addEventListener("dragover", (e) => { e.preventDefault(); box.classList.add("over"); });
  box.addEventListener("dragleave", () => box.classList.remove("over"));
  box.addEventListener("drop", (e) => { e.preventDefault(); box.classList.remove("over"); readFile(e.dataTransfer.files[0]); });
  $("pick").addEventListener("click", () => $("file").click());
  $("file").addEventListener("change", () => { readFile($("file").files[0]); $("file").value = ""; });
  $("sample").addEventListener("click", async () => {
    try { const d = await J("data/sample_log.json"); setFile(d.name, d.text, d.truth); mineLog(); }
    catch (e) { $("fmeter").textContent = `Could not load the sample log: ${e.message}`; }
  });
  $("mine").addEventListener("click", mineLog);
  for (const id of ["show-rej", "f-sub", "f-sev", "f-evt"]) $(id).addEventListener("change", renderFound);
  const csvCell = (v) => { const x = v == null ? "" : String(v); return /[",\n]/.test(x) ? `"${x.replace(/"/g, '""')}"` : x; };
  $("dl-csv").addEventListener("click", () => {
    const m = st.mined; if (!m) return;
    const head = ["line", "incident", "relevance", "confidence", ...KEYS, "text"];
    const body = m.rows.map((r) => [r.line, +r.incident, r.relevance == null ? "" : r.relevance.toFixed(4), r.confidence.toFixed(4), ...KEYS.map((k) => r.record[k]), r.text].map(csvCell).join(","));
    download("sluice-incidents.csv", "text/csv", [head.join(","), ...body].join("\n") + "\n");
  });
  $("dl-json").addEventListener("click", () => {
    const m = st.mined; if (!m) return;
    download("sluice-incidents.json", "application/json", JSON.stringify({ file: m.name, lines: m.lines, examined: m.rows.length, threshold: m.threshold, adapter: m.adapter, rows: m.rows }, null, 1));
  });
}

function measureLatency() {
  const texts = st.examples.filter((e) => e.split !== "audio_test_ood").slice(0, 8).map((e) => e.text), ts = [];
  for (let k = 0; k < 3; k++) for (const t of texts) ts.push(st.base.extract(t).ms.total);
  ts.sort((a, b) => a - b);
  st.latency = ts[ts.length >> 1];
  const cell = $("lat-live");
  if (cell) cell.textContent = `${st.latency.toFixed(0)} ms`;
  setLatency(st.latency);
}

// ------------------------------------------------------------------ data-driven sections
const RUN_NAMES = {
  base: "Sluice", baseline: "Classical baseline (TF-IDF classifier + regular expressions)", "base-unconstrained": "Sluice, schema constraint off",
  nocopy: "No copy head", "nocopy-unconstrained": "No copy head, constraint off", "base-int8": "Sluice, int8 weights (what the API and this tab run)",
};
const SPLITS = [["test_id", "In distribution"], ["test_final", "Held-out, final"], ["test_fresh", "Held-out, dev B"], ["test_ood", "Held-out, dev A"], ["test_noisy", "Noisy"]];

function indexSummary(S) {
  const m = {};
  for (const r of S.split_metrics) (m[r.run_id] ||= {})[r.split] = { ...r };
  for (const r of S.micro_f1) if (m[r.run_id]?.[r.split]) m[r.run_id][r.split].f1 = r.f1;
  return m;
}

function renderTables(S, M, runs, model) {
  const b = M.base, set = (id, v) => { const e = $(id); if (e) e.textContent = v; };
  const P = model.tensors, nParams = Object.values(P).reduce((a, t) => a + t.shape.reduce((x, y) => x * y, 1), 0);
  set("m-params", (nParams / 1e6).toFixed(2) + " M"); set("f-params", (nParams / 1e6).toFixed(2) + " M");
  const int8 = runs["base-int8"]?.metrics?.bytes_int8, fp32 = runs["base-int8"]?.metrics?.bytes_fp32;
  if (int8) set("f-size", (int8 / 1e6).toFixed(2) + " MB");
  set("h-id", pct(b.test_id.exact_match)); set("h-final", pct(b.test_final.exact_match)); if (int8) set("h-size", (int8 / 1e6).toFixed(1) + " MB");
  set("f-id", pct(b.test_id.exact_match)); set("f-final", pct(b.test_final.exact_match)); set("f-noisy", pct(b.test_noisy.exact_match));
  if (M.baseline) set("f-bl", ["test_id", "test_final", "test_noisy"].map((s) => pct(M.baseline[s].exact_match)).join(", "));
  const all = SPLITS.map(([s]) => b[s]);
  set("f-valid", pct(Math.min(...all.map((r) => r.valid_rate)), 0)); set("f-hall", pct(Math.max(...all.map((r) => r.hallucination_rate)), 0));
  set("k-final", pct(b.test_final.exact_match)); set("k-hall", pct(Math.max(...all.map((r) => r.hallucination_rate)), 0));
  if (M.baseline) set("k-final-bl", pct(M.baseline.test_final.exact_match));
  if (int8) set("k-size", (int8 / 1e6).toFixed(2) + " MB");
  if (S.numpy_latency_ms) set("k-np", `${S.numpy_latency_ms.p50} ms`);
  const lora = runs["lora-ff-r8"], loraSeeds = S.seeds?.["lora-ff-r8"];
  if (lora) { set("f-lora", `${(lora.config.update_bytes_fp32 / 1e3).toFixed(0)} kB`); set("f-lora-acc", loraSeeds ? `${pct(loraSeeds.audio.mean)} (mean of ${loraSeeds.n} seeds)` : pct(lora.metrics.audio_test_id?.exact)); }
  const G = S.gate?.base;
  if (G) set("f-gate", G.held_out.probe_auroc.toFixed(2));
  set("lim-src", model.config.max_src); set("lim-tgt", model.config.max_tgt - 1);

  const tb = $("perftbl").tBodies[0];
  for (const [rid, name] of Object.entries(RUN_NAMES)) {
    if (!M[rid]) continue;
    const g = tb.insertRow(); g.className = "grp"; const gc = g.insertCell(); gc.colSpan = 7; gc.textContent = name;
    for (const [sp, label] of SPLITS) {
      const r = M[rid][sp]; if (!r) continue;
      const tr = tb.insertRow(); if (rid === "base") tr.className = "us";
      tr.insertCell(); tr.insertCell().textContent = label;
      const ci = S.stats?.[sp]?.[rid], iv = ci ? `${(100 * ci[1]).toFixed(1)} to ${(100 * ci[2]).toFixed(1)}` : "";
      for (const v of [pct(r.exact_match), iv, pct(r.f1), pct(r.valid_rate), pct(r.hallucination_rate)]) { const c = tr.insertCell(); c.className = "r"; c.textContent = v; }
    }
  }
  // the compact view: one row per system, exact match across the five sets
  const wide = $("perfwide").tBodies[0];
  for (const rid of Object.keys(RUN_NAMES)) {
    if (!M[rid]) continue;
    const tr = wide.insertRow(), cell = (t, cls) => { const c = tr.insertCell(); if (cls) c.className = cls; c.textContent = t; };
    if (rid === "base") tr.className = "us";
    cell(RUN_NAMES[rid]);
    for (const [sp] of SPLITS) cell(pct(M[rid][sp]?.exact_match), "r");
    cell(pct(Math.max(...SPLITS.map(([sp]) => M[rid][sp]?.hallucination_rate ?? 0))), "r");
  }
  // paired comparison with the baseline
  if (S.stats && M.baseline) {
    const pv = (p) => (p < 0.001 ? "p < 0.001" : `p = ${p.toFixed(p < 0.1 ? 3 : 2)}`), pts = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(100 * v).toFixed(1)}`;
    const parts = SPLITS.filter(([sp]) => S.stats[sp]).map(([sp, label]) => { const c = S.stats[sp].vs_baseline; return `${label[0].toLowerCase() + label.slice(1)} ${pts(c.diff)} points (${pts(c.diff_lo)} to ${pts(c.diff_hi)}, ${pv(c.p)})`; });
    $("signote").textContent = `Sluice against the classical baseline, paired on the same incidents, with a 95% bootstrap interval for the difference and an exact McNemar test: ${parts.join("; ")}. Where the interval spans zero the two systems are not distinguishable on that set.`;
  }
  // whole-log mode
  if (G) {
    const gt = $("gatetbl").tBodies[0], gr = (a, x, y, c) => { const tr = gt.insertRow(); tr.insertCell().textContent = a; for (const v of [x, y]) { const d = tr.insertCell(); d.className = "r"; d.textContent = v; } tr.insertCell().textContent = c; };
    const i = G.in_distribution, h = G.held_out, n = `${h.n_incidents} incident lines against ${h.n_unrelated} unrelated warning and error lines`;
    gr("Area under ROC, relevance probe", i.probe_auroc.toFixed(3), h.probe_auroc.toFixed(3), n);
    gr("Area under ROC, decoder confidence instead", i.confidence_auroc.toFixed(3), h.confidence_auroc.toFixed(3), "The alternative that needs no extra parameters");
    gr("Incidents kept", pct(i.incidents_kept), pct(h.incidents_kept), `Threshold ${G.threshold.toFixed(2)}, set to keep 95% of validation incidents`);
    gr("Unrelated lines rejected", pct(i.unrelated_rejected), pct(h.unrelated_rejected), "Same threshold; the unrelated lines are held-out in both columns");
    gr("Unrelated lines rejected by a confidence threshold", pct(i.unrelated_rejected_by_confidence), pct(h.unrelated_rejected_by_confidence), "Confidence threshold chosen to keep the same share of incidents");
    const mn = S.mining;
    if (mn) {
      const c = `${mn.files} generated logs of ${mn.lines / mn.files} lines, ${mn.labelled} labelled incidents in held-out wording among routine chatter and held-out unrelated errors`;
      gr("Whole log: precision of reported incidents", "", pct(mn.precision), c);
      gr("Whole log: labelled incidents found", "", pct(mn.recall), `${mn.true_positives} of ${mn.labelled}`);
      gr("Whole log: records exactly right, of those found", "", pct(mn.exact_on_found), "All fields equal the label");
      gr("Whole log: found and exactly right", "", pct(mn.end_to_end), "The end-to-end figure: detection and extraction both correct");
    }
    const A = S.gate.audio;
    $("gatenote").textContent = "The probe's pooling (mean and max over tokens, not mean alone) was chosen by looking at the held-out lines, so its held-out figures are slightly optimistic. " +
      (A ? `Merging the audio adapter changes the encoder, so the adapter ships its own probe: area under ROC ${A.in_distribution.probe_auroc.toFixed(3)} on seen wording and ${A.held_out.probe_auroc.toFixed(3)} on held-out wording, with ${pct(A.held_out.incidents_kept)} of held-out incidents kept. Adapting the encoder for a new subsystem makes "not mine" harder to tell.` : "");
  }
  // a real Android log, small sample: what the first gate did with warnings and errors it had never seen the like of (story "Real phone logs")
  const R = runs["real-android"]?.metrics;
  if (R?.candidates) {
    $("real-sum").textContent = `${R.lines.toLocaleString("en-US")} lines of a real phone's framework log, from the Loghub collection. ${R.candidates} of them are at warning level or worse (${R.distinct_messages} distinct messages from ${R.components.length} components), ` +
      (R.in_scope_candidates ? `${R.in_scope_candidates} from camera, codec or display components. ` : "none from a camera, codec or display component. ") +
      `The first gate, fitted on generated lines only, set aside ${R.rejected} of the ${R.candidates} and kept ${R.kept}; the highest relevance score was ${R.max_relevance.toFixed(2)}, against a threshold of ${R.threshold.toFixed(2)}.` +
      (R.kept ? "" : " No false alarm, but the sample is small and holds only three kinds of component.");
    const rt = $("realtbl").tBodies[0];
    for (const c of R.components) { const tr = rt.insertRow(); tr.insertCell().textContent = c.component; for (const v of [c.lines, c.kept, c.max_relevance.toFixed(2)]) { const d = tr.insertCell(); d.className = "r"; d.textContent = v; } }
  } else $("real-box").hidden = true;
  // copy-head ablation, under Accuracy
  if (M.nocopy && $("ablation")) {
    const a = M.nocopy, u = M["nocopy-unconstrained"], bu = M["base-unconstrained"];
    $("ablation").textContent = `Trained without the copy head (same data, same steps, a plain vocabulary softmax), the model reaches ${pct(a.test_id.exact_match)} in distribution and ${pct(a.test_final.exact_match)} on the final held-out set, against ${pct(b.test_id.exact_match)} and ${pct(b.test_final.exact_match)} with it` +
      (u && bu ? `; with the schema constraint off it invents a value in ${pct(u.test_final.hallucination_rate)} of held-out records, against ${pct(bu.test_final.hallucination_rate)}.` : ".") + " One training run each; Figure 3 shows both validation curves.";
  }
  const sz = $("sizetbl").tBodies[0], row = (a, v, c, id) => { const tr = sz.insertRow(); tr.insertCell().textContent = a; const x = tr.insertCell(); x.className = "r"; x.textContent = v; if (id) x.id = id; tr.insertCell().textContent = c; };
  const bm = runs.base.metrics, bc = runs.base.config;
  row("Parameters", nParams.toLocaleString("en-US"), `${bc.enc_layers} encoder + ${bc.dec_layers} decoder layers, width ${bc.d}, ${bc.heads} heads, vocabulary ${bc.vocab}`);
  if (fp32) row("Weights, float32", (fp32 / 1e6).toFixed(2) + " MB", "PyTorch checkpoint");
  if (int8) row("Weights, int8", (int8 / 1e6).toFixed(2) + " MB", "Matrices rounded to 8 bits per tensor, vectors kept in float32; its accuracy is the last block of the table under Accuracy, View detailed results");
  if (lora) row("Audio adapter", `${(lora.config.update_bytes_fp32 / 1e3).toFixed(0)} kB`, `${lora.config.trainable_params.toLocaleString("en-US")} trainable parameters, rank ${lora.config.r}, ${(100 * lora.config.trainable_params / lora.config.total_params).toFixed(1)}% of the model`);
  if (bm.latency_single_ms) row("Latency, PyTorch", `${bm.latency_single_ms.p50} ms`, `On the machine the model was built on: median of ${bm.latency_single_ms.n} single requests, ${bm.latency_single_ms.threads} CPU threads; 95th percentile ${bm.latency_single_ms.p95} ms`);
  if (S.numpy_latency_ms) row("Latency, NumPy runtime", `${S.numpy_latency_ms.p50} ms`, `On the same machine. What the API and the command line run: int8 weights, key/value cache, ${S.numpy_latency_ms.n} single requests; 95th percentile ${S.numpy_latency_ms.p95} ms`);
  if (st.llm?.sluice_cpu_ms) row("Latency, on a free cloud notebook's CPU", `${st.llm.sluice_cpu_ms} ms`, "Measured in the notebook that ran the language-model comparison, on the same machine as the language model");
  row("Latency, JavaScript in this tab", "measuring", "Median over 24 extractions in plain JavaScript on your device, one thread", "lat-live");
  if (bm.train_seconds) row("Training time", `${(bm.train_seconds / 60).toFixed(0)} min`, `${bc.steps} steps, batch ${bc.bs}, on 2 CPU cores, no GPU`);
  const nTest = ["test_id", "test_final", "test_fresh", "test_ood", "test_noisy"].reduce((a, k) => a + (S.counts[k] || 0), 0);
  row("Labelled data", `${S.counts.train.toLocaleString("en-US")} / ${S.counts.val} / ${nTest.toLocaleString("en-US")}`, "Train / validation / test incidents for the three base subsystems; audio adds 800 / 150 / 600");

  const ft = $("fieldtbl").tBodies[0], ex = { comp: "Camera3-Device", code: "-110, 0x8a40d817", dev: "imx766, DSI-1", codec: "hevc, H.264", res: "3840x2160", fps: "60", ms: "850", n: "17" };
  for (const k of KEYS) {
    const tr = ft.insertRow();
    tr.insertCell().append(el("code", "", k));
    tr.insertCell().append(el("span", "tag " + (COPY.has(k) ? "copy" : "enum"), COPY.has(k) ? "copy" : "enum"));
    tr.insertCell().textContent = model.field_doc[k] + (["sub", "sev", "evt"].includes(k) ? " (required)" : "");
    const c = tr.insertCell();
    if (COPY.has(k)) c.append(el("code", "", ex[k]));
    else if (k === "evt") c.textContent = `${model.schema.enums.evt.length} event types, six per subsystem, e.g. ` + model.schema.enums.evt.filter((_, i) => i % 6 === 0).join(", ");
    else c.textContent = model.schema.enums[k].join(", ");
  }
}

// The comparison with a pretrained LLM comes from a file the Colab notebook writes; until it has been run the tab says so.
function renderLLM(d) {
  if (!d || d.status !== "ok") return;
  st.llm = d;
  $("llm-off").hidden = true; $("llm-on").hidden = false; $("sub-llm").hidden = false;
  const sets = SPLITS.filter(([s]) => d.splits[s]), f = d.splits.test_final || d.splits[sets[0][0]], n = (v) => v.toLocaleString("en-US");
  const pts = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(100 * v).toFixed(1)}`, c = f.finetuned_minus_sluice;
  const all = sets.map(([sp]) => d.splits[sp]), ratio = Math.round(d.model_params / 1289345);
  const batched = all.reduce((a, x) => a + x.llm_finetuned.ms_per_incident, 0) / all.length;
  const verdict = c.diff_lo > 0 ? `more accurate than Sluice on the final held-out set by ${pts(c.diff).slice(1)} points` : c.diff_hi < 0 ? `less accurate than Sluice on the final held-out set by ${pts(c.diff).slice(1)} points` : "not distinguishable from Sluice on the final held-out set";
  const ahead = all.filter((x) => x.finetuned_minus_sluice.diff_lo > 0).length, behind = all.filter((x) => x.finetuned_minus_sluice.diff_hi < 0).length;
  $("llm-sum").replaceChildren(el("b", "", `The fine-tuned LLM is ${verdict}. `),
    `${d.model} has ${(d.model_params / 1e6).toFixed(0)} M parameters, ${ratio} times as many as Sluice. Only prompted, with the schema and two examples, it gets ${pct(f.llm_prompted.exact)} of the final held-out incidents exactly right. ` +
    `Fine-tuned with a rank-${d.lora.rank} LoRA adapter on the same ${n(d.n_train)} training incidents (${n(d.lora.trainable_params)} trainable parameters, ${d.train_minutes} minutes on a ${d.gpu}) it gets ${pct(f.llm_finetuned.exact)}, against ${pct(f.sluice.exact[0])} for Sluice on the same ${f.n} incidents ` +
    `(95% interval for the difference ${pts(c.diff_lo)} to ${pts(c.diff_hi)} points). It is ahead on ${ahead} of the ${all.length} test sets${behind ? ` and behind on ${behind}` : ""}; on the rest the interval includes zero.`);
  const tb = $("llmtbl").tBodies[0];
  tb.replaceChildren();
  for (const [sp, label] of sets) {
    const x = d.splits[sp], tr = tb.insertRow(), cell = (t, cls = "r") => { const e = tr.insertCell(); e.className = cls; e.textContent = t; }, dd = x.finetuned_minus_sluice;
    cell(label, ""); cell(pct(x.sluice.exact[0])); cell(pct(x.llm_finetuned.exact)); cell(`${pts(dd.diff)} (${pts(dd.diff_lo)} to ${pts(dd.diff_hi)})`);
    cell(pct(x.llm_prompted.exact)); cell(pct(x.baseline.exact[0])); cell(pct(x.llm_finetuned.valid)); cell(pct(x.llm_finetuned.invented));
  }
  const worstValid = Math.min(...all.map((x) => x.llm_finetuned.valid)), sluiceInvented = Math.max(...all.map((x) => x.sluice.invented));
  $("llm-meta").textContent = `${f.n} incidents per test set, drawn once with a fixed seed, so Sluice's figures differ slightly from those under Accuracy; the difference is paired on the same incidents. Settings were fixed before the run and the final set was scored once. ` +
    `The LLM decodes freely, without Sluice's schema constraint: its answers were valid records ${pct(worstValid)} to 100% of the time, where Sluice's decoder makes every record valid${sluiceInvented === 0 ? " and never returned a value that is not in the input" : ""}. ` +
    `Measured ${d.date} with transformers ${d.versions.transformers} and peft ${d.versions.peft}; one fine-tuning run.`;
  const tr = $("llm-trade").tBodies[0], row = (a, b, k) => { const r = tr.insertRow(); r.insertCell().textContent = a; for (const v of [b, k]) { const e = r.insertCell(); e.className = "r"; e.textContent = v; } };
  tr.replaceChildren();
  row("Parameters", n(1289345), `${n(d.model_params)} (${ratio} times as many)`);
  row("Size to ship", "1.3 MB (int8)", `about ${(d.model_params * 2 / 1e9).toFixed(1)} GB at 16 bits a weight, plus a ${(d.lora.adapter_bytes_fp32 / 1e6).toFixed(0)} MB adapter`);
  row("One incident, one request at a time", `${d.sluice_cpu_ms} ms on the CPU of the same machine`, `${n(Math.round(d.single_request_ms_gpu))} ms on the ${d.gpu} GPU`);
  row("One incident, in batches of 32", "not measured", `about ${batched.toFixed(0)} ms on the ${d.gpu} GPU`);
  row("Training", "27 minutes on two CPU cores, from scratch", `${d.train_minutes} minutes on a ${d.gpu}, on top of pretrained weights`);
  row("Runs in a browser tab", "yes", "no");
  row("Record always valid", "yes, by construction", `no: ${pct(worstValid)} on the hardest set`);
  row("Exact match, final held-out set", pct(f.sluice.exact[0]), pct(f.llm_finetuned.exact));
  $("llm-trade-note").textContent = "The LLM's speed is as measured, not tuned: the adapter is not merged into the weights and generation is the library's plain loop. A tuned server would be faster; it would still need the GPU.";
  const R = d.real_logs_full;
  if (R?.examined) {
    $("llm-real").hidden = false;
    const top = R.components.reduce((a, b) => (b.kept > a.kept ? b : a)), unparsed = (R.components.find((k) => k.component === "?") || {}).lines || 0;
    const share = R.kept ? Math.round((100 * top.kept) / R.kept) : 0, scaled = Math.round((R.kept / R.examined) * R.candidates / 100) * 100;
    const allFalse = R.kept > 0 && R.in_scope_kept === 0;   // nothing it kept came from a component that even sounds in scope
    const lead = !R.kept ? `On the full log the first gate kept none of ${n(R.examined)} warning and error lines. `
      : allFalse ? `On the full log the first gate raises false alarms: it kept ${n(R.kept)} of ${n(R.examined)} warning and error lines (${pct(R.kept / R.examined)}), none of them from a camera, codec or display component. `
      : `On the full log the first gate kept ${n(R.kept)} of ${n(R.examined)} warning and error lines (${pct(R.kept / R.examined)}); ${n(R.in_scope_kept)} of those came from components that sound like camera, codec or display. `;
    $("llm-real-sum").replaceChildren(el("b", "", lead),
      `${R.source}: ${n(R.lines)} lines, ${n(R.candidates)} of them at warning level or worse; an evenly spaced sample of ${n(R.examined)} (${n(R.distinct_messages)} distinct messages) went through Sluice and its gate. ` +
      (R.kept ? `${n(top.kept)} of the lines it kept (${share}%) are from ${top.component}. ` : "") +
      (allFalse ? `At that rate the whole log would raise about ${n(scaled)} false alarms. That gate had been fitted on about thirty generated kinds of unrelated error; it needed real ones. ` : "") +
      `${n(R.in_scope_candidates)} sampled lines came from components that sound in scope, mostly user-interface classes with "Panel" in the name, and the gate kept ${n(R.in_scope_kept)} of them.`);
    const rt = $("llm-realtbl").tBodies[0]; rt.replaceChildren();
    const order = [...R.components].sort((a, b) => b.kept - a.kept || b.lines - a.lines).slice(0, 12);
    for (const k of order) { const tr = rt.insertRow(); tr.insertCell().textContent = k.component === "?" ? "(tag not parsed)" : k.component; tr.insertCell().textContent = k.in_scope ? "yes" : ""; for (const v of [n(k.lines), n(k.kept), k.max_relevance.toFixed(2)]) { const e = tr.insertCell(); e.className = "r"; e.textContent = v; } }
    $("llm-real-note").textContent = `The ${order.length} components with the most kept lines, of ${R.components.length} recorded.` + (unparsed ? ` For ${n(unparsed)} lines the component could not be read because the tag is padded with spaces; that slip in this run is fixed in scripts/real_logs.py and affects this grouping and the in-scope count, not the gate's decisions.` : "");
    const et = $("llm-realex").tBodies[0]; et.replaceChildren();
    for (const e of R.examples_kept || []) { const tr = et.insertRow(); tr.insertCell().textContent = e.text; tr.insertCell().textContent = JSON.stringify(e.record); const r = tr.insertCell(); r.className = "r"; r.textContent = e.relevance.toFixed(2); }
    if (!(R.examples_kept || []).length) { const tr = et.insertRow(), x = tr.insertCell(); x.colSpan = 3; x.textContent = "The gate kept no line of the sample."; }
  }
  // the start page shows the headline figure
  $("h-llm-box").hidden = false; $("h-llm").textContent = pct(f.llm_finetuned.exact); $("h-ratio").textContent = ratio;
}

// Follow-up measurements, each shown only when its run exists: the gate refitted with real lines, the real log's own multimedia
// messages, three training runs of the LLM, and the cascade (Sluice first, the LLM for what it is unsure about).
function renderFollowup(runs, S) {
  const n = (v) => v.toLocaleString("en-US"), p0 = (v) => pct(v, 0), d = st.llm, link = (text, href) => Object.assign(el("a", "", text), { href });
  const cell = (tr, t, cls = "r") => { const e = tr.insertCell(); e.className = cls; e.textContent = t; return e; };
  const R2 = runs["real-android"]?.metrics, RF = d?.real_logs_full, GF = S.gate?.base?.real, MD = runs["real-media"]?.metrics, CS = runs.cascade?.metrics;

  // ---- story: Real phone logs (stories.js adds the large figures)
  if (R2?.candidates || RF?.examined || GF || MD) {
    $("realp-off").hidden = true; $("realp-on").hidden = false; $("sub-real").hidden = false; $("h-card-real").hidden = false;
    const K = MD?.known_kind_summary, a = GF?.generated_only, b = GF?.with_real_lines, none = (k, of) => (k ? `${k} of the ${of}` : `none of the ${of}`);
    if (!(GF && MD)) $("realp-lead").replaceChildren(el("b", "", "Everything else on this site is measured on generated logs. "), "This page is the test on a real one. Only part of it has been run for this copy of the site.");
    if (GF) {
      $("gatefix").hidden = false;
      const worst = b.worst_components?.[0], G = S.gate.base, F = GF.first_gate_on_generated?.base, nNew = GF.n_seen_components_new_messages;
      $("gatefix-sum").replaceChildren(el("b", "", `Real examples cut the false alarms from ${pct(a.false_alarm_rate)} to ${pct(b.false_alarm_rate)}. `),
        `The gate was refitted with ${n(GF.n_fit)} real warning and error lines as examples of "not mine": one per distinct message, from the first half of the log and from half of its components. Both gates then read the same ${n(GF.n)} lines from the second half of the log, none from a camera, codec, display or audio component, so every line kept is a false alarm. ` +
        `For components the gate had examples of, false alarms went from ${pct(a.false_alarm_rate_seen_components)} to ${pct(b.false_alarm_rate_seen_components)}. For components it had never seen they only fell from ${pct(a.false_alarm_rate_unseen_components)} to ${pct(b.false_alarm_rate_unseen_components)}` +
        (worst ? `, and ${n(worst.kept)} of the ${n(b.kept)} lines still kept are from ${worst.component}.` : ".") + " Real examples fix what they cover and do not carry over to new kinds of message.");
      const t = $("gatefixtbl").tBodies[0]; t.replaceChildren();
      const rows = [["All", GF.n, `${n(a.kept)} (${pct(a.false_alarm_rate)})`, `${n(b.kept)} (${pct(b.false_alarm_rate)})`],
        ["Components it had examples of", GF.n_seen_components, pct(a.false_alarm_rate_seen_components), pct(b.false_alarm_rate_seen_components)]];
      if (nNew != null) rows.push(["Of those, messages it was not shown", nNew, pct(a.false_alarm_rate_seen_components_new_messages), pct(b.false_alarm_rate_seen_components_new_messages)]);
      rows.push(["Components it never saw", GF.n_unseen_components, pct(a.false_alarm_rate_unseen_components), pct(b.false_alarm_rate_unseen_components)]);
      for (const [label, cnt, x, y] of rows) { const tr = t.insertRow(); cell(tr, label, ""); cell(tr, n(cnt)); cell(tr, x); cell(tr, y); }
      $("gatefix-note").textContent = (nNew != null ? `A phone repeats itself: ${n(GF.n_seen_components - nNew)} of the ${n(GF.n_seen_components)} later lines from known components carry a message the refit had already been shown, numbers aside. So that row mostly measures recognising the same message again. The row below it is the stricter test, and with ${n(nNew)} lines a small one. ` : "") +
        `The gate on this site is the refitted one. On the generated test lines it changed little: it keeps ${pct(G.held_out.incidents_kept)} of held-out incidents` + (F ? ` (${pct(F.incidents_kept)} before)` : "") + ` and rejects ${pct(G.held_out.unrelated_rejected)} of generated unrelated lines` + (F ? ` (${pct(F.unrelated_rejected)} before)` : "") +
        `. Components were split by a hash of their names. To reproduce: python scripts/real_logs.py --full, then python -m sluice.gate.`;
    }
    if (MD) {
      $("media-box").hidden = false;
      const L = MD.by_label, fail = (L.failure_known_kind?.messages || 0) + (L.failure_other_kind?.messages || 0);
      $("media-sum").replaceChildren(el("b", "", `The log has ${fail} distinct real failure messages from multimedia components. ${K.messages} are of a kind Sluice has an event for, and whole-log mode found ${none(K.kept, K.messages).replace(/ of the \d+$/, "")} of them. `),
        `${n(MD.lines)} warning and error lines of the log come from components whose names suggest camera, codec, display or audio: ${n(MD.messages)} distinct messages, each read and labelled. Most are not failures at all but traces, status lines and statistics written at error level. ` +
        `With the gate switched off, Sluice names the right event for ${K.event_right} of the ${K.messages} and gets event and component name both right for ${K.event_and_component_right ? K.event_and_component_right : "none"}. Its list of events was written for this project and not taken from real logs, and real logs word failures differently. It needs real labelled incidents to train on.`);
      const names = { failure_known_kind: "A failure Sluice has an event for", failure_other_kind: "A failure it has no event for", not_a_failure: "Not a failure: a trace or status line", unclear: "Unclear from the message alone" };
      const t = $("mediatbl").tBodies[0]; t.replaceChildren();
      for (const k of Object.keys(names)) if (L[k]) { const tr = t.insertRow(); cell(tr, names[k], ""); cell(tr, n(L[k].messages)); cell(tr, n(L[k].lines)); cell(tr, n(L[k].kept_messages)); }
      const kt = $("mediaknown").tBodies[0]; kt.replaceChildren();
      for (const x of MD.known_kind) { const tr = kt.insertRow(); cell(tr, x.component, ""); tr.insertCell().append(el("code", "", x.message)); cell(tr, x.event, ""); cell(tr, x.kept ? "yes" : "no", ""); cell(tr, x.event_read + (x.event_right ? " (right event)" : ""), ""); }
      $("media-known-sum").textContent = `The ${MD.known_kind.length} real failures of a kind Sluice has an event for`;
      const what = { not_a_failure: "not a failure", failure_other_kind: "a failure of a kind it has no event for", failure_known_kind: "a failure of a known kind", unclear: "unclear" };
      $("media-note").textContent = `Labels: one reading of each distinct message, a first pass made with an AI assistant and not checked by a domain expert. They are in artifacts/real_media_labels.json, so anyone can check them. ` +
        (MD.kept.length ? `The gate kept ${MD.kept.length} of the ${n(MD.messages)} messages: ${MD.kept.map((k) => `${k.component} (${n(k.lines)} ${k.lines === 1 ? "line" : "lines"}, ${what[k.label]})`).join(" and ")}. ` : `The gate kept none of the ${n(MD.messages)} messages. `) +
        "To reproduce: python scripts/real_logs.py --full, then python scripts/real_media.py.";
    }
  }

  // ---- story: Against an LLM, three training runs and the merged adapter
  if (CS && d) {
    const sets = SPLITS.filter(([sp]) => CS.llm_seeds[sp] && CS.splits[sp]), f = CS.splits.test_final, k = CS.seeds.length;
    $("seeds-box").hidden = false;
    $("seeds-sum").replaceChildren(el("b", "", `Trained ${k} more times, the LLM gets ${pct(f.llm_min)} to ${pct(f.llm_max)} on the final held-out set. `),
      `The mean is ${pct(f.llm_mean)}, against ${pct(f.sluice)} for Sluice on the same incidents, so its lead does not come from one lucky run. The runs differ by several points on the held-out sets, so a gap of that size between two single runs means little.` +
      (d.seed === CS.seeds[0] ? ` The run in the table above shares its seed with run 1 here and still differs from it: training on a GPU does not repeat bit for bit.` : ""));
    const tbl = $("seedstbl"), hr = tbl.tHead.rows[0];
    hr.replaceChildren(el("th", "", "Exact match"), ...CS.seeds.map((x, i) => el("th", "r", `Run ${i + 1} (seed ${x})`)), el("th", "r", "Mean"), el("th", "r", "Sluice"));
    tbl.tBodies[0].replaceChildren();
    for (const [sp, label] of sets) { const tr = tbl.tBodies[0].insertRow(); cell(tr, label, ""); for (const v of CS.llm_seeds[sp].exact) cell(tr, pct(v)); cell(tr, pct(CS.splits[sp].llm_mean)).style.fontWeight = 600; cell(tr, pct(CS.splits[sp].sluice)); }
    $("llm-meta").textContent = $("llm-meta").textContent.replace("; one fine-tuning run.", `. This table is one fine-tuning run; ${k} more are summarised below.`);
    $("llm-next").textContent = "Two next steps: use both together, as measured above, or distil the LLM into Sluice by labelling varied and real text with it and training the small model on that.";
    if (CS.speed) {
      const body = $("llm-trade").tBodies[0], tr = body.insertRow(Math.min(3, body.rows.length)), sp = CS.speed;
      cell(tr, "The same, with the adapter merged into the weights", ""); cell(tr, "does not apply"); cell(tr, `${n(Math.round(sp.single_request_ms_adapter_merged))} ms on the ${d.gpu} GPU`);
      $("llm-trade-note").textContent = `Merging the adapter into the weights roughly halves the LLM's time for a single request (${n(Math.round(sp.single_request_ms_adapter_separate))} ms before, in the same session). Generation is still the library's plain loop. A tuned server would be faster; it would still need the GPU.`;
    }
  }

  // ---- the cascade, inside the same story
  if (CS) {
    $("casc-on").hidden = false;
    const sets = SPLITS.filter(([sp]) => CS.splits[sp]), at = (sp, t) => CS.splits[sp].table.find((x) => x.threshold === t), T = CS.thresholds.includes(0.8) ? 0.8 : CS.thresholds[0];
    const f = CS.splits.test_final, nz = CS.splits.test_noisy, f8 = at("test_final", T), n8 = at("test_noisy", T), k = CS.seeds.length;
    $("casc-lead").replaceChildren(el("b", "", "Sluice answers first and hands over only what it is unsure about. "),
      `When its confidence is below a threshold, the fine-tuned LLM's answer is used instead. On familiar input this reaches the LLM's accuracy while the LLM sees about one incident in ten. On wording Sluice has never seen it closes only part of the gap, because Sluice is sometimes sure and wrong.`);
    $("cf-noisy").textContent = pct(n8.exact); $("cf-noisy-t").textContent = `on noisy input with ${p0(n8.sent)} of incidents handed to the LLM. The LLM alone gets ${pct(nz.llm_mean)}`;
    $("cf-final").textContent = pct(f8.exact); $("cf-final-t").textContent = `on never-seen wording with ${p0(f8.sent)} handed over. Sluice alone gets ${pct(f.sluice)}, the LLM alone ${pct(f.llm_mean)}`;
    $("cf-caught").textContent = p0(f8.sluice_wrong_caught); $("cf-caught-t").textContent = `of Sluice's mistakes on never-seen wording come with confidence below ${T}. The rest it is sure about, so they are never handed over`;
    const hr = $("casctbl").tHead.rows[0], tb = $("casctbl").tBodies[0];
    hr.replaceChildren(el("th", "", "Hand over to the LLM when Sluice's confidence is"), ...sets.map(([, label]) => el("th", "r", label)));
    tb.replaceChildren();
    const line = (label, vals) => { const tr = tb.insertRow(); cell(tr, label, ""); for (const [v, small] of vals) { const c = cell(tr, v); if (small) c.append(el("small", "", small)); } };
    line("never: Sluice alone", sets.map(([sp]) => [pct(CS.splits[sp].sluice)]));
    CS.thresholds.forEach((t, i) => line(`below ${t}`, sets.map(([sp]) => { const x = CS.splits[sp].table[i]; return [pct(x.exact), `${p0(x.sent)} handed over`]; })));
    line("always: the LLM alone", sets.map(([sp]) => [pct(CS.splits[sp].llm_mean)]));
    const ms = d && CS.speed ? d.sluice_cpu_ms + f8.sent * CS.speed.single_request_ms_adapter_merged : null;
    $("casc-note").textContent = `${CS.n_eval} incidents per test set, the same ones as in the comparison above; the LLM's figures are the mean of ${k} training runs. The thresholds were fixed in advance and nothing was tuned on these sets. ` +
      `This is worked out from each model's stored answers to the same incidents: the two were not run together as one service, and the hosted API does not call an LLM. ` +
      (ms ? `From the two measured times, handing over ${p0(f8.sent)} of single requests would average about ${n(Math.round(ms / 10) * 10)} ms an incident, against ${n(Math.round(CS.speed.single_request_ms_adapter_merged / 10) * 10)} ms for the LLM alone; that is an estimate, not a measurement.` : "");
  }
}

function renderIteration(S, M) {
  const host = $("iter"), i1 = S.iteration1, i2 = S.iteration2, b = M.base, bl = M.baseline;
  if (!i1 || !i2) return;
  const held = (S.comp_by_name || []).find((r) => r.split === "test_final" && r.held_out_name === 1);
  const paras = [
    ["1. Templates only. ", `${pct(i1.test_id.exact)} in distribution, ${pct(i1.test_ood.exact)} on held-out phrasing (dev A). Event F1 on held-out templates was ${pct(i1.test_ood.evt_f1, 0)} and copied spans were cut short in unfamiliar sentences. With five templates per event the model had memorised sentence shapes.`],
    ["2. Fragment-composed messages. ", `Half of the training messages became shuffled fragments (a cue phrase, one phrase per field, fillers) built only from training wording; inputs got zero to four unrelated lines; input tokens were randomly masked. Noisy input went from ${pct(i1.test_noisy.exact)} to ${pct(i2.test_noisy.exact)} and dev A from ${pct(i1.test_ood.exact)} to ${pct(i2.test_ood.exact)}. A second held-out set in plainer wording (dev B) scored ${pct(i2.test_fresh.exact)}, well behind the classical baseline's ${pct(i2.baseline.test_fresh)}. The database explained it: component names seen in training were copied correctly ${pct(i2.test_fresh.comp_acc_seen_names)} of the time, held-out names ${pct(i2.test_fresh.comp_acc_held_out_names)}. Numbers were sampled, so the model had learned to copy them. Names came from a list of about seventeen, so it had memorised them.`],
    ["3. Sampled names. ", `A third of the component names in training are now random strings and device names are drawn fresh for every incident. Both held-out sets had been read by then, so a third was written before this model was trained and scored once: ${pct(b.test_final.exact_match)}` + (bl ? `, against ${pct(bl.test_final.exact_match)} for the classical baseline` : "") + `. ` + (held ? `Held-out component names are now copied correctly ${pct(held.comp_acc)} of the time. ` : "") + `Dev B is at ${pct(b.test_fresh.exact_match)} and dev A at ${pct(b.test_ood.exact_match)}.`],
    ["What remains. ", `Same architecture throughout; every fix was to the training data. Templates that share little vocabulary with training are still misread (Figure 8). A model with no pretraining cannot know that two unrelated phrasings mean the same thing, which is the case for escalating low-confidence inputs to a large language model (Figure 7).`],
  ];
  for (const [h, t] of paras) { const p = el("p"); p.append(el("b", "", h), t); host.append(p); }
}

// figure container (figs-<name>) -> the story it sits in
const FIG_HOSTS = { accuracy: "accuracy", training: "accuracy", rank: "audio", budget: "audio", forget: "audio", conf: "llm", gate: "real", llm: "llm", cascade: "llm", real: "real" };
function renderFigures(S, M, runs, tlog) {
  st.figArgs = [S, M, runs, tlog];
  const H = Object.fromEntries(Object.keys(FIG_HOSTS).map((g) => [g, $("figs-" + g)]));
  for (const h of Object.values(H)) h.replaceChildren();
  let n = 0;
  const present = (ids) => ids.filter((id) => M[id]);
  // 1. exact match by test set
  {
    const ids = present(["base", "baseline", "base-unconstrained", "nocopy"]), names = { base: "Sluice", baseline: "Classical baseline", "base-unconstrained": "Constraint off", nocopy: "No copy head" };
    const ci = (id, k) => SPLITS.map(([s]) => S.stats?.[s]?.[id]?.[k]);
    const series = ids.map((id, i) => ({ name: names[id], color: [C.s1, C.s2, C.s3, C.s4][i], values: SPLITS.map(([s]) => M[id][s]?.exact_match), ...(S.stats && (id === "base" || id === "baseline") ? { lo: ci(id, 1), hi: ci(id, 2) } : {}) }));
    figure(H.accuracy, { num: ++n, title: "Exact match by test set", caption: "Share of incidents where every field of the record equals the label. 900 incidents per set. Whiskers on Sluice and the baseline: 95% bootstrap interval.", legend: series,
      table: { head: ["System", ...SPLITS.map((s) => s[1])], rows: series.map((s) => [s.name, ...s.values.map((v) => pct(v))]) },
      draw: (ctx) => groupedBars(ctx, { groups: SPLITS.map((s) => s[1]), series }) });
  }
  // 2. field F1 on held-out phrasing
  {
    const get = (rid) => Object.fromEntries(S.field_f1.filter((r) => r.run_id === rid && r.split === FIELD_SPLIT).map((r) => [r.field, r]));
    const a = get("base"), b = get("baseline");
    const rows = KEYS.map((k) => ({ label: k, a: a[k]?.f1, b: b[k]?.f1, n: a[k] ? a[k].tp + a[k].fn : 0 }));
    const lo = Math.max(0, Math.floor(Math.min(...rows.flatMap((r) => [r.a ?? 1, r.b ?? 1])) * 10) / 10 - 0.1);
    figure(H.accuracy, { num: ++n, title: "Field F1 on the final held-out set", caption: "Per field, Sluice against the classical baseline. The baseline parses severity and component from the line header.", height: 300,
      legend: [{ name: "Sluice", color: C.s1 }, { name: "Classical baseline", color: C.s2 }],
      table: { head: ["Field", "Sluice", "Baseline", "Labelled"], rows: rows.map((r) => [r.label, pct(r.a), pct(r.b), r.n]) },
      draw: (ctx) => dumbbell(ctx, { rows, a: { name: "Sluice", color: C.s1 }, b: { name: "Classical baseline", color: C.s2 }, lo }) });
  }
  // 3. training curve
  {
    const mk = (rid) => tlog.filter((r) => r.run_id === rid && r.val_exact != null).map((r) => ({ x: r.step, y: r.val_exact }));
    const series = [{ name: mk("nocopy").length ? "With copy head" : "Sluice", short: mk("nocopy").length ? "copy head" : "Sluice", color: C.s1, points: mk("base") }];
    if (mk("nocopy").length) series.push({ name: "No copy head", short: "no copy", color: C.s4, points: mk("nocopy") });
    const ticks = series[0].points.filter((_, i, a) => i % Math.ceil(a.length / 5) === Math.ceil(a.length / 5) - 1).map((p) => p.x);
    figure(H.training, { num: ++n, title: "Validation exact match during training", caption: "Checked every 250 steps on 200 validation incidents, constrained decoding.", legend: series,
      table: { head: ["Step", ...series.map((s) => s.name)], rows: series[0].points.map((p, i) => [p.x, ...series.map((s) => pct(s.points[i]?.y))]) },
      draw: (ctx) => lines(ctx, { series, xLabel: "Training step", xTicks: ticks, markers: false }) });
  }
  // repeated-seed runs (ids ending -s1, -s2) are folded into their configuration as a mean and a range
  const lr = Object.values(runs).filter((r) => (r.kind === "lora" || r.kind === "full_ft") && r.metrics.audio_test_id && r.metrics.test_id && !/-s\d+$/.test(r.run_id));
  const sd = (id, k) => S.seeds?.[id]?.[k];
  if (lr.filter((r) => r.kind === "lora").length >= 6) {
    const a = (r, sp) => r.metrics[sp]?.exact;
    // 4. rank sweep
    {
      const pick = (targets) => lr.filter((r) => r.config.targets === targets && r.config.replay && r.config.n_audio === 800 && r.config.lr === 0.005 && r.kind === "lora")
        .sort((x, y) => x.config.r - y.config.r).map((r) => { const m = sd(r.run_id, "audio"); return { x: r.config.trainable_params, y: m ? m.mean : a(r, "audio_test_id"), r: r.config.r, ood: sd(r.run_id, "audio_ood")?.mean ?? a(r, "audio_test_ood"), ...(m ? { lo: m.min, hi: m.max, k: S.seeds[r.run_id].n } : {}) }; });
      const series = [{ name: "Adapters on attention and feed-forward", short: "attn+FF", color: C.s1, points: pick("attn_ff") }, { name: "Adapters on attention query and value only", short: "q,v", color: C.s2, points: pick("attn_qv") }];
      const full = lr.find((r) => r.run_id === "full-ft"), fm = sd("full-ft", "audio"), fullY = full ? (fm ? fm.mean : a(full, "audio_test_id")) : null;
      const allp = series.flatMap((s) => s.points), rng = (p) => (p.lo != null ? `${pct(p.lo)} to ${pct(p.hi)} (${p.k})` : "one run");
      figure(H.rank, { num: ++n, title: "New-subsystem accuracy against adapter size", caption: `Audio test set, exact match, ranks 1 to 16. Points with a bar are the mean and range of three seeds. Dashed line: fine-tuning all ${full ? full.config.total_params.toLocaleString("en-US") : ""} weights` + (fm ? ` (mean of ${S.seeds["full-ft"].n} seeds, ${pct(fm.min)} to ${pct(fm.max)}).` : "."), legend: [...series, { name: "Full fine-tuning", color: "#51605A", dash: true }],
        table: { head: ["Placement", "Rank", "Trainable parameters", "Audio", "Range (runs)", "Audio, held-out phrasing"], rows: series.flatMap((s) => s.points.map((p) => [s.name, p.r, p.x.toLocaleString("en-US"), pct(p.y), rng(p), pct(p.ood)])).concat(full ? [["Full fine-tuning", "", full.config.trainable_params.toLocaleString("en-US"), pct(fullY), fm ? `${pct(fm.min)} to ${pct(fm.max)} (${S.seeds["full-ft"].n})` : "one run", pct(sd("full-ft", "audio_ood")?.mean ?? a(full, "audio_test_ood"))]] : []) },
        draw: (ctx) => lines(ctx, { series, xLog: true, xLabel: "Trainable parameters (log scale)", xFmt: (v) => (v >= 1000 ? (v / 1000).toFixed(v < 10000 ? 1 : 0) + "k" : v),
          xTicks: [...new Set(allp.map((p) => p.x))].filter((_, i) => i % 2 === 0), refs: full ? [{ y: fullY, name: "full" }] : [],
          tipFmt: (x) => { const p = allp.find((q) => q.x === x); return `rank ${p.r}, ${x.toLocaleString("en-US")} parameters`; } }) });
    }
    // 5. label budget
    {
      const rs = lr.filter((r) => r.kind === "lora" && r.config.targets === "attn_ff" && r.config.r === 8 && r.config.replay && r.config.lr === 0.005).sort((x, y) => x.config.n_audio - y.config.n_audio);
      const series = [{ name: "Audio test set", short: "audio", color: C.s1, points: rs.map((r) => ({ x: r.config.n_audio, y: a(r, "audio_test_id") })) },
        { name: "Audio, held-out phrasing", short: "held-out", color: C.s2, points: rs.map((r) => ({ x: r.config.n_audio, y: a(r, "audio_test_ood") })) }];
      figure(H.budget, { num: ++n, title: "Labelled incidents needed to add a subsystem", caption: "Rank-8 adapter trained on 50 to 800 labelled audio incidents, each mixed with as many base incidents. One run per point.", legend: series,
        table: { head: ["Labelled audio incidents", "Audio", "Audio, held-out phrasing"], rows: rs.map((r) => [r.config.n_audio, pct(a(r, "audio_test_id")), pct(a(r, "audio_test_ood"))]) },
        draw: (ctx) => lines(ctx, { series, xLog: true, xLabel: "Labelled audio incidents (log scale)" }) });
    }
    // 6. forgetting
    {
      const ids = [["lora-ff-r8", "Adapter, with replay"], ["lora-ff-r8-noreplay", "Adapter, no replay"], ["full-ft", "Full fine-tune, with replay"], ["full-ft-noreplay", "Full fine-tune, no replay"]].filter(([id]) => lr.some((r) => r.run_id === id));
      const series = ids.map(([id, name], i) => ({ name, color: [C.s1, C.s2, C.s3, C.s4][i], values: [a(runs[id], "audio_test_id"), a(runs[id], "test_id")] }));
      figure(H.forget, { num: ++n, title: "Learning audio without forgetting the rest", caption: `Exact match after adaptation, on the new subsystem and on the original three (${pct(M.base.test_id.exact_match)} before). Replay mixes base incidents into the adaptation data.`, legend: series,
        table: { head: ["Method", "Audio (new)", "Camera, codec, display (original)"], rows: series.map((s) => [s.name, pct(s.values[0]), pct(s.values[1])]) },
        draw: (ctx) => groupedBars(ctx, { groups: ["Audio (new)", "Original three subsystems"], series }) });
    }
  }
  // 7. risk-coverage
  if (S.risk_coverage) {
    const cols = { test_id: C.s1, test_final: C.s2, test_ood: C.s3, test_noisy: C.s4 };
    const series = SPLITS.filter(([sp]) => cols[sp]).map(([sp, name]) => ({ name, short: { test_id: "in-dist.", test_final: "final", test_ood: "dev A", test_noisy: "noisy" }[sp], color: cols[sp], points: S.risk_coverage[sp].map((p) => ({ x: p.coverage, y: p.accuracy, th: p.threshold })) }));
    figure(H.conf, { num: ++n, title: "Accuracy when low-confidence records are escalated", caption: "Records are ranked by the model's own confidence. Coverage is the share kept; accuracy is exact match among those. The rest would go to a larger model or a person.", legend: series,
      table: { head: ["Coverage", ...series.map((s) => s.name), "Confidence threshold (held-out, final)"], rows: series[0].points.map((p, i) => [pct(p.x, 0), ...series.map((s) => pct(s.points[i].y)), series[1].points[i].th.toFixed(3)]) },
      draw: (ctx) => lines(ctx, { series, xLabel: "Coverage: share of incidents answered locally", xFmt: (v) => pct(v, 0), xTicks: [0.2, 0.4, 0.6, 0.8, 1], markers: false, yLo: Math.max(0, Math.floor(Math.min(...series.flatMap((s) => s.points.map((p) => p.y))) * 10) / 10), tipFmt: (x) => `keep the most confident ${pct(x, 0)}` }) });
  }
  // 8. overlap scatter
  if (S.ood_templates) {
    const nm = { test_final: "Final", test_fresh: "Dev B", test_ood: "Dev A" }, col = { test_final: C.s1, test_fresh: C.s2, test_ood: C.s3 }, shp = { test_final: "circle", test_fresh: "square", test_ood: "triangle" };
    const points = S.ood_templates.map((t) => ({ x: t.overlap, y: t.evt_acc, color: col[t.set], shape: shp[t.set], tip: [`${nm[t.set]}: ${t.template.replace(/\/(ood|fresh)/, " #")}`, `event accuracy ${pct(t.evt_acc, 0)} over ${t.n} incidents`, `${pct(t.overlap, 0)} of its content words occur in training for this event`] }));
    figure(H.training, { num: ++n, title: "Held-out templates: event accuracy against shared vocabulary", caption: "One dot per held-out message template. Horizontal: share of the template's content words that appear in the training messages of the same event.",
      legend: [{ name: "Final (circle)", color: C.s1 }, { name: "Dev B (square)", color: C.s2 }, { name: "Dev A (triangle)", color: C.s3 }],
      table: { head: ["Set", "Template", "Shared vocabulary", "Event accuracy", "Incidents"], rows: S.ood_templates.map((t) => [nm[t.set], t.text, pct(t.overlap, 0), pct(t.evt_acc, 0), t.n]) },
      draw: (ctx) => scatter(ctx, { points, color: C.s1, xLabel: "Content words shared with training" }) });
  }
  // 10 (drawn last, numbered after the gate figure): Sluice against a pretrained LLM, when the notebook has been run
  const drawLLM = () => {
    const d = st.llm;
    if (!d) return;
    const sets = SPLITS.filter(([s]) => d.splits[s]), col = (k, pick) => sets.map(([s]) => pick(d.splits[s][k]));
    const series = [{ name: "Sluice", color: C.s1, values: col("sluice", (x) => x.exact[0]), lo: col("sluice", (x) => x.exact[1]), hi: col("sluice", (x) => x.exact[2]) },
      { name: "Classical baseline", color: C.s2, values: col("baseline", (x) => x.exact[0]) },
      { name: "LLM, prompted", color: C.s3, values: col("llm_prompted", (x) => x.exact) },
      { name: "LLM, fine-tuned (LoRA)", color: C.s4, values: col("llm_finetuned", (x) => x.exact), lo: col("llm_finetuned", (x) => x.exact_ci[1]), hi: col("llm_finetuned", (x) => x.exact_ci[2]) }];
    figure(H.llm, { num: ++n, title: "Exact match: Sluice and a pretrained LLM on the same incidents", caption: `${d.model}, ${(d.model_params / 1e6).toFixed(0)} M parameters. ${d.n_eval} incidents per set. Whiskers: 95% bootstrap interval.`, legend: series,
      table: { head: ["System", ...sets.map((s) => s[1])], rows: series.map((s) => [s.name, ...s.values.map((v) => pct(v))]) },
      draw: (ctx) => groupedBars(ctx, { groups: sets.map((s) => s[1]), series }) });
  };
  // 9. relevance gate
  if (S.gate?.base?.held_out?.hist_incidents) {
    const G = S.gate.base, h = G.held_out, nb = h.hist_incidents.length;
    const rows = [{ name: "Incidents, held-out wording", color: C.s1, bins: h.hist_incidents }, { name: "Other components' warnings and errors", color: C.s3, bins: h.hist_unrelated }];
    figure(H.gate, { num: ++n, title: "Relevance scores: incidents against everything else", caption: `Share of ${h.n_incidents} held-out incident lines and ${h.n_unrelated} unrelated lines per score bin. Whole-log mode keeps a record when its line scores at least ${G.threshold.toFixed(2)}.`, height: 300, legend: rows,
      table: { head: ["Score", rows[0].name, rows[1].name], rows: h.hist_incidents.map((v, i) => [`${(i / nb).toFixed(2)} to ${((i + 1) / nb).toFixed(2)}`, pct(v), pct(h.hist_unrelated[i])]) },
      draw: (ctx) => histPair(ctx, { rows, threshold: G.threshold, xLabel: "Relevance score from the probe" }) });
  }
  drawLLM();
  // 11. the cascade: accuracy against the share of incidents handed to the LLM
  const CS = runs.cascade?.metrics;
  if (CS) {
    const cols = { test_id: C.s1, test_final: C.s2, test_ood: C.s3, test_noisy: C.s4 }, short = { test_id: "in-dist.", test_final: "final", test_ood: "dev A", test_noisy: "noisy" };
    const series = SPLITS.filter(([sp]) => cols[sp] && CS.splits[sp]).map(([sp, name]) => ({ name, short: short[sp], color: cols[sp], points: CS.shares.map((x, i) => ({ x, y: CS.splits[sp].curve[i] })) }));
    figure(H.cascade, { num: ++n, title: "Accuracy against the share of incidents handed to the LLM", caption: `Incidents are handed over least confident first. Left edge: Sluice alone. Right edge: the fine-tuned LLM alone (mean of ${CS.seeds.length} training runs). ${CS.n_eval} incidents per set.`, legend: series,
      table: { head: ["Handed to the LLM", ...series.map((s) => s.name)], rows: CS.shares.map((x, i) => [pct(x, 0), ...series.map((s) => pct(s.points[i].y))]) },
      draw: (ctx) => lines(ctx, { series, xLabel: "Share of incidents handed to the LLM, least confident first", xFmt: (v) => pct(v, 0), xTicks: [0, 0.25, 0.5, 0.75, 1], markers: false, yLo: Math.max(0, Math.floor(Math.min(...series.flatMap((s) => s.points.map((p) => p.y))) * 10) / 10), tipFmt: (x) => `hand over the least confident ${pct(x, 0)}` }) });
  }
  // 12. the gate before and after it was shown real lines
  const GF = S.gate?.base?.real;
  if (GF) {
    const a = GF.generated_only, b = GF.with_real_lines, keys = ["false_alarm_rate", "false_alarm_rate_seen_components", "false_alarm_rate_unseen_components"];
    const groups = ["All unrelated components", "Components it had examples of", "Components it never saw"];
    const series = [{ name: "First gate, generated lines only", color: C.s3, values: keys.map((k) => a[k]) }, { name: "Refitted with real lines", color: C.s1, values: keys.map((k) => b[k]) }];
    const top = Math.max(0.01, Math.ceil(Math.max(...series.flatMap((s) => s.values)) * 100) / 100);
    figure(H.real, { num: ++n, title: "False alarms on later lines of the real log", caption: `Share of ${GF.n.toLocaleString("en-US")} real warning and error lines from unrelated components that each gate kept. Lower is better.`, height: 250, legend: series,
      table: { head: ["Gate", ...groups], rows: series.map((s) => [s.name, ...s.values.map((v) => pct(v))]) },
      draw: (ctx) => groupedBars(ctx, { groups, series, yHi: top, labelSeries: "all", maxBar: 34 }) });
  }
}

// ------------------------------------------------------------------ static content
const REFS = [
  ["Transformer encoder-decoder", "Vaswani et al., NeurIPS 2017", "https://arxiv.org/abs/1706.03762", "The architecture, written out by hand with pre-layer-norm blocks so the JavaScript port can mirror it."],
  ["Pointer-generator copying", "See, Liu and Manning, ACL 2017", "https://arxiv.org/abs/1704.04368", "Output distribution mixes vocabulary and input attention through a learned gate; codes and identifiers are copied, not spelled."],
  ["Subword tokenization (BPE)", "Sennrich, Haddow and Birch, ACL 2016", "https://arxiv.org/abs/1508.07909", "Merges learned inside letter and digit runs only, with whitespace moved to a feature bit so copies are exact."],
  ["Guided generation with a state machine", "Willard and Louf, 2023", "https://arxiv.org/abs/2307.09702", "Decoding masked by a finite-state view of the schema; here extended with a rule that general JSON-schema masks lack: a value must be a span of the input."],
  ["Grammar-constrained decoding for extraction", "Geng, Josifoski, Peyrard and West, EMNLP 2023", "https://arxiv.org/abs/2305.13971", "Input-dependent grammars: the allowed outputs depend on the text being read."],
  ["LoRA", "Hu et al., ICLR 2022", "https://arxiv.org/abs/2106.09685", "Low-rank updates beside frozen weights; the sweep over rank and placement is under Results, Adding audio."],
  ["Log parsing with LLMs", "Jiang et al. (LILAC), FSE 2024", "https://arxiv.org/abs/2310.01796", "Motivates the split of labour: LLM quality with a cache to keep cost down. Sluice is the cheap path; the LLM is the fallback."],
  ["In-context log parsing", "Xu et al. (DivLog), ICSE 2024", "https://arxiv.org/abs/2307.09950", "The prompt-only alternative: no training, but every line costs an LLM call."],
  ["Log benchmark practice", "Zhu et al. (Loghub), ISSRE 2023", "https://arxiv.org/abs/2008.06448", "Model for how the test sets are organised; its logs have no multimedia incidents with labelled fields, hence the synthetic corpus."],
  ["LLM cascades", "Chen, Zaharia and Zou (FrugalGPT), 2023", "https://arxiv.org/abs/2305.05176", "Answer with the small model when confident, escalate otherwise; the threshold comes from Figure 7."],
  ["Linear probes on frozen features", "Alain and Bengio, 2016", "https://arxiv.org/abs/1610.01644", "The relevance gate: one linear layer on the pooled encoder states, fitted without touching the model."],
  ["Out-of-distribution baseline", "Hendrycks and Gimpel, ICLR 2017", "https://arxiv.org/abs/1610.02136", "Thresholding the model's own confidence is the baseline the gate is compared against, by area under the ROC curve (Results, Real phone logs)."],
  ["Structure generation for extraction", "Lu et al. (UIE), ACL 2022", "https://arxiv.org/abs/2203.12277", "Extraction as text-to-structure generation rather than tagging, which lets one decoder emit enum and copied fields."],
];
const LIMITS = [
  ["The training data is generated, not real", "Training data is synthetic, and it shows on real logs. On a real phone log of over 1.5 million lines the first relevance gate wrongly kept about one unrelated error line in sixty. Refitting it with real lines brought that to about one in a hundred, nearly all of them from a component it had no examples of. Of the real failure messages from that log's multimedia components only six are of a kind Sluice has an event for, and whole-log mode found none of them (Results, Real phone logs). The event list would have to come from real logs, with a few hundred labelled real incidents to train on."],
  ["No pretrained language knowledge", "The model has no pretrained language knowledge. It recognises wording whose pieces it has seen and misreads paraphrases that share no vocabulary with training (Figure 8). Confidence catches about half of those on the final held-out set, not all. A small pretrained LLM fine-tuned on the same data gets most of them right: it is 20 to 43 points more accurate on the held-out sets and handing it the low-confidence answers recovers part of that gap (Results, Against an LLM)."],
  ["One incident at a time, short inputs", "One incident per input, ASCII text, 160 input tokens. Longer inputs are truncated, not rejected. Whole-log mode reads lines one at a time, so an incident whose evidence is spread over several lines is read without its context."],
  ["The relevance gate only knows the errors it was shown", "The relevance gate is a linear probe fitted on generated lines and about a thousand real unrelated lines from one phone's log. On held-out generated wording it lets through roughly one unrelated line in five and drops roughly one incident in seven. On the real log it still keeps about 3% of error lines from components it has no examples of, and it set aside every real failure of a known kind. Treat whole-log output as a shortlist."],
  ["A valid record is not always a correct one", "Decoding is greedy. The constraint guarantees a well-formed record, not a correct one: a wrong event type is still a valid record. A copied value is a run of the input with spaces ignored. That is what reads “4096 x 2160” as 4096x2160; it also lets the model join two neighbouring pieces that do not belong together, as in sc398paon from “sc398pa on”. In the 900 answers on the final held-out set, 27 values are joined rightly and 16 wrongly."],
  ["The LLM comparison is small", "The comparison with a pretrained language model is one small model with no hyperparameter search, on 300 incidents per test set. It was fine-tuned once and then three more times with other seeds, and the runs differ by several points on the held-out sets. That model decodes without a schema constraint. The cascade is worked out from the two models' stored answers: they were not run together as one service, and the hosted API does not call an LLM."],
  ["The real-log labels are one reading", "The labels for the real log's multimedia messages are one reading of each message, a first pass made with an AI assistant and not checked by a domain expert, on one log from one phone. The counts built on them, how many messages are failures and how many are of a known kind, are estimates."],
  ["Most experiments were run once", "The base model was trained once. Adapters at ranks 4, 8 and 16 and full fine-tuning were repeated with three seeds (Figure 4); every other sweep point is a single run, and differences of a point or two between neighbouring settings are within noise."],
  ["The intervals cover test sampling only", "The intervals in the accuracy table cover the sampling of test incidents only. They say nothing about how a retrained model would differ."],
];
const CODE = {
  REST: () => `# the API is one process: numpy + FastAPI, no PyTorch
uvicorn sluice.api:app --port 7860

curl -s ${CFG.api ? API : "http://localhost:7860"}/extract -H 'content-type: application/json' -d '{
  "text": "<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110"
}'
# {"record": {"sub":"camera","sev":"error","comp":"exynos-is","evt":"sensor_i2c_fail",
#             "code":"-110","dev":"imx766"},
#  "confidence": 0.99, "relevance": 0.99, "field_confidence": {...}, "problems": [], "latency_ms": 12.4}

POST /extract/batch   up to 256 texts
POST /mine            a whole log: every warning-or-worse line, with record, relevance and verdict
POST /feedback        store a confirmed or corrected record as labelled data (validated against schema and text)
GET  /live/stats      what the live database holds: request counts, timing, frequent events, corrections
POST /sql             read-only SELECT over the evaluation database
GET  /schema          fields and allowed values
GET  /docs            OpenAPI reference

# the live database: PostgreSQL when DATABASE_URL is set, otherwise a local SQLite file
DATABASE_URL=postgresql://user:pass@host/db uvicorn sluice.api:app`,
  "Command line": () => `# mine a log file; incidents go to a CSV
python -m sluice.cli mine device.log --csv incidents.csv
# 48213 lines, 912 at warning level or worse, 37 incidents

python -m sluice.cli extract "E/CCodec( 912): hevc decoder init failed rc=-12 (3840x2160)"
python -m sluice.cli extract --file incidents.txt --adapter audio
python -m sluice.cli db "SELECT * FROM run_split_metrics WHERE run_id = 'base'"

# corrections people saved on the site become a new split of the training database
python -m sluice.cli feedback export > corrections.jsonl
python -m sluice.cli feedback pull`,
  Python: () => `from sluice.service import get_extractor

ex = get_extractor()                       # loads the exported int8 model once; numpy only
out = ex.extract(["E/CCodec( 912): hevc decoder init failed rc=-12 (3840x2160)"])
out[0]["record"]      # {'sub': 'codec', 'sev': 'error', 'comp': 'CCodec', 'evt': 'decoder_init_fail', ...}
out[0]["relevance"]   # probe score: is this an incident the model knows?

ex.extract(texts, adapter="audio")         # same base weights + LoRA adapter
ex.extract(texts, constrained=False)       # raw model, for studying failures
ex.mine(open("device.log").read())         # whole-log mode`,
  "MCP server": () => `# sluice/mcp_server.py exposes five tools over the Model Context Protocol:
#   extract_incident, extract_incidents, mine_log, get_schema, query_eval_db

python -m sluice.mcp_server                # stdio transport

# client configuration (desktop assistants, IDE agents, any MCP client)
{
  "mcpServers": {
    "sluice": { "command": "python", "args": ["-m", "sluice.mcp_server"] }
  }
}`,
  LangChain: () => `from langgraph.prebuilt import create_react_agent
from sluice.langchain_tool import sluice_tool, openai_function_schema

agent = create_react_agent(llm, [sluice_tool()])
agent.invoke({"messages": [("user", "Triage these three log excerpts: ...")]})

openai_function_schema()                   # the same tool as raw JSON schema`,
  "LLM cascade": () => `from sluice.llm import Cascade
from sluice.service import get_extractor

# answer locally when confident, escalate otherwise (any OpenAI-compatible endpoint)
cascade = Cascade(get_extractor(), threshold=0.5)
cascade.extract(text)   # {"record": ..., "route": "local" | "llm", ...}`,
  Reproduce: () => `pip install -r requirements.txt
./scripts/run_experiments.sh     # data, training, ablation, sweep, gate, export: about 2 hours on 2 CPU cores
pytest                           # tokenizer, schema, constraint, model, runtimes, API, live database, MCP, cascade
node tests/js_parity.mjs         # the JavaScript runtime emits the same tokens as PyTorch`,
};

function renderStatic() {
  const rt = $("reftbl").tBodies[0];
  for (const [idea, src, url, use] of REFS) {
    const tr = rt.insertRow();
    tr.insertCell().textContent = idea;
    const a = el("a", "", src); a.href = url; a.rel = "noopener";
    tr.insertCell().append(a);
    tr.insertCell().textContent = use;
  }
  for (const [title, detail] of LIMITS) {
    const d = el("details", "lim"), body = el("p", "", detail);
    d.append(el("summary", "", title), body);
    $("limlist").append(d);
  }
  const rv = $("revtbl").tBodies[0];
  for (const [r, c] of [["F (this site)", "The site rearranged for a live demonstration: results as stories with one chart each, a diagram of the model that can be clicked through, guided examples with the copied values linked to their fields, and questions for the database. No model, data or measurement changed. Three statements were corrected: the relevance gate reads the encoder's output and decides whether a record is reported, it does not stop the extractor; whole-log mode examines only lines at warning level or worse; and a copied value is a run of the input with spaces ignored, so pieces can be joined across a space."],
    ["E", "The relevance gate refitted with real lines from a phone log, and its false alarms measured before and after on later lines of the same log. That log's own multimedia messages labelled by reading and whole-log mode scored on them: it finds none of the real failures of a known kind. The LLM fine-tuned three more times, and a cascade of the two models worked out from their answers. New start page, tour and plain-word explanations. Sluice's extraction model and its test scores are unchanged; the whole-log figures moved slightly with the new gate."],
    ["D", "Whole-log mode run on a real Android log from the Loghub collection, where it raises false alarms. A pretrained language model, prompted and then fine-tuned with LoRA, measured on the same incidents: fine-tuned, it is more accurate than Sluice on held-out phrasing. Sluice's own model and scores unchanged."],
    ["C", "The site became the front end of the API: extraction, log mining and SQL run on the server when it is up, with the in-tab model as the fallback and for the token view. A live database (PostgreSQL in the hosted set-up) logs requests and stores records people confirm or fix. New layout in tabs with light and dark themes. Model and scores unchanged."],
    ["B", "Whole-log mode with a relevance gate. Copy-head ablation run. Three seeds for the main fine-tuning settings, bootstrap intervals and a paired test against the baseline. The API now runs on a NumPy runtime with the same int8 weights as this page. The base model and its test scores are unchanged from revision A."],
    ["A", "Third training iteration: sampled component and device names. Final held-out set added and scored once."], ["Pre-release 2", "Fragment-composed training data, variable context length, token dropout. Kept in the runs table as base-iter2."], ["Pre-release 1", "Template-only training data. Kept in the runs table as base-iter1; the story is under Results, Accuracy."]]) {
    const tr = rv.insertRow(); tr.insertCell().textContent = r; tr.insertCell().textContent = c;
  }
  const tabs = $("tabs");
  Object.keys(CODE).forEach((name, i) => {
    const b = el("button", "", name);
    b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", String(i === 0));
    b.addEventListener("click", () => { tabs.querySelectorAll("button").forEach((x) => x.setAttribute("aria-selected", String(x === b))); $("tabcode").textContent = CODE[name](); });
    tabs.append(b);
  });
  $("tabcode").textContent = CODE.REST();
  // header and footer links from config.js
  const link = (txt, href) => { const a = el("a", "", txt); a.href = href; a.rel = "noopener"; return a; };
  if (CFG.repo) { const g = link("GitHub", CFG.repo); g.className = "src"; $("mast-links").append(g); $("foot-links").append(link("Source", CFG.repo), link("How it was built", CFG.repo.replace(/\/+$/, "") + "/blob/main/docs/DESIGN.md")); }
  if (CFG.author) $("foot-by").textContent = `Sluice, designed and built by ${CFG.author}.`;
  $("lim-lead").textContent = `What Sluice cannot do: ${LIMITS.length} limits, each with its numbers. Open one.`;
  renderDiagram({ names: Object.fromEntries(Object.entries(INFO).map(([k, v]) => [k, v[0]])) });
}

// ------------------------------------------------------------------ evaluation database (sql.js)
// Questions a visitor can ask with one click.  Each has its SQL, a chart of the answer where one helps, and a sentence that
// is written from the rows the query returns, so the reading can never drift from the data.
const SPLIT_NAME = { test_id: "familiar wording", test_final: "new wording (final)", test_fresh: "new wording (dev B)", test_ood: "new wording (dev A)", test_noisy: "noisy input" };
const sname = (s) => SPLIT_NAME[s] || s;
const ASK = [
  { q: "Familiar wording against new wording", hint: "the same model on five test sets",
    sql: "SELECT split, n, exact_match\nFROM run_split_metrics\nWHERE run_id = 'base' AND split LIKE 'test%'\nORDER BY exact_match DESC;",
    chart: { title: "Records with every field right, by test set", rows: (r) => r.map((x) => ({ label: sname(x[0]), sub: x[0], value: x[2] })) },
    say: (r) => { const f = r.find((x) => x[0] === "test_final"); return `Sluice gets ${pct(r[0][2])} of records fully right on ${sname(r[0][0])}` + (f ? ` and ${pct(f[2])} on the final set of wording it had never seen.` : "."); } },
  { q: "Sluice against the baseline", hint: "paired on every test set",
    sql: "SELECT split,\n       MAX(CASE WHEN run_id = 'base' THEN exact_match END) AS sluice,\n       MAX(CASE WHEN run_id = 'baseline' THEN exact_match END) AS baseline\nFROM run_split_metrics\nWHERE split LIKE 'test%'\nGROUP BY split ORDER BY sluice DESC;",
    chart: { title: "Records with every field right: Sluice (green) and the rule-based baseline (blue)", rows: (r) => r.flatMap((x) => [{ label: sname(x[0]), sub: "Sluice", value: x[1] }, { label: "", sub: "baseline", value: x[2], color: "var(--s2)" }]) },
    say: (r) => { const ahead = r.filter((x) => x[1] > x[2]).length, f = r.find((x) => x[0] === "test_final"); return `Sluice is ahead of the rule-based baseline on ${ahead} of the ${r.length} test sets` + (f ? `. On the final held-out set it is ${pct(f[1])} against ${pct(f[2])}.` : "."); } },
  { q: "Which fields are most often wrong?", hint: "field by field, on new wording",
    sql: "SELECT field, tp, fp, fn, precision, recall, f1\nFROM field_f1\nWHERE run_id = 'base' AND split = 'test_final'\nORDER BY f1;",
    chart: { title: "Score per field on the final held-out set (F1; higher is better)", rows: (r) => r.map((x) => ({ label: FIELD_NAMES[x[0]] || x[0], sub: x[0], value: x[6] })) },
    say: (r) => `${FIELD_NAMES[r[0][0]] || r[0][0]} is the weakest field at ${pct(r[0][6])}, and ${(FIELD_NAMES[r[r.length - 1][0]] || r[r.length - 1][0]).toLowerCase()} the strongest at ${pct(r[r.length - 1][6])}.` },
  { q: "Which incident types are most common?", hint: "and how often each is read right",
    sql: "SELECT s.event, COUNT(*) AS incidents, ROUND(AVG(p.exact), 3) AS exact_match\nFROM predictions p JOIN samples s ON s.id = p.sample_id\nWHERE p.run_id = 'base' AND s.split = 'test_final'\nGROUP BY s.event ORDER BY incidents DESC, s.event LIMIT 12;",
    chart: { title: "Incidents per type in the final held-out set, twelve most common", fmt: (v) => String(v), rows: (r) => r.map((x) => ({ label: x[0], sub: `${pct(x[2], 0)} read fully right`, value: x[1] })) },
    say: (r) => { const worst = r.reduce((a, b) => (b[2] < a[2] ? b : a)); return `The most common type is ${r[0][0]}, with ${r[0][1]} incidents. The data is generated, so the types are close to balanced; of these twelve, ${worst[0]} is read right least often (${pct(worst[2], 0)}).`; } },
  { q: "Show me wrong predictions", hint: "the ones it was most sure about",
    sql: "SELECT ROUND(p.conf, 3) AS conf, s.split, s.text, s.label, p.pred\nFROM predictions p JOIN samples s ON s.id = p.sample_id\nWHERE p.run_id = 'base' AND p.exact = 0 AND s.split LIKE 'test%'\nORDER BY p.conf DESC LIMIT 20;",
    say: (r) => `The ${r.length} wrong answers the model was most sure about. The first has a confidence of ${Number(r[0][0]).toFixed(2)}: being sure is not the same as being right. Compare the label and pred columns.` },
];
const QUERIES = [
  ["Exact match by run and test set", "SELECT run_id, split, n, exact_match, valid_rate, hallucination_rate\nFROM run_split_metrics\nWHERE split LIKE 'test%'\nORDER BY split, exact_match DESC;"],
  ["Hardest event types", "SELECT s.event, COUNT(*) AS n, ROUND(AVG(p.exact), 3) AS exact_match\nFROM predictions p JOIN samples s ON s.id = p.sample_id\nWHERE p.run_id = 'base' AND s.split = 'test_final'\nGROUP BY s.event ORDER BY exact_match LIMIT 12;"],
  ["What the constraint prevents", "SELECT s.split,\n       SUM(u.hallucinated) AS hallucinated_without,\n       SUM(1 - u.valid)    AS invalid_without,\n       SUM(c.hallucinated) AS hallucinated_with,\n       SUM(1 - c.valid)    AS invalid_with\nFROM predictions u\nJOIN predictions c ON c.sample_id = u.sample_id AND c.run_id = 'base'\nJOIN samples s ON s.id = u.sample_id\nWHERE u.run_id = 'base-unconstrained'\nGROUP BY s.split;"],
  ["Fine-tuning sweep", "SELECT run_id,\n       json_extract(config, '$.targets') AS targets,\n       json_extract(config, '$.r') AS rank,\n       json_extract(config, '$.lr') AS lr,\n       json_extract(config, '$.n_audio') AS n_audio,\n       json_extract(config, '$.trainable_params') AS trainable,\n       json_extract(metrics, '$.audio_test_id.exact') AS audio,\n       json_extract(metrics, '$.audio_test_ood.exact') AS audio_held_out,\n       json_extract(metrics, '$.test_id.exact') AS original\nFROM runs WHERE kind IN ('lora', 'full_ft')\nORDER BY trainable, run_id;"],
  ["Copy head, with and without", "SELECT split,\n       MAX(CASE WHEN run_id = 'base' THEN exact_match END) AS copy_head,\n       MAX(CASE WHEN run_id = 'nocopy' THEN exact_match END) AS no_copy_head,\n       MAX(CASE WHEN run_id = 'base-unconstrained' THEN hallucination_rate END) AS invented_copy_head_unconstrained,\n       MAX(CASE WHEN run_id = 'nocopy-unconstrained' THEN hallucination_rate END) AS invented_no_copy_unconstrained\nFROM run_split_metrics WHERE split LIKE 'test%' GROUP BY split;"],
  ["Spread over seeds", "SELECT REPLACE(REPLACE(run_id, '-s1', ''), '-s2', '') AS configuration, COUNT(*) AS runs,\n       ROUND(AVG(json_extract(metrics, '$.audio_test_id.exact')), 4) AS audio_mean,\n       MIN(json_extract(metrics, '$.audio_test_id.exact')) AS audio_min,\n       MAX(json_extract(metrics, '$.audio_test_id.exact')) AS audio_max,\n       ROUND(AVG(json_extract(metrics, '$.test_id.exact')), 4) AS original_mean\nFROM runs WHERE kind IN ('lora', 'full_ft')\nGROUP BY 1 HAVING COUNT(*) > 1 ORDER BY audio_mean;"],
  ["Relevance gate and whole-log scores", "SELECT 'probe AUROC, held-out' AS measure, json_extract(metrics, '$.base.held_out.probe_auroc') AS value FROM runs WHERE run_id = 'gate'\nUNION ALL SELECT 'decoder-confidence AUROC, held-out', json_extract(metrics, '$.base.held_out.confidence_auroc') FROM runs WHERE run_id = 'gate'\nUNION ALL SELECT 'incidents kept, held-out', json_extract(metrics, '$.base.held_out.incidents_kept') FROM runs WHERE run_id = 'gate'\nUNION ALL SELECT 'unrelated lines rejected, held-out', json_extract(metrics, '$.base.held_out.unrelated_rejected') FROM runs WHERE run_id = 'gate'\nUNION ALL SELECT 'whole log: precision', json_extract(metrics, '$.precision') FROM runs WHERE run_id = 'mine'\nUNION ALL SELECT 'whole log: recall', json_extract(metrics, '$.recall') FROM runs WHERE run_id = 'mine'\nUNION ALL SELECT 'whole log: found and exactly right', json_extract(metrics, '$.end_to_end') FROM runs WHERE run_id = 'mine';"],
  ["Dataset composition", "SELECT split, COUNT(*) AS rows_here, ROUND(AVG(n_tokens), 1) AS avg_tokens,\n       ROUND(AVG(distractors), 2) AS avg_distractor_lines, SUM(is_ood) AS held_out_templates\nFROM samples GROUP BY split;"],
  ["Tables and views", "SELECT type, name FROM sqlite_master\nWHERE type IN ('table', 'view') ORDER BY type, name;"],
];

function loadScript(src) {
  return new Promise((ok, bad) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => bad(new Error("could not load " + src)); document.head.append(s); });
}

async function openDb() {
  if (st.db) return st.db;
  const say = (t) => ($("dbstatus").textContent = t);
  say("Starting SQLite…");
  if (!window.initSqlJs) await loadScript("vendor/sql-asm.js");
  const SQL = await window.initSqlJs();
  const db = new SQL.Database();
  db.run((await J("data/schema.json")).sql);
  say("Loading rows…");
  const [samples, runs, preds, tlog] = await Promise.all([J("data/samples.json"), J("data/runs.json"), J("data/predictions.json"), J("data/train_log.json")]);
  // rows: array of objects, or a compact table whose first element is the list of column names
  const fill = (table, cols, rows) => {
    const s = db.prepare(`INSERT INTO ${table}(${cols.join(",")}) VALUES (${cols.map(() => "?").join(",")})`);
    if (Array.isArray(rows[0])) { const at = cols.map((c) => rows[0].indexOf(c)); for (let i = 1; i < rows.length; i++) s.run(at.map((j) => rows[i][j])); }
    else for (const r of rows) s.run(cols.map((c) => (r[c] === undefined ? null : r[c])));
    s.free();
  };
  db.run("BEGIN");
  fill("samples", ["id", "split", "subsystem", "event", "format", "template", "is_ood", "is_noisy", "distractors", "n_tokens", "text", "label", "dataset_version"], samples);
  fill("runs", ["run_id", "kind", "created_at", "config", "metrics", "notes"], runs);
  fill("predictions", ["run_id", "sample_id", "pred", "exact", "valid", "hallucinated", "conf"], preds);
  fill("train_log", ["run_id", "step", "loss", "val_exact", "elapsed_s"], tlog);
  db.run("COMMIT");
  st.db = db;
  $("db-counts").textContent = `${(samples.length - 1).toLocaleString("en-US")} labelled incidents (every test set, plus a sample of the training set), ${runs.length} runs and ${(preds.length - 1).toLocaleString("en-US")} per-sample predictions`;
  return db;
}

// ask: the prepared question this SQL belongs to, or null for SQL the visitor wrote
async function runSql(sql, ask = null) {
  const out = $("dbout"), say = (t) => ($("dbstatus").textContent = t), ans = $("answer");
  st.ask = ask ? { sql, ask } : null;
  try {
    if (!/^\s*(select|with)\b/i.test(sql)) throw new Error("Only SELECT statements run here.");
    const remote = st.apiUp && $("db-where").value === "server", t0 = performance.now();
    let columns, values;
    if (remote) { say("Asking the API server…"); const r = await post("/sql", { sql: sql.trim().replace(/;\s*$/, "") }); columns = r.columns; values = r.rows; }
    else { const db = await openDb(), res = db.exec(sql); if (res.length) ({ columns, values } = res[res.length - 1]); }
    out.replaceChildren();
    ans.hidden = true;
    if (!columns || !values.length) { say("Query ran; it returned no rows."); return; }
    if (ask) {
      ans.hidden = false;
      $("ans-say").textContent = ask.say(values, columns);
      $("ans-chartbox").hidden = !ask.chart;
      if (ask.chart) { const rows = ask.chart.rows(values); $("ans-chart-t").textContent = ask.chart.title; hbars($("ans-chart"), rows, { max: ask.chart.fmt ? Math.max(...rows.map((r) => r.value)) : 1, fmt: ask.chart.fmt || ((v) => pct(v)) }); }
    }
    const t = el("table"), hr = t.createTHead().insertRow();
    for (const c of columns) hr.append(el("th", "", c));
    const tb = t.createTBody();
    for (const r of values.slice(0, 200)) { const tr = tb.insertRow(); for (const v of r) tr.insertCell().textContent = v === null ? "" : String(v); }
    out.append(t);
    say(`${values.length} row${values.length === 1 ? "" : "s"}${values.length > 200 ? ", first 200 shown" : ""} in ${(performance.now() - t0).toFixed(0)} ms` + (remote ? ", from the full database on the API server (the server returns at most 200 rows)." : ", from the copy of the database in this tab."));
  } catch (e) {
    out.replaceChildren(); ans.hidden = true;
    say(`Query failed: ${e.message}`);
  }
}
// Run what is in the SQL box; it still counts as the prepared question if the visitor has not changed it.
const runBox = () => { const sql = $("sql").value; return runSql(sql, st.ask && st.ask.sql.trim() === sql.trim() ? st.ask.ask : null); };

function setupDb() {
  const host = $("queries"), more = $("more-queries"), press = (b) => document.querySelectorAll("#queries button, #more-queries button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  ASK.forEach((a, i) => {
    const b = el("button");
    b.type = "button"; b.setAttribute("aria-pressed", String(i === 0));
    b.append(el("b", "", a.q), el("span", "", a.hint));
    b.addEventListener("click", () => { press(b); $("sql").value = a.sql; runSql(a.sql, a); });
    host.append(b);
  });
  for (const [name, sql] of QUERIES) {
    const b = el("button", "", name);
    b.type = "button"; b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => { press(b); $("sql").value = sql; $("sqlbox").open = true; runSql(sql); });
    more.append(b);
  }
  $("sql").value = ASK[0].sql; st.ask = { sql: ASK[0].sql, ask: ASK[0] };
  $("runsql").addEventListener("click", runBox);
  $("sql").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") runBox(); });
}
// The first question is asked when the Data tab is first opened.
function firstQuery() { if (!st.dbRan) { st.dbRan = true; runBox(); } }

// ------------------------------------------------------------------ the backend: status, and what it switches on
function apiState(s, label, note) {
  $("api").dataset.s = s; $("api-state").textContent = label; $("api-note").textContent = note;
  $("apipill").dataset.s = s;
  $("apipill-t").textContent = { up: "API online", wake: "API waking", down: "API offline", none: "No API" }[s];
  const sel = $("run-where");
  sel.disabled = s !== "up";
  if (s !== "up") sel.value = "browser";
  $("api-run").disabled = s !== "up";
  privacyNote();
  renderApiExample();
}

// The API page's one example: the request for whatever is in the Try it box, and the answer.  Until the button is pressed
// the answer shown is the one the same model gives in this tab, laid out as the API lays it out, and labelled as such.
function renderApiExample() {
  const L = st.last;
  if (!L || !$("api-req")) return;
  const body = { text: L.text, adapter: L.adapter, constrained: L.constrained }, base = API || "http://localhost:7860";
  $("api-req").textContent = `POST ${base}/extract\ncontent-type: application/json\n\n${JSON.stringify(body, null, 1)}`;
  if (st.apiAnswer && st.apiAnswer.text === L.text && st.apiAnswer.adapter === L.adapter && st.apiAnswer.constrained === L.constrained) return;
  st.apiAnswer = null;
  const r = L.res, round = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, +v.toFixed(3)]));
  $("api-res-t").textContent = "as computed by the same model in this tab";
  $("api-out").textContent = compactJson({ record: r.record, confidence: +r.conf.toFixed(3), relevance: r.relevance == null ? null : +r.relevance.toFixed(3), field_confidence: round(r.fieldConf), problems: r.problems, latency_ms: +r.ms.total.toFixed(1) });
  $("api-run-note").textContent = st.apiUp ? "Press the button to get the real answer from the server." : API ? "The API is not answering yet, so the button is off. The response shown comes from the same model in this tab." : "This copy of the site has no API configured. The response shown comes from the same model in this tab.";
}

// One top-level key per line, so the whole answer fits on screen.
const inlineJson = (v) => (Array.isArray(v) ? `[${v.map(inlineJson).join(", ")}]` : v && typeof v === "object" ? `{${Object.entries(v).map(([k, x]) => `${JSON.stringify(k)}: ${inlineJson(x)}`).join(", ")}}` : JSON.stringify(v));
const compactJson = (o) => "{\n" + Object.entries(o).map(([k, v]) => `  ${JSON.stringify(k)}: ${inlineJson(v)}`).join(",\n") + "\n}";

async function sendToApi() {
  const L = st.last;
  if (!L || !st.apiUp) return;
  const out = $("api-out"), body = { text: L.text, adapter: L.adapter, constrained: L.constrained };
  $("api-res-t").textContent = "waiting for the API";
  try {
    const t0 = performance.now(), r = await post("/extract", body), ms = performance.now() - t0, same = JSON.stringify(r.record) === JSON.stringify(L.res.record);
    st.apiAnswer = body;
    out.textContent = compactJson(r);
    $("api-res-t").textContent = `from the API server, ${ms.toFixed(0)} ms round trip`;
    $("api-run-note").textContent = `${r.latency_ms} ms of that was the model. ` + (same ? "The record is the same as the one computed in this tab." : `It differs from this tab's record: ${JSON.stringify(L.res.record)}`);
    st.liveAt = 0;
  } catch (e) { $("api-res-t").textContent = "the call failed"; $("api-run-note").textContent = `The API call failed: ${e.message}`; }
}

async function setupApi() {
  if (!API) { apiState("none", "No API configured", "This copy of the site has no backend address in config.js, so everything runs in the tab: the model, and a copy of the evaluation database. Corrections and the live database need the API."); liveOff("This copy of the site is not connected to an API, so there is no live database to show."); return; }
  const ping = async () => { const c = new AbortController(), t = setTimeout(() => c.abort(), 9000); try { const r = await fetch(API + "/health", { signal: c.signal }); return r.ok ? await r.json() : null; } catch { return null; } finally { clearTimeout(t); } };
  let info = null;
  if (!CFG.api) {  // opened on localhost without config: there is an API only if uvicorn is what serves this page
    info = await ping();
    if (info?.status !== "ok") { apiState("none", "No API here", "This page is being served as plain files. Start it with “python -m sluice.cli serve” to get the API at the same address, or set one in config.js."); liveOff("No API at this address, so there is no live database to show."); return; }
  } else {
    apiState("wake", "Waking the API", `${API} runs on a free plan that sleeps when idle; the first request can take about a minute. Until it answers, the model in this tab does the work.`);
    liveOff("The API is waking up (about a minute on the free plan). This view fills in when it answers.");
    for (let i = 0; i < 20 && !(info = await ping()); i++) await new Promise((r) => setTimeout(r, 4000));
    if (info?.status !== "ok") { apiState("down", "API not answering", `${API} did not answer within two minutes. The model in this tab keeps working; corrections and the live database are unavailable.`); liveOff("The API did not answer, so the live database cannot be shown right now."); return; }
  }
  st.apiUp = true;
  const ldb = info.live_database;
  apiState("up", "API online", `${API} answers: version ${info.version}, ${info.parameters.toLocaleString("en-US")} parameters, runtime ${info.runtime}` + (info.adapters?.length ? `, adapters: ${info.adapters.join(", ")}` : "") +
    (ldb ? `. Live database: ${ldb.kind === "postgresql" ? "PostgreSQL" : "SQLite on the instance's own disk"}.` : "."));
  // Switch to the server only if the visitor has not typed text of their own while it was waking: nothing they
  // entered under "this tab only" is sent without them choosing the server themselves.
  const untouched = isExampleText($("log").value);
  if (untouched) $("run-where").value = "server";
  privacyNote();
  $("api-docs").hidden = false; $("api-docs").href = API + "/docs";
  $("db-where").hidden = false; $("db-where").value = "server";
  $("api-run").disabled = false;
  renderApiExample();
  if (st.last && untouched && !$("pane-one").hidden) run();   // the example on screen now goes through the server
  if (st.route?.view === "data") { if (st.route.sub === "live") loadLive(); else if (st.dbRan) runBox(); }
}

// ------------------------------------------------------------------ live database view
function liveOff(text) { $("live-on").hidden = true; $("live-off").hidden = false; $("live-off-t").textContent = text; }

function barList(host, rows, empty) {
  host.replaceChildren();
  if (!rows.length) { host.append(el("p", "none", empty)); return; }
  const top = Math.max(...rows.map((r) => r.n));
  for (const r of rows) {
    const row = el("div", "row"), bar = el("i");
    bar.style.width = `${Math.max(2, (100 * r.n) / top)}%`;
    const track = el("span"); track.append(bar);
    row.append(el("span", "", r.label), track, el("span", "", String(r.n)));
    host.append(row);
  }
}

async function loadLive(force = false) {
  if (!st.apiUp) return;
  if (!force && st.liveAt && Date.now() - st.liveAt < 15000) return;
  let d;
  try { d = await (await fetch(API + "/live/stats")).json(); } catch { d = null; }
  if (!d || !d.available) { liveOff("The API is up, but its live database is not reachable right now. Extraction is unaffected."); return; }
  st.liveAt = Date.now();
  $("live-off").hidden = true; $("live-on").hidden = false;
  const q = d.requests, c = d.corrections, n = (v) => v.toLocaleString("en-US");
  $("lv-total").textContent = n(q.total); $("lv-day").textContent = n(q.last_24h); $("lv-lines").textContent = n(q.lines_mined);
  $("lv-lat").textContent = q.extract_latency_ms ? `${q.extract_latency_ms.p50.toFixed(1)} ms` : "–";
  $("lv-corr").textContent = n(c.total);
  barList($("lv-events"), q.by_event.map((e) => ({ label: e.evt, n: e.n })), "No single-incident requests logged yet.");
  barList($("lv-fields"), c.by_field.map((f) => ({ label: f.field, n: f.n })), c.total ? `All ${c.confirmed} saved records were confirmed as right; none needed a fix.` : "Nobody has saved a record yet. Use “Is this record right?” on the Try it tab.");
  const tb = $("lv-recent").tBodies[0];
  tb.replaceChildren();
  for (const r of d.recent) {
    const tr = tb.insertRow(), td = (t, cls) => { const x = tr.insertCell(); if (cls) x.className = cls; x.textContent = t ?? ""; };
    td(r.ts.replace("T", " ").replace("Z", "")); td("/" + (r.endpoint === "batch" ? "extract/batch" : r.endpoint)); td(r.adapter || "base");
    td(r.evt || (r.endpoint === "mine" ? `${r.n_incidents} incidents` : "")); td(n(r.n_items), "r");
    td(r.confidence == null ? "" : pct(r.confidence, 0), "r"); td(r.relevance == null ? "" : r.relevance.toFixed(2), "r"); td(`${r.latency_ms.toFixed(1)} ms`, "r");
  }
  if (!d.recent.length) { const tr = tb.insertRow(), x = tr.insertCell(); x.colSpan = 8; x.textContent = "No requests logged yet."; }
  $("lv-note").textContent = (d.persistent ? "Stored in PostgreSQL; it survives restarts of the API." : "Stored in a SQLite file on the API instance. On a free host that disk is wiped when the service restarts, so these counts start again; set DATABASE_URL to a PostgreSQL database to keep them.") +
    (q.since ? ` Logging since ${q.since.slice(0, 10)}.` : "") + ` The log keeps the newest 20,000 requests; ${n(c.confirmed)} saved records were confirmations and ${n(c.corrected)} were fixes.`;
}

// ------------------------------------------------------------------ tabs, theme, figure links
const FIELD_NAMES = { sub: "Subsystem", sev: "Severity", comp: "Component", evt: "Event", code: "Error code", dev: "Device", codec: "Codec", res: "Resolution", fps: "Frame rate", ms: "Duration, ms", n: "Count" };
const VIEWS = { home: [], try: [], results: ["accuracy", "real", "llm", "size", "audio", "limits"], how: ["glossary", "references", "stack", "history"], data: ["evaluation", "live"], api: [] };
// Results and How it works open on an overview; a sub-route there is one story, or one section to open and scroll to.
const OVERVIEW = new Set(["results", "how"]);
const STORY_NAMES = { accuracy: "Accuracy", real: "Real phone logs", llm: "Against an LLM", size: "Size and speed", audio: "Adding audio", limits: "Limits" };
const LEGACY = { board: "try", features: "home", fields: "how", specs: "results/size", figures: "results", detail: "how", database: "data", integration: "api", prior: "how/references", limits: "results/limits",
  about: "how", "about/overview": "home", "about/prior": "how/references", "about/limits": "results/limits", "about/glossary": "how/glossary", "how/architecture": "how", "how/fields": "how",
  "results/training": "results/accuracy", "results/finetune": "results/audio", "results/confidence": "results/real", "results/cascade": "results/llm" };

function route() {
  let h = location.hash.replace(/^#\/?/, "");
  if (LEGACY[h]) h = LEGACY[h];
  let [view, sub] = h.split("/");
  if (!VIEWS[view]) view = "home";
  if (!VIEWS[view].includes(sub)) sub = OVERVIEW.has(view) ? null : VIEWS[view][0] || null;
  const changed = st.route?.view !== view || (view === "results" && st.route?.sub !== sub);
  st.route = { view, sub };
  for (const v of document.querySelectorAll(".view")) {
    const on = v.dataset.view === view;
    v.hidden = !on;
    if (!on) continue;
    v.querySelectorAll(".pane").forEach((p) => (p.hidden = p.dataset.pane !== sub));
    v.querySelectorAll(".sub a").forEach((a) => a.setAttribute("aria-current", String(a.dataset.sub === sub)));
    const subRow = v.querySelector(".sub"), openTab = subRow && sub && subRow.querySelector(`a[data-sub="${sub}"]`);   // on a narrow screen the row of sub-tabs scrolls sideways: keep the open one in view
    if (openTab && subRow.scrollWidth > subRow.clientWidth) subRow.scrollLeft = Math.max(0, openTab.offsetLeft - subRow.offsetLeft - 16);
  }
  $("v-results").classList.toggle("open", view === "results" && !!sub);
  document.querySelectorAll("#nav a").forEach((a) => { if (a.dataset.view === view) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  document.title = { home: "Sluice: structured incident records from raw multimedia logs", try: "Try it · Sluice", results: (sub ? STORY_NAMES[sub] + " · " : "") + "Results · Sluice", how: "How it works · Sluice", data: "Data · Sluice", api: "API · Sluice" }[view];
  if (view === "data") { if (sub === "live") loadLive(); else firstQuery(); }
  if (view === "api") renderApiExample();
  const section = view === "how" && sub ? $("how-" + sub) : null;
  if (st.pendingFig) {
    const f = $("fig-" + st.pendingFig); st.pendingFig = null;
    if (f) {
      for (let d = f.closest("details"); d; d = d.parentElement?.closest("details")) d.open = true;   // figures live inside expanders
      const show = () => f.scrollIntoView({ block: "center" });
      setTimeout(() => { show(); f.classList.add("flash"); setTimeout(() => f.classList.remove("flash"), 1600); }, 160);   // after the charts above it have redrawn at their real width
      setTimeout(() => { const r = f.getBoundingClientRect(); if (r.top < 0 || r.top > innerHeight - 80) show(); }, 600);     // and once more if the page was still settling
    }
  } else if (section) { section.open = true; requestAnimationFrame(() => section.scrollIntoView({ block: "start" })); }
  else if (changed) scrollTo(0, 0);
  guideRoute(view, view === "how" ? null : sub);
}

// "Figure 8" anywhere in the prose becomes a link to that figure, whichever story it lives in.
function linkFigures() {
  const where = (n) => { const f = $("fig-" + n); return f ? FIG_HOSTS[f.parentElement.id.replace("figs-", "")] : null; };
  const walker = document.createTreeWalker($("main"), NodeFilter.SHOW_TEXT, { acceptNode: (t) => (/Figure \d/.test(t.data) && !t.parentElement.closest("figure, a, pre, textarea, script") ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT) });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const t of nodes) {
    const frag = document.createDocumentFragment();
    t.data.split(/(Figure \d+)/).forEach((part) => {
      const m = part.match(/^Figure (\d+)$/), g = m && where(m[1]);
      if (!g) { frag.append(part); return; }
      const a = el("a", "", part); a.href = `#/results/${g}`;
      a.addEventListener("click", () => { st.pendingFig = m[1]; if (location.hash === a.getAttribute("href")) route(); });
      frag.append(a);
    });
    t.replaceWith(frag);
  }
}

function setupShell() {
  addEventListener("hashchange", route);
  setupGuide();
  route();
  const btn = $("theme"), label = () => btn.setAttribute("aria-label", `Switch to ${document.documentElement.dataset.theme === "dark" ? "light" : "dark"} theme`);
  label();
  btn.addEventListener("click", () => {
    const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("sluice-theme", t); } catch { /* private mode: the choice lasts for this visit */ }
    label(); readTheme(); renderDiagram();
    if (st.figArgs) { renderFigures(...st.figArgs); }
  });
  $("lv-refresh").addEventListener("click", () => loadLive(true));
  $("api-run").addEventListener("click", sendToApi);
  addEventListener("resize", () => setLink(null));
}

// ------------------------------------------------------------------ boot
async function boot() {
  readTheme();
  renderStatic();
  setupDb();
  setupFileMode();
  setupShell();
  setupApi();
  const modelP = J("model.json");
  const dataP = Promise.all([J("data/summary.json"), J("data/runs.json"), J("data/train_log.json")]);
  try {
    const [model, examples] = await Promise.all([modelP, J("data/examples.json")]);
    st.base = new Engine(model);
    st.model = model;
    st.examples = examples;
    try { st.audio = st.base.withAdapter(await J("adapter-audio.json")); }
    catch { $("sw-adapter").disabled = true; }
    buildCats();
    setupBoard();
    setupHome();
    // the diagram's "In this example" lines are what the model in this tab does with the start page's line
    renderDiagram({ example: { text: HOME_LINE, res: st.base.extract(HOME_LINE), thr: st.base.gate?.threshold ?? 0, vocab: model.config.vocab, events: model.schema.enums.evt.length } });
    renderFields(model, FIELD_NAMES, KEYS);
    const [S, runList, tlog] = await dataP;
    renderLLM(await J("data/llm_comparison.json").catch(() => null));
    const gh = /^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)\/?$/.exec(CFG.repo || "");
    if (gh) $("colab-link").href = `https://colab.research.google.com/github/${gh[1]}/${gh[2]}/blob/main/notebooks/llm_comparison.ipynb`;
    const runs = Object.fromEntries(runList.map((r) => [r.run_id, { ...r, config: JSON.parse(r.config), metrics: JSON.parse(r.metrics) }]));
    const M = indexSummary(S);
    renderTables(S, M, runs, model);
    renderFollowup(runs, S);
    renderIteration(S, M);
    renderFigures(S, M, runs, tlog);
    renderStories({ S, M, runs, model, llm: st.llm, limits: LIMITS.length });
    // a finding that has not been measured for this copy of the site says so on its own page, and only then
    if (!st.llm) $("llm-off").hidden = false; else if (!runs.cascade) $("casc-off").hidden = false;
    if ($("realp-on").hidden) $("realp-off").hidden = false;
    linkFigures();
    setTimeout(measureLatency, 300);
  } catch (e) {
    led("bad", "Error");
    $("meter").textContent = `Could not load the model: ${e.message}`;
    console.error(e);
  }
}
boot();
