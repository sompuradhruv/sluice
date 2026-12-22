# Interview guide

This file is for you, not for the repository's readers. Delete it or keep it
out of the public repo if you prefer.

## Before anything else

An interviewer will open a file and ask "why is this line here?". The project
only helps you if you can answer. Budget a few evenings to:

1. Read `tokenizer.py`, `model.py`, `constrain.py` and `decode.py` top to
   bottom (about 500 lines together). Everything else is plumbing.
2. Run `./scripts/run_experiments.sh` yourself once and watch the numbers come
   out.
3. Change something and re-measure. Suggestions are at the end; one change you
   made and can explain is worth more than the whole repo.

If you are asked how you built it, say what is true, including that you used an
AI assistant. Interviewers care much more about whether you understand and can
extend the work than about who typed it, and a mismatch between your claims and
your answers is the one thing that reliably sinks a candidate.

## The 60-second version

> Multimedia teams read logs all day. I built a tool that turns a raw log
> incident into a typed record: subsystem, severity, event type, error code,
> device, resolution and so on. It is a {{params_m}} M-parameter transformer I
> wrote and trained from scratch, small enough to run in the browser, so
> proprietary logs never leave the machine. Two things make it trustworthy: a
> copy mechanism, so values like error codes are pointed at rather than
> recalled, and a constrained decoder, so the output is always schema-valid and
> a value that is not in the log cannot be produced. It gets
> {{pct:base.test_id.exact}} exact match in distribution and
> {{pct:base.test_final.exact}} on a held-out set of phrasing, component names
> and device families it never saw; without the copy mechanism the same model
> gets {{pct:nocopy.test_final.exact}} there. When a new team shows
> up, I add their subsystem with a {{kb:lora-ff-r8.update_bytes_fp32}} kB LoRA
> adapter instead of retraining. It also reads whole log files: a small probe
> on the encoder decides which error lines are incidents it knows and which
> belong to someone else. Everything I measured is in one SQLite database
> that the site lets you query. The site is the front end of an API I
> deployed, with a PostgreSQL database behind it that logs requests and
> collects the records people confirm or fix, so corrections flow back into
> the training data.

## How it maps to the job description

| The posting says | Where it is in the project |
|---|---|
| "Understand the problem statements and define potential LLM-based solutions" | `docs/DESIGN.md` sections 1–3: requirements, six candidate approaches, why this one; cascade to a large LLM in `llm.py` |
| "Perform literature survey of existing state-of-the-art" | `docs/LITERATURE.md`: 23 verified references, each with what was taken and what was rejected |
| "Identify, implement and test software solutions" | `sluice/` (about 2,000 lines of Python), `tests/` (pytest + JS parity) |
| "Create and maintain database used for training, evaluation and testing" | `artifacts/sluice.db`, `sluice/schema.sql`, `sluice/db.py`; metrics are SQL views; live SQL console on the site |
| "Make the solution available to other teams by integrating it into frameworks for AI applications" | REST (`api.py`), MCP server (`mcp_server.py`), LangChain tool (`langchain_tool.py`), CLI; live API on a free host |
| "Prepare summaries, presentations and documentation" | The datasheet site, README, design doc, results doc |
| "Framework definition: problem understanding, literature survey, selection of algorithm" | DESIGN.md section 3 options table |
| "Tool development: implementation, verification, deployment" | Verification = tests + three runtimes held to the same tokens + ablations (copy head, constraint, int8) + bootstrap intervals; deployment = static site on GitHub Pages, NumPy API on Render (`docs/DEPLOY.md`) |
| "NN fine tuning: optimization of NN parameters and configuration" | `finetune.py`: sweep over LoRA rank, placement, learning rate, label budget; full fine-tune comparison |
| "Proficiency in Python", "Machine Learning/Deep Learning", "LLM and transformer-based architectures" | Transformer, attention, copy head, LoRA, BPE, training loop all written out by hand |
| "Multimedia Software team" | Camera / codec / display / audio incidents; open-source Android and mainline Linux component names |

## Numbers to know cold

{{table:cheatsheet}}

## The story to tell (it is true, and it is the best part)

Three iterations, same architecture, every fix on the data side, every
diagnosis from a SQL query over stored predictions.

