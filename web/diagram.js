// How it works: the model as a diagram you can click through, and the record as a row of field chips.
// Each part has a short plain explanation; "In this example" lines are computed by the model in this tab on one
// real log line, so the diagram shows what actually happened to it.
const $ = (id) => document.getElementById(id);
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };
const NS = "http://www.w3.org/2000/svg";
const cssv = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// id: [x, y, w, h, title, subtitle, fill, dashed]
const BOX = {
  log: [10, 24, 112, 52, "Log line", "what the device wrote"],
  tok: [152, 24, 118, 52, "Tokenizer", "cuts it into pieces"],
  enc: [300, 24, 128, 52, "Encoder ×3", "reads the pieces"],
  mem: [470, 24, 132, 52, "Encoder output", "what it understood"],
  lora: [300, 104, 128, 30, "LoRA adapter", null, "none", true],
  dec: [300, 160, 128, 52, "Decoder ×2", "writes the record"],
  vocab: [146, 150, 126, 30, "Known words"],
  copy: [146, 192, 126, 30, "Point at the input", null, "copy"],
  mix: [22, 164, 98, 44, "Copy head", "mixes the two", "copy"],
  rule: [10, 280, 252, 56, "Schema constraint", "only answers that fit the form", "rule"],
  rel: [628, 140, 122, 56, "Relevance check", "is this one of mine?", "probe"],
  out: [300, 388, 450, 36, "API, AI-assistant tools, command line, this site, databases"],
};
const REC = [300, 262, 162, 92];
// arrows: [from, to, path, dashed]
const WIRES = [
  ["log", "tok", "M122,50H151"], ["tok", "enc", "M270,50H299"], ["enc", "mem", "M428,50H469"],
  ["mem", "dec", "M536,76V186H429"], ["mem", "rel", "M602,50H689V139"],
  ["dec", "vocab", "M300,178L273,167"], ["dec", "copy", "M300,196L273,206"],
  ["vocab", "mix", "M146,167L121,178"], ["copy", "mix", "M146,206L121,196"],
  ["mix", "rule", "M71,208V279"], ["rule", "rec", "M262,308H299"], ["rel", "rec", "M689,196V308H463"], ["rec", "out", "M381,354V387"],
  ["lora", "enc", "M364,104V77", true], ["lora", "dec", "M364,134V159", true],
];
// the order "Follow a line through" walks
const ORDER = ["log", "tok", "enc", "mem", "dec", "vocab", "copy", "mix", "rule", "rel", "rec", "out", "lora"];

// what the side panel says: [title, plain explanation, terms with an "i" mark]
const SAY = {
  log: ["Log line", "A line of text a device writes when something goes wrong. It is the only thing the model is given.", ["log", "incident"]],
  tok: ["Tokenizer", "Cuts the text into small pieces called tokens: a word, part of a word, or a number. The model reads pieces, not letters.", ["tokens"]],
  enc: ["Encoder", "Reads the input log and turns it into information the model can understand. Think of it as the part that reads the message.", ["attention", "transformer", "parameters"]],
  mem: ["Encoder output", "What the encoder understood: one list of numbers for every piece of the line. Two things read it next, the decoder and the relevance check.", ["attention"]],
  dec: ["Decoder", "Uses what the encoder learned to generate the structured record, one piece at a time.", ["attention", "kvcache"]],
  vocab: ["Known words", "Helps the decoder choose the next piece from its known vocabulary. This is how it writes field names and fixed choices such as “camera”.", ["vocab", "enumfield"]],
  copy: ["Point at the input", "Instead of spelling a value, the decoder points at the place in the log where the value stands and takes it from there.", ["attention", "copyfield"]],
  mix: ["Copy head", "Helps the model copy exact values, such as device names and error codes, directly from the original log instead of spelling them from memory. At every step it decides how much to copy and how much to recall.", ["copyhead", "copyshare"]],
  rule: ["Schema constraint", "A set of rules that controls what the model is allowed to output. For example, it prevents invalid event types and makes sure copied values come from the input. It does not guarantee that the model chose the correct meaning.", ["constraint", "valid", "invented"]],
  rel: ["Relevance check", "A separate, tiny reader of the encoder's output. It checks whether a log line looks like an incident Sluice knows how to handle. In whole-log mode, records from lines that fail the check are set aside and not reported.", ["gate", "relevance", "confidence"]],
  rec: ["Record", "The result: a small form with the part of the device, how serious it is, what happened, and the values copied from the line.", ["record", "confidence"]],
  out: ["Where records go", "One Python package hands records to a web API, to tools an AI assistant can call, to a command line and to this site. Results and corrections are kept in two databases.", ["api", "mcp", "evaldb", "livedb"]],
  lora: ["LoRA adapter", "A small set of additional trainable weights that teaches the existing model a new task without changing its original weights. Here it adds audio, and it attaches to the encoder and the decoder.", ["lora", "replay", "forgetting"]],
};

