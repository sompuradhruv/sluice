// Guide layer: plain-language help on top of the site.
//   - "i" marks: a small button next to a term opens a short explanation (INFO below);
//   - a guided tour: ten stops, each with a sentence or two to say;
//   - Back / Next buttons under every page, in the tour's order;
//   - long paragraphs are folded to three lines with a "Read more" button;
//   - a glossary page built from the same explanations.
// Nothing here changes what the model or the charts do.

const $ = (id) => document.getElementById(id);
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };

// key -> [term, explanation in plain words]
export const INFO = {
  log: ["Log line", "A line of text a device writes when something happens inside it. Engineers read thousands of these to find out what went wrong."],
  incident: ["Incident", "One failure reported in a log, for example a camera sensor that did not answer. Sluice turns each incident into one record."],
  record: ["Record", "The small form Sluice fills in for one incident: which part of the device, how serious, what kind of failure, and details such as an error code. Values shown in amber were copied straight from the log text."],
  extract: ["Extracting a record", "Reading a log line and filling in the form. Press the button to run the model on the text in the box."],
  sub: ["Subsystem", "The part of the device the incident belongs to: camera, video codec, display or audio."],
  sev: ["Severity", "How serious the line says it is: warning, error or fatal."],
  comp: ["Component", "The piece of software that wrote the line. It is copied from the log, never guessed."],
  evt: ["Event type", "What kind of failure it is, picked from a fixed list. For example sensor_i2c_fail means the camera sensor did not answer."],
  code: ["Error code", "The number the software reported with the failure, such as -110. It is copied from the log."],
  dev: ["Device", "The hardware part involved, such as the name of a camera sensor. It is copied from the log."],
  encoder: ["Encoder", "Reads the input log and turns it into information the model can understand. Think of it as the part that reads the message."],
  decoder: ["Decoder", "Uses what the encoder learned to generate the structured record, one piece at a time."],
  copyhead: ["Copy head", "Helps the model copy exact values, such as device names and error codes, directly from the original log instead of spelling them from memory."],
  constraint: ["Schema constraint", "A set of rules that controls what the model is allowed to output. For example, it prevents invalid event types and makes sure copied values come from the input. It does not guarantee that the model chose the correct meaning."],
  gate: ["Relevance gate", "Checks whether a log line looks like an incident Sluice knows how to handle. In whole-log mode, records from lines that fail the check are set aside instead of reported."],
  confidence: ["Confidence", "Indicates how certain the extractor is about the record it produced. A confident prediction can still be wrong."],
  relevance: ["Relevance score", "Estimates whether a log line belongs to the type of incidents Sluice handles. It is different from the extractor's confidence in its output."],
  vocab: ["Vocabulary softmax", "Helps the decoder choose the next token from its known vocabulary."],
  attention: ["Attention", "Helps the model focus on the most useful parts of the input while generating an output."],
  kvcache: ["Key/value cache", "Saves attention information from earlier output steps so the decoder can reuse it instead of calculating everything again. This can make generation faster."],
  lora: ["LoRA adapter", "A small set of additional trainable weights that teaches the existing model a new task without changing its original weights."],
  adapter: ["Audio adapter", "A LoRA adapter that teaches the model a fourth area, audio. Switch it on for audio lines; switch it off and the model is exactly what it was."],
  replay: ["Replay", "Mixes examples from previously learned tasks into new training so the model does not forget what it already knows."],
  forgetting: ["Catastrophic forgetting", "When training a model on a new task causes it to lose abilities it previously learned."],
  enumfield: ["Enum field", "A field whose value must come from a predefined list. For example, sub must be a known subsystem."],
  copyfield: ["Copy field", "A field whose value is copied directly from the input, such as an error code or device name."],
  parameters: ["Parameter", "A learned number inside the neural network. The model adjusts these numbers during training to improve its predictions."],
  int8: ["INT8 quantization", "Stores most model weights using 8-bit numbers instead of 32-bit numbers. This makes the model smaller, usually with little change in accuracy."],
  latency: ["Latency", "How long the model takes to process one request and return a result."],
  wholelog: ["Whole-log mode", "Processes a log file one line at a time. Only lines at warning level or worse are examined. The relevance gate filters unrelated lines, and the remaining lines each produce an incident record."],
  synthetic: ["Generated data", "Log messages created for training and testing rather than collected from an actual device. They let us control the examples, but may not capture all the patterns found in real logs."],
  shift: ["Distribution shift", "When the data a model encounters in real use is different from the data it was trained on. This is one reason Sluice struggles with real Android logs."],
  falsealarm: ["False alarm", "An unrelated log line that the relevance gate incorrectly keeps as an incident. Also called a false positive."],
  missed: ["Missed incident", "A real incident that the relevance gate incorrectly rejects. Also called a false negative."],
  exact: ["Exact match", "The percentage of records where every predicted field matches the correct labelled record."],
  heldout: ["Held-out wording", "Log messages written in wording or templates that were kept out of training. This tests whether Sluice can handle unfamiliar ways of describing a failure."],
  baseline: ["Baseline", "A simpler approach used as a comparison to see whether the new model actually improves performance. Here it is a hand-written program of patterns and keyword rules."],
  valid: ["Schema-valid", "An output that follows the required record structure and allowed values. A valid record can still describe the wrong incident."],
  invented: ["Invented value", "A value in a copied field that does not appear in the original log message. Spaces are ignored in this check."],
  coverage: ["Coverage", "The percentage of incidents that the local model handles instead of passing them to a larger model or another system."],
  cascade: ["Cascade", "When Sluice handles a request first and sends uncertain predictions to a larger model or another system for help. Also called escalation."],
  runwhere: ["Where the model runs", "\"The API server\" sends the text to this project's backend. \"This tab only\" runs the same model inside your browser, so the text never leaves your computer. Both give the same record."],
  mode: ["One incident or a whole file", "\"One incident\" reads the few lines you paste. \"Whole log file\" goes through a complete log, looks at every warning and error, and lists the incidents it finds."],
  threshold: ["Threshold", "The cut-off score. It was chosen so that 95 in 100 known incidents pass."],
  tokens: ["Tokens", "Models read text in small pieces called tokens: a word, part of a word or a number. Highlighted pieces are the ones that ended up in the record."],
  copyshare: ["Copy share", "For each piece of the answer, how much of it was copied from the input rather than recalled from memory. Values such as error codes should be copied almost entirely."],
  indist: ["Familiar wording", "Test incidents written in the same kinds of wording as the training data, with new values. The easy test, also called in distribution."],
  heldfinal: ["Held-out, final", "Test incidents whose wording, component names and device families the model never saw in training. This set was written before the final model was trained and scored once. It is the number to trust."],
  deva: ["Held-out, dev A", "An earlier held-out set of free rewordings, and the hardest one. It was read during error analysis, so it is a development set, not a clean test."],
  devb: ["Held-out, dev B", "An earlier held-out set of plain rewordings. It was also read during error analysis."],
  noisy: ["Noisy", "Familiar incidents with typos, capital letters and a few unrelated lines mixed in, to see whether the model is thrown off."],
  sluice: ["Sluice", "This project's own model: a small transformer written and trained from scratch, about 1.3 million learned numbers."],
  llm: ["LLM", "Large language model: the kind of AI behind chat assistants, trained on a very large amount of general text. The one measured here is small for its kind and still hundreds of times larger than Sluice."],
  llmprompted: ["LLM, prompted", "The pretrained language model given only written instructions and two examples, with no training on this task."],
  llmft: ["LLM, fine-tuned", "The same pretrained language model after a short training run on this project's examples."],
  finetune: ["Fine-tuning", "Continuing the training of an existing model on new examples so that it learns one specific task. Full fine-tuning changes every weight."],
  pretrained: ["Pretrained", "Already trained on a very large amount of general text before it sees this task. That prior knowledge is why it copes better with wording it has not seen."],
  interval: ["95% interval", "A range showing how much a score could move if a different sample of test incidents had been drawn. When a difference's range does not include zero, the difference is unlikely to be chance."],
  gpu: ["GPU", "A graphics processor. Large AI models need one to answer at a useful speed. Sluice does not."],
  transformer: ["Transformer", "The kind of neural network behind modern language models. It looks at all pieces of the input at once and learns which ones matter for each piece of the answer."],
  precision: ["Precision and recall", "Precision: of the incidents it reported, the share that were real. Recall: of the real incidents, the share it found."],
  auroc: ["AUROC", "A score from 0.5 (no better than guessing) to 1.0 (perfect) for how well a number separates two groups, here incidents from unrelated lines."],
  evaldb: ["Evaluation database", "One file that holds every labelled example, every experiment's settings and every single prediction. The numbers on this site are questions asked of that file."],
  livedb: ["Live database", "A database behind the API. It notes each request without keeping its text, and stores the records that visitors confirm or correct so they can become new training examples."],
  sql: ["SQL", "The standard language for asking a database questions. You can run your own here."],
  api: ["API", "A web address other programs can call to use the model, without a person or a web page in between."],
  mcp: ["MCP server", "A standard way to offer a tool to AI assistants. With it, an assistant can ask Sluice to read a log instead of reading megabytes of text itself."],
  ablation: ["Ablation", "Taking one part out of the system and measuring again, to see how much that part matters."],
  seed: ["Seed", "A number that fixes the random choices in a training run. Repeating a run with other seeds shows how much of a result is luck."],
  refit: ["Refitting the gate", "Fitting the gate again with extra examples: here about a thousand lines from a real phone log, marked as \"not a multimedia failure\"."],
  knownkind: ["A kind Sluice knows", "Sluice can only name the kinds of failure on its list: 18, or 24 with the audio add-on. A real failure of any other kind is outside what it can report."],
  reallog: ["Real log", "A log recorded on an actual phone, here from the public Loghub collection, as opposed to the generated logs the model was trained on."],
};

