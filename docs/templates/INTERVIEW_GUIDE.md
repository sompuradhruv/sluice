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
> adapter instead of retraining. Then I tested my own premise: I fine-tuned a
> pretrained {{llmd:params_m}} M-parameter LLM with LoRA on the same data, and
> on the {{llm:n_eval}} held-out incidents both were scored on it gets
> {{llmpct:splits.test_final.llm_finetuned.exact}} where mine gets
> {{llmpct:splits.test_final.sluice.exact.0}}. So with a GPU the LLM is the
> better extractor; mine is {{llmd:params_ratio}} times smaller and answers in
> tens of milliseconds on a CPU or in a browser tab. It also reads whole log
> files: a small probe on the encoder decides which error lines are incidents
> it knows and which belong to someone else; on a real phone log that probe
> still raises false alarms, which I measured too. Everything is in one
> SQLite database
> that the site lets you query. The site is the front end of an API I
> deployed, with a PostgreSQL database behind it that logs requests and
> collects the records people confirm or fix, so corrections flow back into
> the training data.

## How it maps to the job description

| The posting says | Where it is in the project |
|---|---|
| "Understand the problem statements and define potential LLM-based solutions" | `docs/DESIGN.md` sections 1–3: requirements, six candidate approaches, why this one; a pretrained LLM prompted and fine-tuned on the same task and measured against it (`notebooks/llm_comparison.ipynb`); cascade to a large LLM in `llm.py` |
| "Perform literature survey of existing state-of-the-art" | `docs/LITERATURE.md`: 24 verified references, each with what was taken and what was rejected |
| "Identify, implement and test software solutions" | `sluice/` (about 2,000 lines of Python), `tests/` (pytest + JS parity) |
| "Create and maintain database used for training, evaluation and testing" | `artifacts/sluice.db`, `sluice/schema.sql`, `sluice/db.py`; metrics are SQL views; live SQL console on the site |
| "Make the solution available to other teams by integrating it into frameworks for AI applications" | REST (`api.py`), MCP server (`mcp_server.py`), LangChain tool (`langchain_tool.py`), CLI; live API on a free host |
| "Prepare summaries, presentations and documentation" | The datasheet site, README, design doc, results doc |
| "Framework definition: problem understanding, literature survey, selection of algorithm" | DESIGN.md section 3 options table |
| "Tool development: implementation, verification, deployment" | Verification = tests + three runtimes held to the same tokens + ablations (copy head, constraint, int8) + bootstrap intervals; deployment = static site on GitHub Pages, NumPy API on Render (`docs/DEPLOY.md`) |
| "NN fine tuning: optimization of NN parameters and configuration" | `finetune.py`: sweep over LoRA rank, placement, learning rate, label budget; full fine-tune comparison. LoRA fine-tuning of a pretrained LLM with Hugging Face `transformers` and `peft` in the notebook, including fitting it into a 15 GB GPU |
| "Proficiency in Python", "Machine Learning/Deep Learning", "LLM and transformer-based architectures" | Transformer, attention, copy head, LoRA, BPE, training loop all written out by hand; a pretrained LLM (Qwen2.5-0.5B-Instruct) prompted, fine-tuned and evaluated |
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

7. **Then I tested my own premise.** The whole project assumes a small
   from-scratch model is the right tool. So I fine-tuned a pretrained
   {{llmd:params_m}} M-parameter LLM with LoRA on the same {{llm:n_train}}
   incidents ({{llm:train_minutes}} minutes on a free GPU) and scored it on the
   same incidents. It won: {{llmpct:splits.test_final.llm_finetuned.exact}}
   against {{llmpct:splits.test_final.sluice.exact.0}} on the final held-out
   set, {{llmpct:splits.test_ood.llm_finetuned.exact}} against
   {{llmpct:splits.test_ood.sluice.exact.0}} on free paraphrase. Prompted
   without fine-tuning the same LLM gets at most {{llmd:prompted_max}}.
8. **And I ran it on a real phone log.** On a 2,000-line sample the relevance
   gate set aside every unrelated warning. On the full
   {{llmd:real_lines}}-line log it wrongly kept {{llmd:real_kept_pct}} of the
   lines sampled, {{llmd:real_top_share}} of them one thermal message it had
   never seen the like of. Synthetic negatives were not enough.