let state = { on: null, timer: null, eg: null, names: {} };

function egLine(id) {
  const x = state.eg;
  if (!x) return null;
  const { text, res, thr, vocab } = x, e = el("div", "eg");
  e.append(el("b", "", "In this example"));
  const code = (t) => el("code", "", t), val = (k) => res.record[k];
  const firstVal = (k) => { const i = res.steps.findIndex((s) => s.kind === "key" && s.field === k); return i >= 0 ? res.steps[i + 1] : null; };
  if (id === "log") e.append(code(text));
  else if (id === "tok") { const p = res.src.spans.slice(0, 9).map(([a, b]) => text.slice(a, b)); e.append(`${res.src.ids.length} pieces. The first few: `, code(p.join(" · ")), "."); }
  else if (id === "enc" || id === "mem") e.append(`${res.src.ids.length} pieces in, ${res.src.ids.length} lists of 128 numbers out. The encoder has three layers.`);
  else if (id === "dec") e.append(`The record took ${res.steps.length} steps to write, one piece per step. The decoder has two layers.`);
  else if (id === "vocab") e.append("It chose ", code(val("evt")), ` for “what happened” from the ${x.events} kinds of failure it knows.`);
  else if (id === "copy" || id === "mix") { const k = val("dev") ? "dev" : "comp", s = firstVal(k); e.append("The value ", el("mark", "", val(k)), s ? ` was ${Math.round((1 - s.gate) * 100)}% copied from the line and ${Math.round(s.gate * 100)}% recalled.` : " was copied from the line."); }
  else if (id === "rule") { const s = firstVal("evt"); e.append(s ? `When it picked the kind of failure, the rules allowed ${s.nAllowed} of ${vocab} possible pieces.` : "Every step was checked against the form.", ` The rules stepped in ${res.steps.filter((q) => q.overridden).length} times on this line.`); }
  else if (id === "rel") e.append(`Score ${res.relevance.toFixed(2)}. The bar is ${thr.toFixed(2)}, so this line is ${res.relevance >= thr ? "kept" : "set aside"}.`);
  else if (id === "rec") e.append(code(Object.entries(res.record).map(([k, v]) => `${k}: ${v}`).join("\n")));
  else if (id === "lora") e.append("Not used here: this line is a camera failure. Switch the audio adapter on in Try it, under Advanced settings, to see it work.");
  else return null;
  return e;
}

function panel(id, stepNo) {
  const host = $("dg-panel"), [title, text, terms] = SAY[id];
  host.replaceChildren();
  host.append(el("span", "step", stepNo != null ? `Step ${stepNo + 1} of ${ORDER.length}` : "Selected"), el("h2", "", title), el("p", "", text));
  const eg = egLine(id);
  if (eg) host.append(eg);
  if (terms?.length) {
    const t = el("div", "terms");
    for (const k of terms) if (state.names[k]) { const s = el("span", "", state.names[k]); s.dataset.info = k; t.append(s); }
    host.append(t);
  }
  const pn = el("div", "pn"), i = ORDER.indexOf(id), prev = el("button", "btn ghost sm", "Back"), next = el("button", "btn ghost sm", "Next part");
  prev.type = next.type = "button"; prev.disabled = i <= 0; next.disabled = i >= ORDER.length - 1;
  prev.onclick = () => { stop(); select(ORDER[i - 1], i - 1); }; next.onclick = () => { stop(); select(ORDER[i + 1], i + 1); };
  pn.append(prev, next); host.append(pn);
}

