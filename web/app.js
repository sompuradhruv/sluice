// The Sluice site.  No framework and no third-party requests.
// Pages: Start, Try it (with a guessing game, game.js), Results (stories.js), How it works (diagram.js), Data, API.
//
// It is the front end of the API named in config.js: extraction, whole-log mining, SQL and the live-database view go
// to the server when it answers.  A JavaScript port of the model (engine.js) draws the token view, and takes over
// completely while the API is asleep or absent, as does a copy of the evaluation database loaded into the tab
// (sql.js, SQLite compiled to JavaScript, in vendor/).
import { Engine, candidates } from "./engine.js";
import { setupGuide, onRoute as guideRoute, INFO } from "./guide.js";
import { renderStories, hbars, setLatency, pct } from "./stories.js";
import { renderDiagram, renderFields } from "./diagram.js";
import { setupGame, EVENT_NAMES } from "./game.js";
import { playIntro } from "./intro.js";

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
  seq: 0, liveAt: 0, dbRan: false, llm: null };
const serverMode = () => st.apiUp && $("run-where").value === "server";
const post = (path, body) => fetch(API + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
  .then(async (r) => {
    if (r.ok) return r.json();
    const d = (await r.json().catch(() => ({}))).detail, e = new Error(typeof d === "string" ? d : d?.message || `HTTP ${r.status}`);
    e.status = r.status; e.detail = d;
    throw e;
  });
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
  if (!diff.length && !off.problems.length) p.append(el("b", "", "Same record either way. "), "Try another example.");
  else p.append(el("b", "", `Without the constraint, ${diff.length || "no"} field${diff.length === 1 ? "" : "s"} would differ. `),
    off.problems.length ? `Left to itself the model breaks the form: ${off.problems.join("; ")}.` : "");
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

// typing: the visitor is still editing the line.  The record follows in this tab; nothing is sent until they press Extract.
function run({ typing = false } = {}) {
  const eng = engine();
  if (!eng) return;
  const text = $("log").value, constrained = $("sw-constrain").checked, adapter = $("sw-adapter").checked && st.audio ? "audio" : null;
  if (!text.trim()) { $("status").textContent = "Paste a log line first."; return; }
  if (!typing) closeFix();
  const res = eng.extract(text, { constrained });
  const spans = fieldSpans(res);
  st.last = { res, text, eng, adapter, constrained, server: null };
  renderRecord(res, spans);
  writeReset();
  const ranges = copiedRanges(res, spans);
  renderLinked($("linkview"), text, ranges);
  $("linkbox").hidden = !ranges.length;
  setLink(null);
  $("fieldinfo").hidden = true;
  renderCompare();
  renderApiExample();
  resetOpinion(res);
  const known = st.examples.find((e) => e.text === text);
  const msg = $("status");
  msg.replaceChildren();
  if (res.problems.length) {
    led("bad", "Invalid");
    msg.append(`Not a valid record: ${res.problems.join("; ")}.`);
  } else {
    led("ok", "Valid");
    msg.append("Valid record. ");
  }
  const thr = eng.gate?.threshold;
  if (!known && res.relevance != null && res.relevance < thr) msg.append("This does not look like a failure Sluice knows. Whole-log mode would set it aside.");
  if (known) {
    const diff = KEYS.filter((k) => (known.label[k] ?? null) !== (res.record[k] ?? null));
    if (!diff.length) msg.append("Matches the test label.");
    else msg.append(`Differs from the label in ${diff.map((k) => `${k} (label: ${known.label[k] ?? "absent"})`).join(", ")}.`);
    if (known.subsystem === "audio" && !$("sw-adapter").checked) msg.append(" Audio lines need the audio adapter: switch it on under Advanced settings.");
  }
  $("meter").textContent = "";
  $("fb").hidden = !(st.apiUp && constrained && !res.problems.length);
  $("fb-msg").textContent = ""; $("fb-msg").className = "";
  const via = $("via"), local = `Computed in this tab in ${res.ms.total.toFixed(0)} ms`;
  if (!serverMode() || typing) { via.textContent = local + "."; return; }
  // ask the API; its answer is the one of record, and the request lands in the live database
  const my = ++st.seq, t0 = performance.now();
  via.textContent = "Asking the API server…";
  post("/extract", { text, adapter, constrained }).then((r) => {
    if (my !== st.seq) return;
    const rt = performance.now() - t0, same = JSON.stringify(r.record) === JSON.stringify(res.record);
    st.last.server = r;
    via.replaceChildren(el("b", "", "Answered by the API server"), ` in ${rt.toFixed(0)} ms.`);
    if (!same) { via.append(" It differs from the record computed in this tab, shown here; the server's is ", el("code", "", JSON.stringify(r.record)), "."); led("bad", "Mismatch"); }
    st.liveAt = 0;
  }).catch((e) => { if (my === st.seq) via.textContent = `The API call failed (${e.message}). ${local}.`; });
}

// ------------------------------------------------------------------ corrections: a confirmed or fixed record becomes labelled data
function closeFix() { $("fixform").hidden = true; $("rec").hidden = false; }

function sayFb(text, cls = "", link = null) { const m = $("fb-msg"); m.textContent = text; m.className = cls; if (link) { const a = el("a", "", link[0]); a.href = link[1]; m.append(" ", a); } }

async function sendFeedback(record) {
  if (!st.last) return;
  sayFb("Saving…");
  try {
    const r = await post("/feedback", { text: st.last.text, record, adapter: st.last.adapter });
    closeFix();
    sayFb(`Saved as training example #${r.id}.`, "ok", ["See it in the live data", "#/data/live"]);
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
  form.append(el("p", "hint", "Copied values must appear in the text exactly. Leave a field empty if the text does not give it."));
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

// ------------------------------------------------------------------ a second opinion from a hosted language model
// Shown only when the API says it has one.  That model is a general one and was not part of the measured tests; its
// answer comes back already checked against the form and the text, and anything that fails the check is marked here.
const UNSURE = 0.8;      // the confidence under which the stored experiments hand a request over
function resetOpinion(res) {
  const btn = $("so-btn");
  $("so").hidden = true;
  btn.hidden = !st.llm;
  btn.disabled = false;
  btn.title = "Sends this text to a hosted language model";
  btn.classList.toggle("nudge", !!res && res.conf < UNSURE);
  btn.textContent = res && res.conf < UNSURE ? "Not sure. Ask a bigger model" : "Ask a bigger model";
}

async function secondOpinion() {
  const L = st.last, box = $("so"), btn = $("so-btn");
  if (!L || !st.llm) return;
  box.hidden = false; btn.disabled = true;
  box.replaceChildren(el("p", "note", "Asking the bigger model…"));
  try {
    const r = await post("/second-opinion", { text: L.text, adapter: L.adapter });
    if (st.last !== L) return;
    const mine = L.res.record, diff = KEYS.filter((k) => (mine[k] ?? null) !== (r.record[k] ?? null));
    const head = el("div", "so-head"), title = el("span", "lbl", "The bigger model says");
    title.dataset.info = "secondop";
    head.append(title, el("small", "", `${r.model.split("/").pop()} · ${(r.latency_ms / 1000).toFixed(1)} s`));
    box.replaceChildren(head);
    for (const k of KEYS) {
      if (!(k in r.record) && !(k in mine)) continue;
      const row = el("div", "frow" + (diff.includes(k) ? "" : " same")), v = el("span", "v" + (r.invented.includes(k) ? " bad" : ""), r.record[k] ?? "(left out)");
      row.append(el("span", "k", FIELD_NAMES[k]), v, diff.includes(k) ? el("span", "tag", "differs") : el("span"));
      box.append(row);
    }
    const say = el("p", "so-say");
    say.append(el("b", "", diff.length ? `Differs from Sluice in ${diff.length} field${diff.length === 1 ? "" : "s"}.` : "Same record as Sluice."));
    if (r.invented.length) say.append(" The underlined value is not in the text.");
    else if (r.problems.length) say.append(" Its record does not fit the form.");
    box.append(say);
    st.liveAt = 0;
  } catch (e) {
    box.replaceChildren(el("p", "note", e.status === 429 ? "The bigger model's free quota is used up for now. Try again in a minute." : "The bigger model did not answer. Try again."));
  }
  btn.disabled = false;
}

// ------------------------------------------------------------------ examples: one set for the start page and for Try it
const HOME_LINE = "<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110";
// Errors from other parts of a phone, written by this project's generator.  Only the ones the relevance check sets aside are offered.
const UNRELATED = ["E/PowerHal( 4786): failed to set interactive hint: -71", "03-14 20:21:05.820 31303 23952 E WifiService: Failed to connect to network 50927: reason=3",
  "09-27 21:11:06.595 19017 21235 E installd: failed to dexopt package, status 1", "<3>[ 6891.107352] sdhci: timeout waiting for hardware interrupt"];
const CAT_NAMES = { camera: "Camera", codec: "Video codec", display: "Display", audio: "Audio", unrelated: "Unrelated line" };

// The examples the model gets right come first, so a demo opens on a clean one.  Finding that out means running the
// model on each of them; the page is given a turn between runs, so that it never freezes while this happens.
const breathe = () => new Promise((r) => setTimeout(r));
async function buildCats() {
  const ok = new Map(), thr = st.base.gate?.threshold ?? 0, unrelated = [];
  for (const e of st.examples) {
    if (e.subsystem === "audio") { ok.set(e, 1); continue; }
    const rec = st.base.extract(e.text).record;
    ok.set(e, +KEYS.every((k) => (e.label[k] ?? null) === (rec[k] ?? null)));
    await breathe();
  }
  for (const t of UNRELATED) { const r = st.base.extract(t).relevance; if (r != null && r < thr) unrelated.push(t); await breathe(); }
  const by = (sub) => st.examples.filter((e) => e.subsystem === sub).map((e) => ({ e, ok: ok.get(e), fin: +(e.split === "test_final") }))
    .sort((a, b) => b.ok - a.ok || b.fin - a.fin).map((x) => x.e.text);
  st.cats = { camera: [HOME_LINE, ...by("camera")], codec: by("codec"), display: by("display"), audio: by("audio"), unrelated };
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
  let typingT = 0;
  $("log").addEventListener("input", () => { clearExample(); clearTimeout(typingT); typingT = setTimeout(() => run({ typing: true }), 280); });
  $("so-btn").addEventListener("click", secondOpinion);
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
      dd.append(el("b", "", "Set aside"), "This line is about another part of the phone, so no record is reported.");
      dl.append(dd);
    } else for (const k of HOME_ORDER) {
      if (!(k in res.record)) continue;
      const dt = el("dt", "", HOME_NAMES[k]), dd = el("dd");
      if (INFO[k]) dt.dataset.info = k;
      dd.dataset.k = k;
      if (COPY.has(k)) { const m = el("mark", "", res.record[k]); m.dataset.f = k; m.tabIndex = 0; dd.append(m); } else dd.textContent = res.record[k];
      dt.style.setProperty("--i", String(dl.children.length >> 1)); dd.style.setProperty("--i", String(dl.children.length >> 1));
      dl.append(dt, dd);
    }
    $("h-hint").textContent = aside ? "Most error lines in a real log are like this one." : "Amber values are copied straight from the log.";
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

const MODES = ["one", "file", "game"];
function setMode(mode) {
  for (const m of MODES) { $("mode-" + m).setAttribute("aria-selected", String(m === mode)); $("pane-" + m).hidden = m !== mode; }
  $("sw-constrain").disabled = mode !== "one";  // whole-log mode and the game always decode under the schema
  if (mode !== "one") writeStop();
}

function privacyNote() {
  $("privacy").textContent = serverMode()
    ? "The text you extract is sent to the API. It logs scores and timing, never the text, unless you save a correction."
    : "Nothing you paste leaves your browser" + (st.llm ? ", unless you ask the bigger model." : ".");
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
  if (!text.trim()) { $("fmeter").textContent = "Load the sample log or choose a file first."; return; }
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
  const inc = m.rows.filter((r) => r.incident);
  let msg = `${nfmt(inc.length)} incident${inc.length === 1 ? "" : "s"} found in ${(m.ms / 1000).toFixed(1)} s` + (m.where === "server" ? " on the API server." : " in this tab.");
  if (m.partial) msg += st.abort ? " Stopped early; the list covers the lines read so far." : ` Only the first ${nfmt(m.rows.length)} of ${nfmt(m.candidates)} warning-or-worse lines were examined` + (m.where === "server" ? " (the API's limit per request)." : ".");
  if (gold) {
    const v = m.rows.map((r) => verdict(r, gold)), c = (x) => v.filter((y) => y === x).length, found = c("match") + c("differs");
    msg += ` The sample has ${gold.size} labelled incidents: ${found} found, ${c("missed")} missed, ${c("false alarm")} false alarm${c("false alarm") === 1 ? "" : "s"}.`;
  }
  $("fmeter").textContent = msg;
  $("dl-csv").disabled = $("dl-json").disabled = !m.rows.length;
  if (!rows.length) {
    host.append(el("p", "empty", !m.rows.length ? "No warning or error lines found in a format the reader knows."
      : fs || fv || fe ? "Nothing matches these filters." : "No incidents found. Tick “Show lines set aside” to see what was examined."));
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
  MODES.forEach((m, i) => {
    $("mode-" + m).addEventListener("click", () => setMode(m));
    $("mode-" + m).addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const o = $("mode-" + MODES[(i + (e.key === "ArrowRight" ? 1 : MODES.length - 1)) % MODES.length]);
      o.focus(); o.click();
    });
  });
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
  setLatency(st.latency);
}

// ------------------------------------------------------------------ watch it write: the answer, one piece at a time
// Runs the model in this tab once more with a trace switched on: at every step the five pieces it thought most likely,
// which of them the schema allowed, and where its copy attention pointed.  The trace changes no choice the model makes.
const W = { res: null, at: 0, timer: null, src: [] };
const pieceName = (s) => { const m = /^<(\w+)>$/.exec(s); return !m ? s : m[1] === "eos" ? "end of record" : FIELD_NAMES[m[1]] ? `${FIELD_NAMES[m[1]]}:` : s; };

function writeStop() { if (W.timer) { clearInterval(W.timer); W.timer = null; } }
function writeReset() {
  writeStop();
  W.res = null;
  $("w-body").hidden = true; $("w-scrub").hidden = true; $("w-step").textContent = "";
  $("w-play").textContent = "▶ Watch it write";
}

function writeLoad() {
  const L = st.last;
  if (!L) return false;
  const res = (W.res = L.eng.extract(L.text, { constrained: L.constrained, trace: true })), host = $("w-src");
  host.replaceChildren(); W.src = [];
  let prev = 0;
  res.src.spans.forEach(([a, b]) => {
    if (a > prev) host.append(L.text.slice(prev, a));
    const s = el("span", "wt", L.text.slice(a, b));
    host.append(s); W.src.push(s);
    prev = b;
  });
  if (prev < L.text.length) host.append(L.text.slice(prev));
  const scrub = $("w-scrub");
  scrub.max = res.steps.length - 1; scrub.value = 0; scrub.hidden = false;
  $("w-body").hidden = false;
  return true;
}

function writeShow(i) {
  const res = W.res;
  if (!res) return;
  W.at = i = Math.max(0, Math.min(res.steps.length - 1, i));
  const s = res.steps[i], copied = s.kind === "value" && 1 - s.gate > 0.5;
  $("w-scrub").value = i;
  $("w-step").textContent = `Step ${i + 1} of ${res.steps.length}`;
  // where the copy attention points at this step
  W.src.forEach((e, p) => {
    const w = s.copy ? s.copy[p] || 0 : 0;
    e.style.background = w > 0.03 ? `color-mix(in srgb, var(--copy-line) ${Math.round(100 * Math.min(1, 0.18 + w))}%, transparent)` : "";
  });
  // the record so far, one field to a line
  const out = $("w-out");
  out.replaceChildren();
  let row = null;
  res.steps.slice(0, i + 1).forEach((x, k) => {
    if (x.kind === "eos") return;
    if (x.kind === "key") { row = el("div"); out.append(row); }
    const t = el("span", "wo" + (x.kind === "key" ? " key" : 1 - x.gate > 0.5 ? " copied" : "") + (k === i ? " now" : ""), x.kind === "key" ? `${FIELD_NAMES[x.field] || x.field}:` : x.str);
    (row || out).append(t);
  });
  if (s.kind === "eos") out.append(el("div", "note", "Record finished."));
  // the pieces it thought likely (1% or more), and the ones the rules crossed out
  const shown = s.cands.filter((c) => c.pick || c.p >= 0.005), blocked = shown.some((c) => !c.ok);
  hbars($("w-cands"), shown.map((c) => ({ label: pieceName(c.str), value: c.p, text: pct(c.p, 0), cls: c.pick ? "pick" : c.ok ? "" : "blocked" })));
  $("w-note").textContent = s.overridden ? `Its first choice, “${pieceName(s.topStr)}”, is not allowed here, so the rule checker made it take the next one.`
    : (s.kind === "key" ? `Opens the field “${FIELD_NAMES[s.field] || s.field}”.` : s.kind === "eos" ? "Decides the record is complete." : copied ? "Copied from the log." : "Picked from its fixed list.")
      + (blocked ? " The crossed-out piece is not allowed by the rules." : shown.length === 1 ? " It had no doubt." : "");
}

function writePlay() {
  if (W.timer) { writeStop(); $("w-play").textContent = "▶ Continue"; return; }
  if (!W.res && !writeLoad()) return;
  const n = W.res.steps.length;
  if (W.at >= n - 1) W.at = -1;                       // at the end: start again
  if (reduced) { writeShow(n - 1); $("w-play").textContent = "↻ Watch again"; return; }   // no autoplay: the slider steps through it
  $("w-play").textContent = "❚❚ Pause";
  const step = () => {
    writeShow(W.at + 1);
    if (W.at >= n - 1) { writeStop(); $("w-play").textContent = "↻ Watch again"; }
  };
  step();
  W.timer = setInterval(step, 650);
}

function setupWrite() {
  $("w-play").addEventListener("click", writePlay);
  $("w-scrub").addEventListener("input", () => { writeStop(); $("w-play").textContent = "▶ Continue"; writeShow(+$("w-scrub").value); });
}

// ------------------------------------------------------------------ data-driven sections
function indexSummary(S) {
  const m = {};
  for (const r of S.split_metrics) (m[r.run_id] ||= {})[r.split] = { ...r };
  for (const r of S.micro_f1) if (m[r.run_id]?.[r.split]) m[r.run_id][r.split].f1 = r.f1;
  return m;
}

// ------------------------------------------------------------------ take a part out
// Two models were trained, with and without the copy head, and each was scored with and without the schema constraint.
// The switches show the stored result of whichever of the four is selected, on the final held-out set.
const ABLATION = { "true,true": "base", "true,false": "base-unconstrained", "false,true": "nocopy", "false,false": "nocopy-unconstrained" };
function setupAblate(M) {
  if (!Object.values(ABLATION).every((r) => M[r]?.test_final)) return;
  const copy = $("ab-copy"), rule = $("ab-rule"), dg = $("blockdiagram");
  const draw = () => {
    const m = M[ABLATION[`${copy.checked},${rule.checked}`]].test_final;
    dg.classList.toggle("no-copy", !copy.checked); dg.classList.toggle("no-rule", !rule.checked);
    hbars($("ab-bars"), [
      { label: "Records fully right", sub: "on new wording", value: m.exact_match },
      { label: "Records with a made-up value", value: m.hallucination_rate, color: "var(--s3)" },
    ]);
  };
  copy.addEventListener("change", draw); rule.addEventListener("change", draw);
  $("ablate").hidden = false;
  draw();
}

// ------------------------------------------------------------------ static content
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
POST /feedback        store a confirmed or corrected record as labelled data
POST /second-opinion  a hosted language model's record for the same text (when the server has a key)
POST /ask             a plain question about the test results, answered with one read-only query (same)
GET  /live/stats      what the live database holds
POST /sql             read-only SELECT over the evaluation database
GET  /schema          fields and allowed values
GET  /docs            OpenAPI reference`,
  "Command line": () => `# mine a log file; incidents go to a CSV
python -m sluice.cli mine device.log --csv incidents.csv

python -m sluice.cli extract "E/CCodec( 912): hevc decoder init failed rc=-12 (3840x2160)"
python -m sluice.cli db "SELECT * FROM run_split_metrics WHERE run_id = 'base'"`,
  Python: () => `from sluice.service import get_extractor

ex = get_extractor()                       # loads the exported int8 model once; numpy only
out = ex.extract(["E/CCodec( 912): hevc decoder init failed rc=-12 (3840x2160)"])
out[0]["record"]      # {'sub': 'codec', 'sev': 'error', 'comp': 'CCodec', 'evt': 'decoder_init_fail', ...}

ex.extract(texts, adapter="audio")         # same base weights + LoRA adapter
ex.mine(open("device.log").read())         # whole-log mode`,
  "MCP server": () => `# sluice/mcp_server.py exposes five tools over the Model Context Protocol:
#   extract_incident, extract_incidents, mine_log, get_schema, query_eval_db

python -m sluice.mcp_server                # stdio transport

{
  "mcpServers": {
    "sluice": { "command": "python", "args": ["-m", "sluice.mcp_server"] }
  }
}`,
  LangChain: () => `from langgraph.prebuilt import create_react_agent
from sluice.langchain_tool import sluice_tool, openai_function_schema

agent = create_react_agent(llm, [sluice_tool()])
agent.invoke({"messages": [("user", "Triage these three log excerpts: ...")]})`,
};
// The project's versions, newest first, in plain words.
const HISTORY = [
  ["H (this site)", "A short intro. The record follows as you type. Switches that take a part out of the model. With a key on the server: a second opinion from a hosted language model, and questions about the data in plain words. The model and its scores did not change."],
  ["G", "Much less text on every page. Three new things to try: a guessing game against the model, a step-by-step view of the model writing its answer, and a slider for sharing work with a bigger model. The model and its scores did not change."],
  ["F", "The site rebuilt for live demos: each result as a short story, a diagram you can click through, and examples that show where each value came from. Three loosely worded sentences about the model were corrected."],
  ["E", "Showed the filter real phone lines, which cut its false alarms. Checked the real log's own failures: it found none of the ones it knows. Trained the bigger model three more times to rule out luck."],
  ["D", "First test on a real phone's log, and first comparison with a pretrained language model."],
  ["C", "Added the backend: an API, a live database, and a way for visitors to save corrections. New look, with light and dark themes."],
  ["B", "Added whole-log mode and the filter for unrelated lines. Repeated the key experiments to check the results were not luck."],
  ["A", "Third training round: component and device names made random, so the model has to copy them. Final test set scored once."],
  ["Pre-release 2", "Second training round: training messages built from shuffled fragments, so the model cannot memorise whole sentences."],
  ["Pre-release 1", "First training round: fixed template sentences only."],
];

function renderStatic() {
  const rv = $("revtbl").tBodies[0];
  for (const [r, c] of HISTORY) { const tr = rv.insertRow(); tr.insertCell().textContent = r; tr.insertCell().textContent = c; }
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
  if (CFG.repo) { const g = link("GitHub", CFG.repo); g.className = "src"; $("mast-links").append(g); }
  renderDiagram({ names: Object.fromEntries(Object.entries(INFO).map(([k, v]) => [k, v[0]])) });
}

// ------------------------------------------------------------------ evaluation database (sql.js)
// Questions a visitor can ask with one click.  Each has its SQL, a chart or a small table of the answer, and a sentence
// that is written from the rows the query returns, so the reading can never drift from the data.
const SPLIT_NAME = { test_id: "Familiar wording", test_final: "New wording", test_noisy: "Familiar, with noise" };
const sname = (s) => SPLIT_NAME[s] || s;
const ASK = [
  { q: "How accurate is it on each test?",
    sql: "SELECT split, n, exact_match\nFROM run_split_metrics\nWHERE run_id = 'base' AND split IN ('test_id', 'test_noisy', 'test_final')\nORDER BY exact_match DESC;",
    chart: { rows: (r) => r.map((x) => ({ label: sname(x[0]), value: x[2] })) },
    say: (r) => { const f = r.find((x) => x[0] === "test_final"); return `${pct(r[0][2])} right on ${sname(r[0][0]).toLowerCase()}` + (f ? `, ${pct(f[2])} on wording it had never seen.` : "."); } },
  { q: "Does it beat the rule program?",
    sql: "SELECT split,\n       MAX(CASE WHEN run_id = 'base' THEN exact_match END) AS sluice,\n       MAX(CASE WHEN run_id = 'baseline' THEN exact_match END) AS baseline\nFROM run_split_metrics\nWHERE split IN ('test_id', 'test_final', 'test_noisy')\nGROUP BY split ORDER BY sluice DESC;",
    chart: { rows: (r) => r.flatMap((x) => [{ label: sname(x[0]), sub: "Sluice", value: x[1] }, { label: "", sub: "rule program", value: x[2], color: "var(--s2)" }]) },
    say: (r) => { const ahead = r.filter((x) => x[1] > x[2]).length; return `Sluice is ahead on ${ahead} of these ${r.length} tests.`; } },
  { q: "Which fields does it get wrong most?",
    sql: "SELECT field, f1\nFROM field_f1\nWHERE run_id = 'base' AND split = 'test_final'\nORDER BY f1;",
    chart: { rows: (r) => r.map((x) => ({ label: FIELD_NAMES[x[0]] || x[0], value: x[1] })) },
    say: (r) => `${FIELD_NAMES[r[0][0]] || r[0][0]} is the weakest field, ${(FIELD_NAMES[r[r.length - 1][0]] || r[r.length - 1][0]).toLowerCase()} the strongest.` },
  { q: "Show me its mistakes",
    sql: "SELECT ROUND(p.conf, 2) AS confidence, s.text AS log_line,\n       json_extract(s.label, '$.evt') AS right_answer,\n       json_extract(p.pred, '$.evt') AS sluice_said\nFROM predictions p JOIN samples s ON s.id = p.sample_id\nWHERE p.run_id = 'base' AND s.split = 'test_final'\n  AND json_extract(s.label, '$.evt') <> json_extract(p.pred, '$.evt')\nORDER BY p.conf DESC LIMIT 5;",
    table: ["How sure it was", "Log line", "Right answer", "Sluice said"], show: (v, j) => (j === 0 ? pct(v, 0) : j >= 2 ? EVENT_NAMES[v] || v : v),
    say: (r) => `The ${r.length} wrong answers it was most sure about. Being sure is not the same as being right.` },
];

const samplesP = () => (st.samplesP ||= J("data/samples.json"));   // the labelled test lines: the database and the game both read them

function loadScript(src) {
  return new Promise((ok, bad) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => bad(new Error("could not load " + src)); document.head.append(s); });
}