The general lesson, in one sentence: *a model copies what was sampled in
training and memorises what was enumerated.* And the second one: *measure the
alternative you argued against; here it was better, and knowing by how much
and at what cost is worth more than the argument.*

## Questions you should expect

**Why not just call a big LLM with a JSON schema?**
Three reasons: proprietary logs cannot go to an external API; cost and latency
per line (this is ~{{raw:base.latency_single_ms.p50}} ms on a CPU); and a JSON
schema guarantees shape, not that the error code was in the input. I keep the
LLM as the fallback for inputs the small model is unsure about.

**Why train from scratch instead of fine-tuning a pretrained model?**
I did both, and the fine-tuned pretrained model is more accurate. The
from-scratch model came first because the build machine had two CPU cores and
no model hub, and because a model small enough to read end to end is one I
can explain line by line. Then I
fine-tuned Qwen2.5-0.5B with LoRA on a free Colab GPU:
{{llmpct:splits.test_final.llm_finetuned.exact}} against
{{llmpct:splits.test_final.sluice.exact.0}} on the final held-out set. What
the from-scratch model keeps is size ({{llmd:params_ratio}} times smaller),
CPU and browser latency, and a decoder that cannot emit an invalid record.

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
Yes, for false alarms only, and it did not pass. I ran whole-log mode on the
Android log of the Loghub collection, a real phone. On the 2,000-line sample,
{{raw:real-android.candidates}} warning and error lines, all from components
outside my scope, and the gate set aside every one. On the full log,
{{llmd:real_lines}} lines, I put an evenly spaced sample of
{{llmd:real_examined}} warnings and errors through it and the gate wrongly
kept {{llmd:real_kept}}, {{llmd:real_kept_pct}}. {{llmd:real_top_kept}} of
those are one `{{llmd:real_top}}` message about an invalid battery
temperature, which Sluice read, with high relevance, as a camera or codec
failure.
At that rate the whole log would raise about {{llmd:real_scaled}} false
alarms, so whole-log mode is not usable on a device log as it stands. The
cause is clear: the gate is a 257-parameter probe fitted on about thirty
synthetic kinds of unrelated error. The likely fix is cheap, and I have not
done it yet: add real unrelated lines to its training set and refit. What is
still unmeasured is the other side,
finding real incidents: the log has no labels and my event list is my own.

**Your own numbers say the LLM is better. So what would you ship?**
It depends on where it runs. On a server with a GPU: the fine-tuned LLM, with
my constrained decoder put on top of it, because unconstrained it returned
invalid records up to {{llmd:invalid_max}} of the time on the hardest set. On
a phone, in a browser or on a CPU-only machine: Sluice, at
{{llm:sluice_cpu_ms}} ms an incident against {{llmd:single_s}} s for the LLM
on a GPU (about {{llmd:batched_ms}} ms each when batched), and 1.3 MB against
about {{llmd:size_gb}} GB. And the step that gets both: use the LLM as a
teacher, label a large amount of varied and real text with it, and train the
small model on that. The gap is largest exactly where Sluice lacks language
knowledge, so that is what distillation should buy back.

**Why does the fine-tuned LLM generalise where yours does not?**
The likely reason is pretraining; I did not run an experiment that isolates
it. My held-out sets change the wording, the component names and the device
families. A model pretrained on a large amount of text already relates "ran
dry" to "underrun" and has seen many kinds of identifier; mine has only its
{{llm:n_train}} training incidents. In distribution the
two are level ({{llmpct:splits.test_id.llm_finetuned.exact}} and
{{llmpct:splits.test_id.sluice.exact.0}}); the gap opens with distance from
the training wording: {{llmpts:splits.test_noisy.finetuned_minus_sluice.diff}}
points on noisy input,
{{llmpts:splits.test_final.finetuned_minus_sluice.diff}} on the final
held-out set, {{llmpts:splits.test_ood.finetuned_minus_sluice.diff}} on free
paraphrase.

**Why did prompting the same LLM fail?**
At most {{llmd:prompted_max}} exact match, with the schema and two worked
examples in the prompt. Exact match is strict: all eleven fields must be
right. No more than {{llmd:prompted_valid_max}} of its answers were even
valid records, and at least {{llmd:prompted_invented_min}} contained a value
that is not in the log. The likely reason is size: a {{llmd:params_m}} M
model does not reliably follow a schema with three lists of allowed values
from a prompt alone. I did not do an error analysis beyond those rates, and I
did not measure a larger model, which may well do better prompted.
The point for this project: at a size you can run cheaply, fine-tuning is
what makes the difference, not the prompt.