// One explanation per page, behind the "Explain this page" button: what is on screen and what it means.
export const PAGES = {
  "try": ["This page: try it", "Here the model runs for real. Pick an example and press Extract record: the form on the right fills in. Amber values were copied from the text, so edit a number in the text and extract again to see the record follow. \"Whole log file\" reads a complete log and lists the failures it finds."],
  "results": ["This page: results", "Each card is one finding, with its main number. Open a card for the chart and a short explanation; the full tables are inside, one click further."],
  "results/accuracy": ["This page: accuracy", "How often every field of a record is right. The first bar is wording the model has seen, the second is wording it has not, and the third is a hand-written rule program on the same new wording. The second bar is the honest number."],
  "results/real": ["This page: a real phone's log", "The hardest test. Everything else is measured on generated logs; here the model reads a real phone's log of over 1.5 million lines. It raised false alarms, real examples fixed part of that, and it found none of the real failures of a kind it knows."],
  "results/llm": ["This page: against a language model", "The same test given to a pretrained language model hundreds of times larger. After a short training run it is clearly more accurate than Sluice on new wording, and it needs a GPU. Below that: using both, with the small model answering first."],
  "results/size": ["This page: size and speed", "How big the model is, how fast it answers and how long it took to train. Each speed says which machine it was measured on."],
  "results/audio": ["This page: adding audio", "A new area, audio, was added without retraining the model: a small add-on, called a LoRA adapter, trained on 800 examples. The bars compare it with retraining everything."],
  "results/limits": ["This page: limits", "What the project cannot do, stated plainly. Open a line for the detail and the numbers."],
  "how": ["This page: how it works", "The diagram follows one log line through the model. Select a box to read what it does. Two ideas matter most: values are copied from the text instead of spelled from memory, and a rule checker only lets through answers that fit the form."],
  "data/evaluation": ["This page: the evaluation database", "Every labelled example, every experiment and every single prediction is in one database. Pick a question and the answer is worked out from it on the spot. The SQL behind each answer is one click away."],
  "data/live": ["This page: the live database", "The database behind the live API. It counts requests without keeping their text, and stores the records that visitors confirmed or corrected, so that they can become training examples."],
  "api": ["This page: the API", "How other programs use the model: they send text to a web address and get the record back. The button makes a real request with whatever is in the Try it box."],
};

