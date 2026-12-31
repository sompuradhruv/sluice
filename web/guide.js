// Guide layer: plain-language help on top of the site.
//   - "i" marks: a small button next to a term opens a short explanation (INFO below);
//   - one "i" beside each page title says what the page shows (PAGES below);
//   - a guided tour: nine stops, each with a sentence or two to say.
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
  ablation: ["Take a part out", "Switch a part off to see what it is for. Two models were trained, with and without the copy head, and each was tested with and without the schema constraint. The bars show the measured result of the version you select, on new wording."],
  secondop: ["A second opinion", "A general language model, hosted by another company, reads the same text. It was not part of the measured tests and it can be wrong. Its answer is checked against the form and the text before it is shown. Your text is sent to that service."],
  askdata: ["Ask in your own words", "A hosted language model turns your question into a database query. The query runs read-only on the test results, and View SQL shows exactly what was asked. The model can misread a question, so check the query. Your question is sent to that service."],
  loop: ["From a fix to training data", "When a visitor confirms or fixes a record on Try it, it is checked against the form and the text, then stored here. One command exports the stored records as new training examples."],
  seed: ["Seed", "A number that fixes the random choices in a training run. Repeating a run with other seeds shows how much of a result is luck."],
  refit: ["Refitting the gate", "Fitting the gate again with extra examples: here about a thousand lines from a real phone log, marked as \"not a multimedia failure\"."],
  knownkind: ["A kind Sluice knows", "Sluice can only name the kinds of failure on its list: 18, or 24 with the audio add-on. A real failure of any other kind is outside what it can report."],
  reallog: ["Real log", "A log recorded on an actual phone, here from the public Loghub collection, as opposed to the generated logs the model was trained on."],
};

// One explanation per page, behind the "i" beside its title: what is on screen and what it means.
export const PAGES = {
  "try": ["Try it", "The model runs here for real. Pick an example, or type: the record follows as you edit. Amber values were copied from the text. Watch it write replays the answer one piece at a time. You vs Sluice is a five-line guessing game against the model."],
  "results": ["Results", "Each card is one finding with its main number. Open a card for the chart."],
  "results/accuracy": ["Accuracy", "How often every field of a record is right. Familiar wording is the easy test. New wording, which the model never saw in training, is the honest one. The rule program is a hand-written set of patterns given the same new wording."],
  "results/real": ["A real phone's log", "The hardest test. Everything else is measured on generated logs; here the model reads a real phone's log of over 1.5 million lines. It raised false alarms, real examples fixed part of that, and it found none of the real failures of a kind it knows."],
  "results/llm": ["Against a language model", "The same test given to a pretrained language model hundreds of times larger. After a short training run it is clearly more accurate on new wording, and it needs a GPU. The slider shows the two used together: Sluice answers first and hands over the answers it is least sure about. On familiar wording, handing over about one request in ten is enough to match the big model."],
  "results/size": ["Size and speed", "How big the model is, how fast it answers and how long it took to train. One speed was measured on the machine that built the project; the other is measured on your device as you read."],
  "results/audio": ["Adding audio", "A new area, audio, was added without retraining the model: a small add-on, called a LoRA adapter, trained on 800 examples. It is compared with retraining everything."],
  "how": ["How it works", "The diagram follows one log line through the model. Select a box to read what it does. Two ideas matter most: values are copied from the text instead of spelled from memory, and a rule checker only lets through answers that fit the form. Switch either off to see what it is worth."],
  "data/evaluation": ["The test results database", "Every labelled example, every experiment and every single prediction is in one database. Each button asks it a question and the answer is worked out on the spot. You can also ask in your own words. View SQL shows the query and lets you write your own."],
  "data/live": ["Live requests", "The database behind the live API. It counts requests without keeping their text, and stores the records that visitors confirmed or corrected, so that they can become training examples."],
  "api": ["The API", "How other programs use the model: they send text to a web address and get the record back. The button makes a real request with whatever is in the Try it box."],
};

// Text that marks a term wherever it appears as a table header, a heading or a label.
const BY_TEXT = {
  "record": "record", "log input": "log", "schema constraint": "constraint", "audio adapter": "adapter",
  "severity": "sev", "subsystem": "sub", "event": "evt", "component": "comp", "error code": "code", "device": "dev",
};