function select(id, stepNo = null) {
  state.on = id;
  const svg = document.querySelector("#blockdiagram svg");
  if (!svg) return;
  svg.classList.add("sel");
  svg.querySelectorAll(".node").forEach((g) => { const on = g.dataset.id === id; g.classList.toggle("on", on); g.setAttribute("aria-pressed", String(on)); });
  svg.querySelectorAll(".wire").forEach((w) => w.classList.toggle("on", w.dataset.a === id || w.dataset.b === id));
  panel(id, stepNo ?? ORDER.indexOf(id));
}

function stop() { if (state.timer) { clearInterval(state.timer); state.timer = null; $("dg-play").textContent = "Follow a line through"; } }
function play() {
  if (state.timer) { stop(); return; }
  let i = 0;
  select(ORDER[0], 0);
  $("dg-play").textContent = "Pause";
  state.timer = setInterval(() => { i++; if (i >= ORDER.length) { stop(); return; } select(ORDER[i], i); }, 2600);
}

export function renderDiagram({ example, names } = {}) {
  if (example) state.eg = example;
  if (names) state.names = names;
  const host = $("blockdiagram"), W = 760, H = 432, s = document.createElementNS(NS, "svg");
  const INK = cssv("--ink"), INK2 = cssv("--ink-2"), SURF = cssv("--surface-2"), font = "Geist, system-ui, sans-serif", mono = "Geist Mono, ui-monospace, monospace";
  const fills = { copy: cssv("--copy-bg"), rule: cssv("--accent-soft"), probe: cssv("--probe-soft"), none: "none" };
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  host.replaceChildren();
  s.setAttribute("viewBox", `0 0 ${W} ${H}`); s.setAttribute("class", "dgsvg" + (state.on ? " sel" : ""));
  s.setAttribute("aria-label", "The model as a diagram. A log line goes through a tokenizer and a three-layer encoder. A two-layer decoder reads the encoder's output and writes the record, choosing each piece from known words or by pointing at the input; the copy head mixes the two. A schema constraint only lets through answers that fit the form. A separate relevance check reads the same encoder output and decides whether the record is reported. A LoRA adapter can attach to the encoder and the decoder. Records go to the API, tools, the site and the databases.");
  const mk = (t, a, txt, parent = s) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (txt != null) e.textContent = txt; parent.append(e); return e; };
  const defs = mk("defs", {}), head = mk("marker", { id: "ah", viewBox: "0 0 8 8", refX: 7, refY: 4, markerWidth: 9, markerHeight: 9, markerUnits: "userSpaceOnUse", orient: "auto" }, null, defs);
  mk("path", { d: "M0,0L8,4L0,8z", fill: INK2 }, null, head);
  // the copy head's three boxes share a frame
  mk("rect", { x: 10, y: 140, width: 272, height: 82, rx: 9, fill: "none", stroke: cssv("--copy-line"), "stroke-width": 1, "stroke-dasharray": "2 4" });
  mk("text", { x: 16, y: 135, "font-size": 10.5, "font-family": font, fill: cssv("--copy") }, "exact values come from the line itself");
  for (const [a, b, d, dash] of WIRES) {
    const main = !dash && !["rel"].includes(a) && b !== "rel";
    const p = mk("path", { d, class: "wire" + (main && !reduced ? " flow" : ""), stroke: INK2, "stroke-width": 1.4, fill: "none", "marker-end": "url(#ah)", ...(dash ? { "stroke-dasharray": "5 4" } : {}) });
    p.dataset.a = a; p.dataset.b = b;
    if (p.classList.contains("flow")) { mk("path", { d, stroke: INK2, "stroke-width": 1.4, fill: "none", opacity: 0.28 }); }
  }
  mk("text", { x: 576, y: 302, "text-anchor": "middle", "font-size": 10.5, "font-family": font, fill: INK2 }, "report it, or set it aside");
  const node = (id, x, y, w, h, label) => {
    const g = mk("g", { class: "node" + (state.on === id ? " on" : ""), tabindex: 0, role: "button", "aria-label": label, "aria-pressed": String(state.on === id) });
    g.dataset.id = id;
    g.addEventListener("click", () => { stop(); select(id); });
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); stop(); select(id); } });
    return g;
  };
  for (const [id, [x, y, w, h, title, sub, fill, dash]] of Object.entries(BOX)) {
    const g = node(id, x, y, w, h, SAY[id][0]);
    mk("rect", { class: "b", x, y, width: w, height: h, rx: 7, fill: fills[fill] ?? SURF, stroke: INK2, "stroke-width": 1.2, ...(dash ? { "stroke-dasharray": "5 3" } : {}) }, null, g);
    mk("text", { x: x + w / 2, y: y + (sub ? h / 2 - 3 : h / 2 + 4), "text-anchor": "middle", "font-size": 12.5, "font-weight": 620, "font-family": font, fill: INK }, title, g);
    if (sub) mk("text", { x: x + w / 2, y: y + h / 2 + 13, "text-anchor": "middle", "font-size": 10.2, "font-family": font, fill: INK2 }, sub, g);
  }
  // the record: drawn as the small form it is, so the result is the most visible thing on the page
  {
    const [x, y, w, h] = REC, g = node("rec", x, y, w, h, "Record"), rec = state.eg?.res.record || { sub: "camera", evt: "sensor_i2c_fail", dev: "imx766" };
    mk("rect", { class: "b", x, y, width: w, height: h, rx: 9, fill: cssv("--surface"), stroke: cssv("--accent"), "stroke-width": 2 }, null, g);
    mk("text", { x: x + 12, y: y + 19, "font-size": 12.5, "font-weight": 650, "font-family": font, fill: INK }, "Record", g);
    const rows = [["sub", rec.sub, false], ["evt", rec.evt, false], [rec.dev ? "dev" : "comp", rec.dev || rec.comp, true], ["code", rec.code, true]].filter((r) => r[1]).slice(0, 3);
    rows.forEach(([k, v, copied], i) => {
      const yy = y + 39 + i * 17;
      mk("text", { x: x + 12, y: yy, "font-size": 10.5, "font-family": mono, fill: INK2 }, k, g);
      if (copied) mk("rect", { x: x + 46, y: yy - 11, width: Math.min(w - 58, String(v).length * 6.6 + 8), height: 14, rx: 3, fill: fills.copy }, null, g);
      mk("text", { x: x + 50, y: yy, "font-size": 10.5, "font-family": mono, "font-weight": 600, fill: copied ? cssv("--copy-ink") : INK }, String(v).slice(0, 16), g);
    });
  }
  host.append(s);
  $("dg-play").onclick = play;
  if (state.on) panel(state.on, ORDER.indexOf(state.on)); else select("log", 0);
}