1. **First run looked great and wasn't.** {{pct:base-iter1.test_id.exact}} in
   distribution, {{pct:base-iter1.test_ood.exact}} on held-out phrasing. Event
   F1 on held-out templates was {{pct:base-iter1.test_ood.evt_f1}}. Five
   templates per event: the model had memorised sentence shapes.
2. **Fix: fragment-composed training messages**, variable context length,
   token dropout. Cue phrases use training vocabulary only, and a unit test
   enforces it so the fix cannot leak test wording. Noisy input went from
   {{pct:base-iter1.test_noisy.exact}} to {{pct:base-iter2.test_noisy.exact}}.
3. **Second held-out set, second surprise.** On plain rewordings (dev B) the
   model scored {{pct:base-iter2.test_fresh.exact}} and my own regex baseline
   scored 81.1%. One GROUP BY found it: component names seen in training were
   copied {{pct:base-iter2.test_fresh.comp_acc_seen_names}} correctly, held-out
   names {{pct:base-iter2.test_fresh.comp_acc_held_out_names}}. Numbers were
   sampled in training, so the model learned to copy them. Names came from a
   list of seventeen, so it memorised them.
4. **Fix: sample the names too.** A third of component names are random
   strings; device names are drawn per incident.
5. **I had now read both held-out sets, so neither was a test set any more.**
   I wrote a third (templates, component names and device families), before
   training the final model, and scored it once:
   {{pct:base.test_final.exact}} against {{pct:baseline.test_final.exact}} for
   the baseline.
6. **I know what is still broken and why.** On free paraphrase (dev A) it is
   at {{pct:base.test_ood.exact}}. A model with no pretraining cannot know
   that "scanout ran dry" means underrun. That is what the confidence
   threshold and the LLM fallback are for.

The general lesson, in one sentence: *a model copies what was sampled in
training and memorises what was enumerated.*

## Questions you should expect

**Why not just call a big LLM with a JSON schema?**
Three reasons: proprietary logs cannot go to an external API; cost and latency
per line (this is ~{{raw:base.latency_single_ms.p50}} ms on a CPU); and a JSON
schema guarantees shape, not that the error code was in the input. I keep the
LLM as the fallback for inputs the small model is unsure about.

**Why train from scratch instead of fine-tuning a pretrained model?**
Honest answer: my build environment had two CPU cores and no access to a model
hub. Given a GPU I would start from a small pretrained model and keep the copy
constraint and the evaluation. The upside of from-scratch is that I had to
implement every piece and the model is small enough for a browser.

**What exactly does the copy head do?**
At each step the decoder state `h` produces (a) a vocabulary distribution
`softmax(h·Eᵀ)`, (b) an attention distribution `a` over input positions from a
separate query/key projection, (c) a gate `p_gen = σ(w·h)`. The output is
`p_gen·P_vocab + (1−p_gen)·scatter(a)`, where scatter adds each position's
attention to the vocabulary id of the token at that position. Loss is negative
log-likelihood of that mixture.

**Why move whitespace out of the tokens?**
With GPT-style BPE, `imx766` after a space is a different token sequence from
`imx766` after `=`. Then "copy" is not well defined at the token level. With a
space-before bit, a value has one tokenization everywhere, so a copied value is
a contiguous run of input tokens and the decoder can enforce that.

**How does the constraint work?**
A state machine with three kinds of state: which field is open; for enum
fields, the node in a token trie of legal values; for copy fields, the set of
input positions the span could currently end at. `allowed()` returns the legal
next tokens; the decoder takes the argmax over those. Show `constrain.py`; it
is 130 lines.

**Doesn't constraining hide model errors?**
It can. That is why confidence is computed from the model's *unconstrained*
probabilities: if the constraint overrules the model, the probability of the
forced token is low and the record is flagged. The constraint-off rows in the
results table show what it prevents.

**Did you ablate the copy head?**
Yes. Same data, same schedule, plain vocabulary softmax instead of the
pointer-generator mixture: {{pct:nocopy.test_id.exact}} in distribution and
{{pct:nocopy.test_final.exact}} on the final held-out set, against
{{pct:base.test_id.exact}} and {{pct:base.test_final.exact}}. With the
constraint off it invents a value in
{{pct:nocopy-unconstrained.test_final.halluc}} of held-out records, against
{{pct:base-unconstrained.test_final.halluc}}. Why so large: with
{{cfg:base.vocab}} tokens and no pretraining, a decoder that has to *spell* a
random device name or error code from memory of the encoder states is doing
something much harder than pointing at it. Two caveats to volunteer: it is
one training run each, and the no-copy model keeps its copy-attention
parameters allocated but unused, so the parameter count is the same.