async function openDb() {
  if (st.db) return st.db;
  if (st.dbP) return st.dbP;
  return (st.dbP = (async () => {
    const say = (t) => ($("dbstatus").textContent = t);
    say("Starting SQLite…");
    if (!window.initSqlJs) await loadScript("vendor/sql-asm.js");
    const SQL = await window.initSqlJs();
    const db = new SQL.Database();
    db.run((await J("data/schema.json")).sql);
    say("Loading rows…");
    const [samples, runs, preds, tlog] = await Promise.all([samplesP(), J("data/runs.json"), J("data/predictions.json"), J("data/train_log.json")]);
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
    say("");
    return (st.db = db);
  })());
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
      $("ans-say").className = "verdict keep"; $("ans-say").textContent = ask.say(values, columns);
      $("ans-chartbox").hidden = !ask.chart;
      if (ask.chart) hbars($("ans-chart"), ask.chart.rows(values));
      const tbox = $("ans-table");
      tbox.hidden = !ask.table; tbox.replaceChildren();
      if (ask.table) tbox.append(rowsTable(ask.table, values, ask.show));
    }
    out.append(rowsTable(columns, values.slice(0, 200)));
    say(`${values.length} row${values.length === 1 ? "" : "s"} in ${(performance.now() - t0).toFixed(0)} ms, ` + (remote ? "from the API server." : "from the copy in this tab."));
  } catch (e) {
    out.replaceChildren(); ans.hidden = true;
    say(`Query failed: ${e.message}`);
    if (!$("sqlbox").open) $("sqlbox").open = true;
  }
}
function rowsTable(columns, values, show = (v) => v) {
  const t = el("table"), hr = t.createTHead().insertRow(), tb = t.createTBody();
  for (const c of columns) hr.append(el("th", "", c));
  for (const r of values) { const tr = tb.insertRow(); r.forEach((v, j) => { const td = tr.insertCell(); td.dataset.h = columns[j]; td.textContent = v === null ? "" : String(show(v, j)); }); }
  return t;
}
// A question in the visitor's own words: the API's language model writes one SELECT, the API runs it read-only, and the
// rows come back with the SQL, which goes into the "View SQL" box so that the answer can be checked.
async function askData(question) {
  const say = (t) => ($("dbstatus").textContent = t), ans = $("answer"), go = $("ask-go");
  $("queries").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", "false"));
  st.ask = null; go.disabled = true;
  ans.hidden = false; $("ans-chartbox").hidden = true; $("ans-table").hidden = true;
  $("ans-say").className = "verdict keep q"; $("ans-say").textContent = "Writing a query…";
  try {
    const r = await post("/ask", { question });
    $("sql").value = r.sql;
    $("ans-say").textContent = `“${question}”`;
    if (!r.rows.length) $("ans-say").textContent += " No rows came back.";
    const numeric = r.columns.length === 2 && r.rows.length <= 12 && r.rows.every((x) => typeof x[1] === "number" && x[0] !== null);
    $("ans-chartbox").hidden = !numeric;
    if (numeric) { const top = Math.max(...r.rows.map((x) => x[1]), 0), rate = top <= 1; hbars($("ans-chart"), r.rows.map((x) => ({ label: String(x[0]), value: x[1], text: rate ? pct(x[1]) : String(x[1]) })), { max: rate ? 1 : top || 1 }); }
    const tbox = $("ans-table");
    tbox.hidden = numeric || !r.rows.length; tbox.replaceChildren();
    if (!numeric && r.rows.length) tbox.append(rowsTable(r.columns, r.rows.slice(0, 20)));
    $("dbout").replaceChildren(rowsTable(r.columns, r.rows));
    say(`${r.rows.length} row${r.rows.length === 1 ? "" : "s"}. Query written by ${r.model.split("/").pop()} in ${(r.latency_ms / 1000).toFixed(1)} s.`);
    st.liveAt = 0;
  } catch (e) {
    if (e.detail?.sql) $("sql").value = e.detail.sql;
    $("ans-say").textContent = e.status === 429 ? "The language model's free quota is used up for now. Try again in a minute."
      : e.status === 422 || /did not return/.test(e.message) ? "It could not turn that into a query that runs. Try asking another way." : "The language model did not answer. Try again.";
    say("");
  }
  go.disabled = false;
}