**Is that comparison fair?**
Same {{llm:n_train}} training incidents, same {{llm:n_eval}} test incidents
per set, settings fixed before the run, final set scored once, paired
difference with a bootstrap interval. It is unfair to the LLM in two ways: it
decodes without a constraint and I ran no hyperparameter search. Its speed is
also unoptimised (adapter not merged, plain `generate`). It is one run of one
model, so I would not quote the second decimal, but a
{{llmpts:splits.test_final.finetuned_minus_sluice.diff_lo}}-point lower bound
is not noise.

**The notebook first crashed with out-of-memory. What happened?**
(Only if they ask about the notebook.) The first version computed scores over
the 152,000-token vocabulary for every position of 16 examples at once, about
6 GB for the scores alone. The loss only uses the answer positions, so I now
score only those, and run 8 examples per pass with gradients accumulated to a
batch of 16. Same loss and gradients, checked against the library's own; peak
memory {{llm:train_peak_gpu_gb}} GB on a 15 GB GPU.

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
First refit the relevance gate with real unrelated lines, since that is the
failure I have measured. Then label a few thousand real incidents with the
fine-tuned LLM plus spot checks, keep the schema, fine-tune both models; add
real held-out sources as the test set; keep the database and the evaluation
as they are. Expect the event list to change.

**What are the weaknesses?**
Synthetic data; no pretraining, and a fine-tuned pretrained LLM beats it by
{{llmd:held_gain_min}} to {{llmd:held_gain_max}} points on held-out phrasing;
the relevance gate raises false alarms on a real phone log
({{llmd:real_kept_pct}} of unrelated warnings and errors) and no real incident
has been found by it; one incident per input, and whole-log mode reads one
line at a time; greedy decoding; the base model trained once; the LLM
comparison is one small model and one run; the cascade not benchmarked end to
end. Say these before you are asked.

**Transformer basics they may probe:** scaled dot-product attention and why
the √d; pre- vs post-layer-norm; why causal masking; what the key/value cache
saves at inference (see `makeDecoder` in `web/engine.js`); weight tying;
warm-up and cosine decay; why AdamW; what gradient clipping protects against.

## A three-minute demo

Open the site a few minutes early so the API is awake (the pill at the top
right says "API online").

The site carries its own notes. **Tour** (top right) walks through nine stops
and shows one sentence to say at each; the arrow keys move between stops.
**Explain this page** under every title says what is on screen, and every
small **i** opens a plain-words explanation of a term. About → Glossary lists
them all. If you lose your thread, open one and read it out.

0. **Start page.** "A device writes a line like this when something fails.
   The tool fills in this form. The amber values are copied from the text."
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
8. **Results → Against an LLM.** "I measured the alternative, and it is more
   accurate. Here is by how much and what it costs." This is the strongest
   minute of the demo; do not skip it.
9. **Results** for other numbers; **How it works** for the diagram.

## Make it yours: changes worth an evening each

* Train the no-copy ablation for twice as many steps and see how much of the
  gap is under-training: `python -m sluice.train --run nocopy --no-copy
  --steps 10000 --lr 2e-3`, then evaluate, export, `make_results.py`.
* Refit the relevance gate with real unrelated lines: add warning and error
  lines from the Loghub Android log as "other" examples
  (`python -m sluice.gate`), then re-run part 4 of the notebook and report the
  new false-alarm rate. This fixes the one failure measured on real data.
* Add a fifth subsystem (thermal, modem, storage): templates in `datagen.py`,
  a schema entry, train an adapter, report the numbers.
* Swap greedy decoding for beam search under the constraint and measure.
* Train the base model with two more seeds and report run-to-run spread next
  to the bootstrap intervals.
* Replace learned positions with sinusoidal or rotary and see whether long
  noisy inputs improve.
* Put the schema constraint on the fine-tuned LLM's decoding (a
  `LogitsProcessor` driven by `sluice/constrain.py`) and measure whether its
  invalid records on dev A go away.
* Distil: label new, varied text with the fine-tuned LLM, train Sluice on it,
  and measure how much of the held-out gap closes.
* Repeat the notebook with two more seeds, or with the 1.5 B model, and report
  the spread.
* Label 100 lines of the real Android log by hand and report recall, the side
  of whole-log mode that is still unmeasured.