**How do you know the difference to the baseline is real?**
Bootstrap over the 900 test incidents and a paired test (`stats.py`). On the
final held-out set the difference is {{diff:test_final}}. On dev B it is
{{diff:test_fresh}}: no measurable difference, and I say so. The intervals
cover test sampling only; the base model was trained once.

**What happens when you give it a line that is not a multimedia incident?**
The decoder cannot refuse, so it will name one of its events. That is why
whole-log mode has a relevance gate: a logistic regression on the frozen
encoder's mean- and max-pooled states, 257 parameters. On held-out wording
its AUROC is {{raw:gate.base.held_out.probe_auroc}}; thresholding the
decoder's own confidence gives {{raw:gate.base.held_out.confidence_auroc}}.
At the shipped threshold it keeps {{pct:gate.base.held_out.incidents_kept}}
of held-out incidents and rejects
{{pct:gate.base.held_out.unrelated_rejected}} of unrelated lines. Be ready
for the follow-up "why is confidence so bad at this?": the model is trained
only on incidents, so its probabilities say which incident, never whether.
And the honest weaknesses: the unrelated lines are synthetic and of about
thirty kinds; I chose mean-plus-max pooling after looking at held-out lines;
with the audio adapter merged the held-out AUROC falls to
{{raw:gate.audio.held_out.probe_auroc}}.

**Has it ever seen a real log?**
Once, and only one side of the question. I ran whole-log mode on the Android
sample of the Loghub collection, a real framework log:
{{raw:real-android.candidates}} warning and error lines, all from components
outside my scope (ActivityManager, telephony, keyguard). The gate set aside
{{raw:real-android.rejected}} of {{raw:real-android.candidates}}; the highest
score was {{raw:real-android.max_relevance}} against a threshold of 0.72. So
on real unrelated errors it does not raise false alarms. What that does not
show is whether it finds real incidents: the sample has none, and my event
list is my own invention. The honest next step is a few hundred labelled real
incidents and a fine-tune.

**Why train a tiny model instead of using an LLM?**
Three reasons specific to this problem: logs are proprietary, so a model that
runs on the device or on premises avoids sending them anywhere; a log file is
millions of lines, so milliseconds per line on a CPU matter; and the output
must be exact, which the copy mechanism and the constrained decoder guarantee.
Then I measured the alternative rather than argue about it:
`notebooks/llm_comparison.ipynb` prompts a small pretrained model and then
fine-tunes it with LoRA on the same data, scored on the same incidents.
Read the Results tab ("Against an LLM") before the interview and know the
numbers. If the LLM wins on accuracy, say so, and say what it costs: hundreds
of times the parameters, a GPU, and no guarantee against invented values
without adding a constraint. If it loses, do not oversell it: it is one small
model, one run.

**Walk me through the architecture of the deployed system.**
A static site on GitHub Pages, a FastAPI service on Render, PostgreSQL on
Neon, all free tiers. The site calls the API for extraction, mining and SQL.
The API runs the exported int8 model in NumPy and writes one row per request
to a `requests` table (event type, scores, timing; there is no column for the
text, by design) and stores confirmed or corrected records in a `corrections`
table. I chose to keep a JavaScript copy of the model in the site for two
reasons: the token-level view needs attention weights the API does not
return, and a free instance sleeps, so the page must still work in the
minute it takes to wake. Tests hold the two runtimes to the same tokens.

**Why two databases, and why not just SQLite?**
Different jobs. The evaluation database is a fixed artefact of the
experiments: it ships in the repository, is opened read-only, and SQLite is
the right tool. The live database is written at run time by a service whose
disk is wiped on every restart, so it has to live somewhere else; a managed
PostgreSQL is the standard answer. The code goes through SQLAlchemy Core, so
the same statements run on SQLite for local work, and the test suite runs
them on both.