// Text that marks a term wherever it appears as a table header, a heading or a label.
const BY_TEXT = {
  "exact match": "exact", "in distribution": "indist", "held-out, final": "heldfinal", "held-out, dev a": "deva", "held-out, dev b": "devb", "noisy": "noisy",
  "classical baseline": "baseline", "baseline": "baseline", "sluice": "sluice", "llm, prompted": "llmprompted", "llm, fine-tuned": "llmft", "fine-tuned llm": "llmft",
  "valid records, fine-tuned llm": "valid", "invented values, fine-tuned llm": "invented", "difference, points (95% interval)": "interval",
  "kept by the gate": "gate", "highest relevance score": "relevance", "relevance": "relevance", "whole-log mode": "wholelog",
  "first gate kept": "gate", "refitted gate kept": "refit", "gate kept": "gate", "kind, by reading": "knownkind", "hand over to the llm when sluice's confidence is": "cascade",
  "the fix: show the gate real lines": "refit", "schema-valid": "valid", "invented value": "invented", "gate": "gate",
  "severity": "sev", "subsystem": "sub", "event": "evt", "component": "comp", "code": "code", "device": "dev",
  "sub": "sub", "sev": "sev", "comp": "comp", "evt": "evt", "dev": "dev", "parameters": "parameters",
  "record": "record", "log input": "log", "input tokens": "tokens", "output tokens": "copyshare", "schema constraint": "constraint", "audio adapter": "adapter",
};