// Run what is in the SQL box; it still counts as the prepared question if the visitor has not changed it.
const runBox = () => { const sql = $("sql").value; return runSql(sql, st.ask && st.ask.sql.trim() === sql.trim() ? st.ask.ask : null); };

function setupDb() {
  const host = $("queries"), press = (b) => host.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  ASK.forEach((a, i) => {
    const b = el("button");
    b.type = "button"; b.setAttribute("aria-pressed", String(i === 0));
    b.append(el("b", "", a.q));
    b.addEventListener("click", () => { press(b); $("sql").value = a.sql; runSql(a.sql, a); });
    host.append(b);
  });
  $("sql").value = ASK[0].sql; st.ask = { sql: ASK[0].sql, ask: ASK[0] };
  $("runsql").addEventListener("click", runBox);
  $("askbox").addEventListener("submit", (e) => { e.preventDefault(); const q = $("ask-q").value.trim(); if (q.length >= 3) askData(q); });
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
  $("api-res-t").textContent = "(from the same model in this tab)";
  $("api-out").textContent = compactJson({ record: r.record, confidence: +r.conf.toFixed(3), relevance: r.relevance == null ? null : +r.relevance.toFixed(3), field_confidence: round(r.fieldConf), problems: r.problems, latency_ms: +r.ms.total.toFixed(1) });
  $("api-run-note").textContent = st.apiUp ? "" : API ? "The API is not answering yet." : "No API configured for this copy of the site.";
}