**Your feedback endpoint is public. What stops someone filling it with junk?**
A record is stored only if it passes the same check the decoder enforces:
legal enum values, the event belongs to the subsystem, every copied value
occurs in the text. Beyond that: a rate limit per address, a length limit,
and a hard cap on rows. Corrections are not shown to other visitors; I
export and review them before they become training data. What I would add
for real use: authentication, and review tooling.

**Why does the API not use PyTorch?**
Serving needs a forward pass, not autograd. `runtime_np.py` runs the exported
int8 weights in NumPy with a key/value cache, a test holds it to PyTorch's
token ids, and the service fits a free 512 MB instance and starts in about a
second. It is also the same file the browser loads, so there is one artefact
to version.

**What is LoRA?**
`W' = W + (α/r)·B·A` with `A ∈ R^{r×in}`, `B ∈ R^{out×r}`, `W` frozen, `B`
initialised to zero so training starts from the base model. Only `A` and `B`
are stored and shipped.

**Why did adapters on attention query/value alone do so much worse?**
At rank 8, q,v-only adapters reach {{pct:lora-qv-r8.audio_test_id.exact}} on
audio against {{pct:lora-ff-r8.audio_test_id.exact}} with the feed-forward
layers included. The original LoRA paper adapts q and v in large pretrained
models, where the frozen network already knows the target vocabulary. Here
the six new event names have to be *spelled* through frozen embeddings by a
model that never produced them: steering attention changes where the model
looks, while FFN adapters change what each position writes. That is my
explanation, not something I isolated with a further experiment.

**Why rank 8?**
From the sweep: {{pct:lora-ff-r1.audio_test_id.exact}} at rank 1,
{{pct:lora-ff-r4.audio_test_id.exact}} at 4,
{{pct:lora-ff-r8.audio_test_id.exact}} at 8,
{{pct:lora-ff-r16.audio_test_id.exact}} at 16. Rank 8 is where the curve
flattens. Ranks 4, 8 and 16 were repeated with three seeds: means
{{seed:lora-ff-r4.audio.mean}}, {{seed:lora-ff-r8.audio.mean}} and
{{seed:lora-ff-r16.audio.mean}}, with ranges of
{{seed:lora-ff-r4.audio.range}}, {{seed:lora-ff-r8.audio.range}} and
{{seed:lora-ff-r16.audio.range}}. So rank 16 is better than rank 8 by about
two and a half points for twice the size, and the shipped rank-8 adapter is
the best of its three seeds; quote the mean. Learning rate mattered as much
as rank: {{pct:lora-ff-r8-lr0.001.audio_test_id.exact}} at 1e-3,
{{pct:lora-ff-r8.audio_test_id.exact}} at 5e-3,
{{pct:lora-ff-r8-lr0.02.audio_test_id.exact}} at 2e-2 (single runs).

**What about forgetting?**
Without replay, both methods learn audio and lose everything else: original
subsystems drop to {{pct:lora-ff-r8-noreplay.test_id.exact}} (adapter) and
{{pct:full-ft-noreplay.test_id.exact}} (full fine-tune). Mixing in an equal
number of base incidents keeps them at {{pct:lora-ff-r8.test_id.exact}} and
{{pct:full-ft.test_id.exact}}. That is still below the
{{pct:base.test_id.exact}} of the untouched base model: sharing one set of
adapted weights costs a few points on the old subsystems. The base model is
one switch away, because its weights are never modified. Full fine-tuning is
slightly ahead on accuracy; the adapter wins on size
({{kb:lora-ff-r8.update_bytes_fp32}} kB against a full copy of the model) and
on keeping one base model for every team.

**How many labels does a new team need?**
{{pct:lora-ff-r8-n50.audio_test_id.exact}} with 50,
{{pct:lora-ff-r8-n100.audio_test_id.exact}} with 100,
{{pct:lora-ff-r8-n200.audio_test_id.exact}} with 200,
{{pct:lora-ff-r8-n400.audio_test_id.exact}} with 400,
{{pct:lora-ff-r8.audio_test_id.exact}} with 800. A couple of hundred gets
most of the way.

**How do you know it didn't just memorise?**
It did, twice, and the evaluation caught it both times (see the story above).
In the final version values and names are sampled, the final test set has
unseen templates, component names and device families and was scored once,
and the demo shows it live: edit a number or a name in the log and the record
follows.