// ---- "i" marks -------------------------------------------------------------------------------------------
let pop, popFor = null;
const explain = el("button", "explain");
explain.type = "button"; explain.append(el("span", "ei", "i"), "Explain this page"); explain.setAttribute("aria-expanded", "false");
function closePop() { if (pop) pop.hidden = true; if (popFor) popFor.setAttribute("aria-expanded", "false"); popFor = null; }
function openPop(btn) {
  const [term, text] = INFO[btn.dataset.key] || PAGES[btn.dataset.key];
  pop.replaceChildren(el("b", "", term), el("p", "", text));
  pop.hidden = false;
  const r = btn.getBoundingClientRect(), w = Math.min(320, innerWidth - 24);
  pop.style.width = w + "px";
  const left = Math.max(12, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 12));
  const below = r.bottom + 8 + pop.offsetHeight < innerHeight || r.top < pop.offsetHeight + 16;
  pop.style.left = left + scrollX + "px";
  pop.style.top = (below ? r.bottom + 8 : r.top - pop.offsetHeight - 8) + scrollY + "px";
  popFor = btn; btn.setAttribute("aria-expanded", "true");
}
function mark(host, key) {
  if (!INFO[key] || host.dataset.i) return;
  host.dataset.i = "1";
  const b = el("button", "i", "i");
  b.type = "button"; b.dataset.key = key; b.setAttribute("aria-label", "What is: " + INFO[key][0]); b.setAttribute("aria-expanded", "false");
  const hint = host.matches(".lbl") && host.querySelector(":scope > span");   // a label's grey hint stays at the far end; the mark sits by the label
  if (hint) hint.before(b); else host.append(" ", b);
}
function annotate(root) {
  root.querySelectorAll("[data-info]").forEach((h) => mark(h, h.dataset.info));
  root.querySelectorAll("th, h2, h3, dt, .lbl, .switch > span").forEach((h) => {
    if (h.dataset.i || h.closest(".pop, #glossary, #tourbar, .dg-panel, #found, #dbout, #cmp")) return;
    const own = [...h.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ").trim().toLowerCase();   // its own words, not a nested hint
    const key = BY_TEXT[own] || BY_TEXT[h.textContent.trim().toLowerCase()] || (own.startsWith("exact match") ? "exact" : own.startsWith("invented values") ? "invented" : null);
    if (key) mark(h, key);
  });
}

// ---- long paragraphs: three lines and a "Read more" button --------------------------------------------------
function fold(root) {
  root.querySelectorAll(".view p").forEach((p) => {
    if (p.dataset.f || p.closest("#v-home, details, .notice, figure, .play, form, #glossary, .keep, .dg-panel, .xp, .chartcard, .way") || p.id === "via" || p.id === "privacy") return;
    if (p.textContent.length < 300) return;
    p.dataset.f = "1"; p.classList.add("fold");
    const b = el("button", "more", "Read more");
    b.type = "button";
    b.onclick = () => { const open = p.classList.toggle("open"); b.textContent = open ? "Show less" : "Read more"; };
    p.after(b);
  });
}

// ---- the tour, and Back / Next --------------------------------------------------------------------------------
export const STOPS = [
  ["home", "What it is", "Engineers read thousands of log lines to find what broke. This tool reads them and fills in a small form for each failure."],
  ["try", "See it work", "I paste a raw log line and press Extract. The amber values are copied straight from the text, not spelled from memory. Changing the error code in the text changes it in the record."],
  ["results/accuracy", "How often it is right", "On familiar wording it is right almost every time. On wording it has never seen it is right about seven times in ten, which beats a hand-written rule program."],
  ["results/real", "A real phone's log, and where it fails", "I ran it on a real phone log of over 1.5 million lines. It raised false alarms, and real examples fixed part of that. It found none of the real failures it knows by name, and most are kinds I never taught it."],
  ["results/llm", "Against a much bigger AI model", "I fine-tuned a language model hundreds of times larger on the same examples. It is more accurate on new wording, every time I trained it, but it needs a GPU. Used together on familiar input, mine hands over about one request in ten."],
  ["results/audio", "Teaching it something new", "To add audio I did not retrain the model. I trained a small add-on, called a LoRA adapter, on 800 examples, and it came within a fraction of a point of retraining everything."],
  ["results/size", "Small and fast", "The whole model is 1.3 megabytes and answers in about a hundredth of a second on an ordinary processor. It trained in under half an hour without a GPU."],
  ["how", "How it works", "A small transformer reads the line. A copy head points at values in the text, a rule checker keeps every answer in the right format, and a separate check decides whether the line is one of its own."],
  ["data/evaluation", "Every number can be checked", "All examples, experiments and predictions are in one database, and this page lets anyone question it. A second database behind the API collects corrections."],
  ["results/limits", "What it cannot do", "The training data is generated, not real, and a bigger model beats it on accuracy. The limits are written down, with numbers."],
];
let current = "home", lastStop = 0, touring = false;      // the page that is open, as the app's router resolved it
const here = () => current;
const stopOf = (route) => STOPS.findIndex(([r]) => r === route);
function renderTour() {
  const bar = $("tourbar"), i = stopOf(here());
  document.body.classList.toggle("touring", touring);
  bar.hidden = !touring;
  if (!touring) return;
  const k = i < 0 ? lastStop : i, [, title, say] = STOPS[k];
  $("tour-n").textContent = `Stop ${k + 1} of ${STOPS.length}`;
  $("tour-t").textContent = title; $("tour-s").textContent = say;
  $("tour-back").disabled = k === 0;
  $("tour-next").textContent = k === STOPS.length - 1 ? "Finish" : "Next";
}
function go(delta) {
  const at = stopOf(here()), i = at < 0 ? lastStop : at, k = at < 0 && delta > 0 ? i : i + delta;   // off the route: Next returns to the stop you left
  if (k >= STOPS.length) { touring = false; renderTour(); location.hash = "#/home"; return; }
  location.hash = "#/" + STOPS[Math.max(0, k)][0];
}
function renderPager() {
  const p = $("pager"), i = stopOf(here());
  p.replaceChildren();
  if (i < 0) return;
  const link = (k, label, cls) => { const a = el("a", "btn " + cls, `${label}: ${STOPS[k][1]}`); a.href = "#/" + STOPS[k][0]; return a; };
  p.append(i > 0 ? link(i - 1, "Back", "ghost") : el("span"), i < STOPS.length - 1 ? link(i + 1, "Next", "") : el("span"));
}

// ---- glossary page ------------------------------------------------------------------------------------------
function renderGlossary() {
  const host = $("glossary");
  if (!host || host.childElementCount) return;
  const dl = el("dl", "gloss");
  for (const [term, text] of Object.values(INFO).sort((a, b) => a[0].localeCompare(b[0]))) dl.append(el("dt", "", term), el("dd", "", text));
  host.append(dl);
}

export function setupGuide() {
  pop = el("div", "pop"); pop.hidden = true; pop.setAttribute("role", "note"); document.body.append(pop);
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button.i, button.explain");
    if (b) { e.preventDefault(); e.stopPropagation(); if (popFor === b) closePop(); else { closePop(); openPop(b); } return; }
    if (!e.target.closest(".pop")) closePop();
  }, true);
  addEventListener("keydown", (e) => {
    if (e.key === "Escape") closePop();
    if (touring && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "")) { if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); }
  });
  addEventListener("resize", closePop);
  for (const id of ["tour-start", "tour-btn"]) $(id)?.addEventListener("click", () => { touring = true; if (stopOf(here()) !== 0) location.hash = "#/home"; renderTour(); });
  $("tour-next").onclick = () => go(1); $("tour-back").onclick = () => go(-1);
  $("tour-end").onclick = () => { touring = false; renderTour(); };
  // tables and paragraphs are filled in after data loads: mark and fold whatever appears
  const main = $("main");
  let queued = false;
  const pass = () => { queued = false; obs.disconnect(); annotate(main); fold(main); obs.observe(main, { childList: true, subtree: true }); };
  const obs = new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(pass); } });
  pass();
  renderGlossary();
  onRoute();
}
export function onRoute(view, sub) {
  if (view) current = sub ? `${view}/${sub}` : view;
  const i = stopOf(current);
  if (i >= 0) lastStop = i;
  closePop(); renderTour(); renderPager();
  // "Explain this page" sits under the title of whichever page is open
  explain.dataset.key = current; explain.hidden = !PAGES[current];
  const head = document.querySelector(`.view[data-view="${current.split("/")[0]}"] .vh`);
  if (head && PAGES[current]) head.append(explain);
}