// One top-level key per line, so the whole answer fits on screen.
const inlineJson = (v) => (Array.isArray(v) ? `[${v.map(inlineJson).join(", ")}]` : v && typeof v === "object" ? `{${Object.entries(v).map(([k, x]) => `${JSON.stringify(k)}: ${inlineJson(x)}`).join(", ")}}` : JSON.stringify(v));
const compactJson = (o) => "{\n" + Object.entries(o).map(([k, v]) => `  ${JSON.stringify(k)}: ${inlineJson(v)}`).join(",\n") + "\n}";

async function sendToApi() {
  const L = st.last;
  if (!L || !st.apiUp) return;
  const out = $("api-out"), body = { text: L.text, adapter: L.adapter, constrained: L.constrained };
  $("api-res-t").textContent = "(waiting for the API)";
  try {
    const t0 = performance.now(), r = await post("/extract", body), ms = performance.now() - t0, same = JSON.stringify(r.record) === JSON.stringify(L.res.record);
    st.apiAnswer = body;
    out.textContent = compactJson(r);
    $("api-res-t").textContent = `(from the API server, ${ms.toFixed(0)} ms)`;
    $("api-run-note").textContent = same ? "Same record as the model in this tab." : `It differs from this tab's record: ${JSON.stringify(L.res.record)}`;
    st.liveAt = 0;
  } catch (e) { $("api-res-t").textContent = "(the call failed)"; $("api-run-note").textContent = `The API call failed: ${e.message}`; }
}