// ---- "i" marks -------------------------------------------------------------------------------------------
let pop, popFor = null;
const pageBtn = el("button", "i", "i");
pageBtn.type = "button"; pageBtn.setAttribute("aria-label", "About this page"); pageBtn.setAttribute("aria-expanded", "false");
function closePop() { if (pop) pop.hidden = true; if (popFor) popFor.setAttribute("aria-expanded", "false"); popFor = null; }
function openPop(btn) {
  const [term, text] = btn.dataset.page ? PAGES[btn.dataset.page] : INFO[btn.dataset.key];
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
  host.append("\u00a0", b);   // the mark stays on the line of the word it explains
}
function annotate(root) {
  root.querySelectorAll("[data-info]").forEach((h) => mark(h, h.dataset.info));
  root.querySelectorAll("th, h3, dt, .lbl, .switch > span").forEach((h) => {
    if (h.dataset.i || h.closest(".pop, #tourbar, .dg-panel, #found, #dbout, #ans-table, #cmp, #game, #w-body, #intro, #so")) return;
    const own = [...h.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ").trim().toLowerCase();
    const key = BY_TEXT[own] || BY_TEXT[h.textContent.trim().toLowerCase()];
    if (key) mark(h, key);
  });
}

// ---- the tour ---------------------------------------------------------------------------------------------
export const STOPS = [
  ["home", "What it is", "Engineers read thousands of log lines to find what broke. This tool reads them and fills in a small form for each failure."],
  ["try", "See it work", "I paste a raw log line and the record follows as I type. The amber values are copied straight from the text, not spelled from memory. Watch it write replays the answer one piece at a time."],
  ["results/accuracy", "How often it is right", "On familiar wording it is right almost every time. On wording it has never seen it is right about seven times in ten, which beats a hand-written rule program."],
  ["results/real", "A real phone's log, and where it fails", "I ran it on a real phone log of over 1.5 million lines. It raised false alarms, and real examples fixed part of that. It found none of the real failures it knows by name, and most are kinds I never taught it."],
  ["results/llm", "Against a much bigger AI model", "I fine-tuned a language model hundreds of times larger on the same examples. It is more accurate on new wording, every time I trained it, but it needs a GPU. The slider shares the work: mine answers first and hands over what it is least sure about."],
  ["results/audio", "Teaching it something new", "To add audio I did not retrain the model. I trained a small add-on, called a LoRA adapter, on 800 examples, and it came within a fraction of a point of retraining everything."],
  ["results/size", "Small and fast", "The whole model is 1.3 megabytes and answers in about a hundredth of a second on an ordinary processor. It trained in under half an hour without a GPU."],
  ["how", "How it works", "A small transformer reads the line. A copy head points at values in the text, a rule checker keeps every answer in the right format, and a separate check decides whether the line is one of its own. Switch a part off and the score drops."],
  ["data/evaluation", "Every number can be checked", "All examples, experiments and predictions are in one database. Each button asks it a question and shows the answer."],
];
let current = "home", lastStop = 0, touring = false;      // the page that is open, as the app's router resolved it
const stopOf = (route) => STOPS.findIndex(([r]) => r === route);
function renderTour() {
  const bar = $("tourbar"), i = stopOf(current);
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
  const at = stopOf(current), i = at < 0 ? lastStop : at, k = at < 0 && delta > 0 ? i : i + delta;   // off the route: Next returns to the stop you left
  if (k >= STOPS.length) { touring = false; renderTour(); location.hash = "#/home"; return; }
  location.hash = "#/" + STOPS[Math.max(0, k)][0];
}

export function setupGuide() {
  pop = el("div", "pop"); pop.hidden = true; pop.setAttribute("role", "note"); document.body.append(pop);
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button.i");
    if (b) { e.preventDefault(); e.stopPropagation(); if (popFor === b) closePop(); else { closePop(); openPop(b); } return; }
    if (!e.target.closest(".pop")) closePop();
  }, true);
  addEventListener("keydown", (e) => {
    if (e.key === "Escape") closePop();
    if (touring && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "")) { if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); }
  });
  addEventListener("resize", closePop);
  for (const id of ["tour-start", "tour-btn"]) $(id)?.addEventListener("click", () => { touring = true; if (stopOf(current) !== 0) location.hash = "#/home"; renderTour(); });
  $("tour-next").onclick = () => go(1); $("tour-back").onclick = () => go(-1);
  $("tour-end").onclick = () => { touring = false; renderTour(); };
  // labels are filled in after data loads: mark whatever appears
  const main = $("main");
  let queued = false;
  const pass = () => { queued = false; obs.disconnect(); annotate(main); obs.observe(main, { childList: true, subtree: true }); };
  const obs = new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(pass); } });
  pass();
  onRoute();
}
export function onRoute(view, sub) {
  if (view) current = sub ? `${view}/${sub}` : view;
  const i = stopOf(current);
  if (i >= 0) lastStop = i;
  closePop(); renderTour();
  // the "i" beside the title of whichever page is open
  const h1 = document.querySelector(`.view[data-view="${current.split("/")[0]}"] .vh h1`);
  pageBtn.hidden = !PAGES[current] || !h1;
  pageBtn.dataset.page = current;
  if (h1 && PAGES[current]) h1.append(pageBtn);
}