// ---- the record as chips ---------------------------------------------------------------------------------------
export function renderFields(model, names, KEYS) {
  const host = $("fieldgrid"), detail = $("fielddetail"), enums = model.schema.enums;
  const ex = { comp: "Camera3-Device", code: "-110", dev: "imx766", codec: "hevc", res: "3840x2160", fps: "60", ms: "850", n: "17" };
  host.replaceChildren();
  const show = (k, btn) => {
    host.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
    const isEnum = !!enums[k];
    detail.replaceChildren(el("b", "", names[k] || k), el("span", "tag " + (isEnum ? "enum" : "copy"), isEnum ? "picked from a list" : "copied from the log"), el("br"),
      model.field_doc[k] + (["sub", "sev", "evt"].includes(k) ? ". Always present. " : ". Present when the log states it. "),
      isEnum ? (k === "evt" ? `One of ${enums.evt.length} kinds of failure, six for each part of the device, for example ${enums.evt.filter((_, i) => i % 6 === 0).join(", ")}.` : `Allowed values: ${enums[k].join(", ")}.`) : `For example ${ex[k]}.`);
  };
  for (const k of KEYS) {
    const b = el("button", "fchip" + (["sub", "sev", "evt"].includes(k) ? " req" : "")), isEnum = !!enums[k];
    b.type = "button"; b.setAttribute("aria-pressed", "false");
    b.append(el("code", "", k), el("span", "", names[k] || k), el("span", "tag " + (isEnum ? "enum" : "copy"), isEnum ? "list" : "copy"));
    b.addEventListener("click", () => show(k, b));
    host.append(b);
  }
}