async function setupApi() {
  if (!API) { apiState("none", "No API configured", "Everything on this copy of the site runs in the tab."); liveOff("This copy of the site is not connected to an API."); return; }
  const ping = async () => { const c = new AbortController(), t = setTimeout(() => c.abort(), 9000); try { const r = await fetch(API + "/health", { signal: c.signal }); return r.ok ? await r.json() : null; } catch { return null; } finally { clearTimeout(t); } };
  let info = null;
  if (!CFG.api) {  // opened on localhost without config: there is an API only if uvicorn is what serves this page
    info = await ping();
    if (info?.status !== "ok") { apiState("none", "No API here", "This page is being served as plain files. Everything runs in the tab."); liveOff("No API at this address."); return; }
  } else {
    apiState("wake", "Waking the API", "The free server sleeps when idle and takes about a minute to wake. Until then the model in this tab answers.");
    liveOff("The API is waking up (about a minute). This view fills in when it answers.");
    for (let i = 0; i < 20 && !(info = await ping()); i++) await new Promise((r) => setTimeout(r, 4000));
    if (info?.status !== "ok") { apiState("down", "API not answering", "The model in this tab keeps working."); liveOff("The API did not answer, so the live database cannot be shown right now."); return; }
  }
  st.apiUp = true;
  st.llm = info.llm?.enabled ? info.llm : null;
  $("askbox").hidden = !st.llm;
  resetOpinion(st.last?.res);
  privacyNote();
  const ldb = info.live_database;
  apiState("up", "API online", `${API} · version ${info.version}` + (ldb ? ` · ${ldb.kind === "postgresql" ? "PostgreSQL" : "SQLite"} database` : ""));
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
  if (!d || !d.available) { liveOff("The API is up, but its live database is not reachable right now."); return; }
  st.liveAt = Date.now();
  $("live-off").hidden = true; $("live-on").hidden = false;
  const q = d.requests, c = d.corrections, n = (v) => v.toLocaleString("en-US");
  $("lv-total").textContent = n(q.total); $("lv-day").textContent = n(q.last_24h); $("lv-lines").textContent = n(q.lines_mined);
  $("lv-lat").textContent = q.extract_latency_ms ? `${q.extract_latency_ms.p50.toFixed(1)} ms` : "–";
  $("lv-corr").textContent = n(c.total);
  barList($("lv-events"), q.by_event.slice(0, 6).map((e) => ({ label: e.evt, n: e.n })), "No requests logged yet.");
  barList($("lv-fields"), c.by_field.slice(0, 6).map((f) => ({ label: f.field, n: f.n })), c.total ? "Every saved record was confirmed as right." : "Nobody has saved a record yet.");
  const tb = $("lv-recent").tBodies[0];
  tb.replaceChildren();
  for (const r of d.recent.slice(0, 5)) {
    const tr = tb.insertRow(), td = (t, cls) => { const x = tr.insertCell(); if (cls) x.className = cls; x.textContent = t ?? ""; };
    td(r.ts.replace("T", " ").replace("Z", "").slice(0, 19)); td("/" + (r.endpoint === "batch" ? "extract/batch" : r.endpoint));
    td(r.evt || (r.endpoint === "mine" ? `${r.n_incidents} incidents` : "")); td(`${r.latency_ms.toFixed(1)} ms`, "r");
  }
  if (!d.recent.length) { const tr = tb.insertRow(), x = tr.insertCell(); x.colSpan = 4; x.textContent = "No requests logged yet."; }
  $("lv-note").textContent = (d.persistent ? "Stored in PostgreSQL." : "Stored in a temporary file; it starts again when the server restarts.") + " The text of a request is never kept.";
}