**Your baseline is close to (or ahead of) the model on some sets. Why not
ship the baseline?**
Quote the table honestly. The baseline is strong wherever a line header and a
regex are enough, and it is far cheaper. The model is ahead in distribution
and under noise, where regexes are brittle, and it extends to a new subsystem
with 800 labels and no new rules. In practice I would run both and treat
disagreement as a signal for review.

**What is the baseline and is it fair?**
TF-IDF character n-grams + logistic regression for the event; regexes for
values, written from training phrasing; severity and component parsed from
the line header; most-severe-line selection so distractors do not hurt it.
It scores {{pct:baseline.test_id.exact}} in distribution and
{{pct:baseline.test_final.exact}} on the final held-out set, so it is not a
straw man.

**How did you quantize?**
Per-tensor symmetric int8 for matrices, float32 for vectors; weights only, the
arithmetic is float32. Accuracy change is in the int8 rows of the results
table.

**How do you know the JavaScript runtime is right?**
`tests/js_parity.mjs` feeds the same fixtures through both and requires
identical token ids, for the base model, the unconstrained path and the
adapter.

**What would you do with real logs?**
Label a few thousand with a large LLM plus spot checks, keep the schema,
fine-tune; add real held-out sources as the test set; keep the database and
the evaluation as they are. Expect the event list to change.

**What are the weaknesses?**
Synthetic data; no pretraining; one incident per input, and whole-log mode
reads one line at a time; greedy decoding; the base model trained once; the
relevance gate fitted on synthetic "other" lines; no real incident found by it
yet, only real false alarms avoided; the LLM comparison is one small model and
one run; the cascade not benchmarked end to end. Say these before you are
asked.

**Transformer basics they may probe:** scaled dot-product attention and why
the √d; pre- vs post-layer-norm; why causal masking; what the key/value cache
saves at inference (see `makeDecoder` in `web/engine.js`); weight tying;
warm-up and cosine decay; why AdamW; what gradient clipping protects against.

## A three-minute demo

Open the site a few minutes early so the API is awake (the pill at the top
right says "API online").

1. **Try it.** An extraction is already on screen. Point at the line under
   it: "Answered by the API server; the model in this tab gives the same
   record and draws the token view."
2. Change the error code and the device name in the log, press Extract.
   "Values are copied, not recalled."
3. Switch the schema constraint off on a held-out example until something
   goes red. "This is what the raw model wanted to write; the decoder stops
   it."
4. Pick an audio example with the adapter off (wrong), switch the adapter on
   (right). "{{kb:lora-ff-r8.update_bytes_fp32}} kB on top of frozen weights."
5. "No, fix it": change a field and save. "That correction is validated
   against the schema and the text, stored in PostgreSQL, and one command
   pulls it into the training set."
6. "Whole log file", load the sample log. "400 lines, about a hundred
   warnings and errors, most of them other components'. The label check
   column shows what it found, what it missed and its false alarms."
7. **Data → Live database.** "Every request I just made is here, without its
   text. And here is the correction." Then **Evaluation database**, run
   "Confident but wrong". "I can show you my failures."
8. **Results** if they want numbers; **How it works** for the diagram.

## Make it yours: changes worth an evening each

* Train the no-copy ablation for twice as many steps and see how much of the
  gap is under-training: `python -m sluice.train --run nocopy --no-copy
  --steps 10000 --lr 2e-3`, then evaluate, export, `make_results.py`.
* Collect a few hundred real warning and error lines from a public Android
  log, refit the relevance gate on them (`python -m sluice.gate`), and report
  what changes.
* Add a fifth subsystem (thermal, modem, storage): templates in `datagen.py`,
  a schema entry, train an adapter, report the numbers.
* Swap greedy decoding for beam search under the constraint and measure.
* Train the base model with two more seeds and report run-to-run spread next
  to the bootstrap intervals.
* Replace learned positions with sinusoidal or rotary and see whether long
  noisy inputs improve.
* Wire a real LLM into `Cascade` and fill in the missing benchmark.
* Run it on a real public Android log (Loghub has one), label 100 lines by
  hand, and report how far synthetic training gets you.