// ------------------------------------------------------------------ tabs and theme
const FIELD_NAMES = { sub: "Subsystem", sev: "Severity", comp: "Component", evt: "Event", code: "Error code", dev: "Device", codec: "Codec", res: "Resolution", fps: "Frame rate", ms: "Duration, ms", n: "Count" };
const VIEWS = { home: [], try: [], results: ["accuracy", "real", "llm", "size", "audio"], how: [], data: ["evaluation", "live"], api: [] };
// Results opens on its cards; a sub-route there is one story.
const OVERVIEW = new Set(["results"]);
const STORY_NAMES = { accuracy: "Accuracy", real: "Real phone logs", llm: "Against an LLM", size: "Size and speed", audio: "Adding audio" };
const LEGACY = { board: "try", features: "home", fields: "how", specs: "results/size", figures: "results", detail: "how", database: "data", integration: "api", prior: "how", limits: "results", "results/limits": "results",
  about: "how", "about/overview": "home", "about/prior": "how", "about/limits": "results", "about/glossary": "how", "how/architecture": "how", "how/fields": "how",
  "how/glossary": "how", "how/references": "how", "how/stack": "how", "how/history": "how",
  "results/training": "results/accuracy", "results/finetune": "results/audio", "results/confidence": "results/real", "results/cascade": "results/llm" };

function route() {
  let h = location.hash.replace(/^#\/?/, "");
  if (LEGACY[h]) h = LEGACY[h];
  let [view, sub] = h.split("/");
  if (!VIEWS[view]) view = "home";
  if (!VIEWS[view].includes(sub)) sub = OVERVIEW.has(view) ? null : VIEWS[view][0] || null;
  const changed = st.route?.view !== view || (view === "results" && st.route?.sub !== sub);
  st.route = { view, sub };
  document.body.dataset.view = view;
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
  if (view !== "try") writeStop();
  if (changed) scrollTo(0, 0);
  guideRoute(view, sub);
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
    label(); renderDiagram();
  });
  $("lv-refresh").addEventListener("click", () => loadLive(true));
  $("api-run").addEventListener("click", sendToApi);
  addEventListener("resize", () => setLink(null));
}

// ------------------------------------------------------------------ boot
async function boot() {
  playIntro({ by: CFG.author });
  document.querySelector(".brand").addEventListener("click", (e) => { if (st.route?.view === "home") { e.preventDefault(); playIntro({ by: CFG.author, force: true }); } });
  renderStatic();
  setupDb();
  setupFileMode();
  setupWrite();
  setupShell();
  setupApi();
  const modelP = J("model.json");
  const dataP = Promise.all([J("data/summary.json"), J("data/runs.json")]);
  try {
    const [model, examples] = await Promise.all([modelP, J("data/examples.json")]);
    st.base = new Engine(model);
    st.model = model;
    st.examples = examples;
    try { st.audio = st.base.withAdapter(await J("adapter-audio.json")); }
    catch { $("sw-adapter").disabled = true; }
    await buildCats();
    setupBoard();
    setupHome();
    setupGame({ host: $("game"), engine: () => st.base, samples: samplesP, events: model.schema.events });
    // the diagram's "In this example" lines are what the model in this tab does with the start page's line
    renderDiagram({ example: { text: HOME_LINE, res: st.base.extract(HOME_LINE), thr: st.base.gate?.threshold ?? 0, vocab: model.config.vocab, events: model.schema.enums.evt.length } });
    renderFields(model, FIELD_NAMES, KEYS);
    const [S, runList] = await dataP;
    const llm = await J("data/llm_comparison.json").catch(() => null);
    const runs = Object.fromEntries(runList.map((r) => [r.run_id, { ...r, config: JSON.parse(r.config), metrics: JSON.parse(r.metrics) }]));
    // a finding that has not been measured for this copy of the site says so on its own page
    const M = indexSummary(S);
    renderStories({ S, M, runs, model, llm: llm?.status === "ok" ? llm : null });
    setupAblate(M);
    // measured once the intro is out of the way, so that its animation is not timed along with the model
    const whenQuiet = () => ($("intro").hidden ? measureLatency() : setTimeout(whenQuiet, 400));
    setTimeout(whenQuiet, 300);
  } catch (e) {
    led("bad", "Error");
    $("meter").textContent = `Could not load the model: ${e.message}`;
    console.error(e);
  }
}
boot();
