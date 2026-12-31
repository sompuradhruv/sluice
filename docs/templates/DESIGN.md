# Design

## 1. Problem

A multimedia software team (camera, video codec, display, audio) produces and
consumes large volumes of logs: logcat, kernel messages, and the fragments
people paste into tickets. The questions asked of them are structured ("how
many decoder-init failures with code -12 on 8K streams this week?") but the
data is not. Today that gap is closed by grep, ad-hoc regexes and reading.

Goal: a tool that turns one incident (a few log lines or a ticket sentence)
into a typed record, cheaply enough to run on everything and reliably enough
that downstream code can trust the shape of its output.

## 2. Requirements

| # | Requirement | Consequence |
|---|---|---|
| R1 | Logs are proprietary | Must run on-premises or on-device; no dependence on an external API for the common path |
| R2 | Output feeds programs | Always schema-valid; no free-form text |
| R3 | Codes, device names, sizes are open-ended | Must reproduce values it has never seen |
| R4 | Wrong values are worse than missing values | A value that is not in the log must be impossible, not just unlikely |
| R5 | New teams bring new event types | Extending must not mean retraining or redeploying the base |
| R6 | Results must be auditable | Every reported number traceable to stored predictions |
| R7 | Real logs are mostly other people's errors | Must be able to say "not an incident I know" instead of forcing a record |

## 3. Options considered

| Approach | R1 | R2 | R3 | R4 | R5 | Verdict |
|---|---|---|---|---|---|---|
| Regexes + n-gram classifier | yes | yes | partly | yes | manual | Built as the baseline. Strong until phrasing drifts. |
| Template mining (Drain) | yes | no types | yes | yes | n/a | Gives templates and anonymous parameters, not typed fields. |
| Token tagger (BIO) + classifier heads | yes | needs glue | yes | yes | new heads | Viable. Rejected: new labels need new output parameters. |
| Hosted LLM per incident, JSON mode | **no** | mostly | yes | no | prompt edit | Best raw quality, fails R1 and R4, cost per line. Kept as fallback. |
| Fine-tuned small LLM (100 M+) | yes | with constraint | yes | with constraint | LoRA | Right answer with a GPU and pretrained weights. Not available in the build environment (CPU only, no model hub access). |
| **Small seq2seq with copy head + constrained decoding** | yes | by construction | by copying | by construction | LoRA | Chosen. |

The chosen design is the smallest thing that satisfies R1 to R6; R7 is met by
a probe on the same encoder (section 4). Its known
weakness, no pretrained language knowledge, is measured (section 7) and
covered by the cascade (section 8).

## 4. Architecture

```
text ─► tokenizer ─► encoder (3 layers) ─► memory
                                              │
        ┌─────────────────────────────────────┤
        ▼                                     ▼
   decoder (2 layers) ─► vocabulary softmax   copy attention
        │                        └─────┬──────────┘
        │                         gate p_gen
        ▼                              ▼
   schema state machine ◄── P(token) = p_gen·P_vocab + (1−p_gen)·Σ attention on that token
        │
        ▼
   record + per-field confidence + relevance  ◄── linear probe on mean- and max-pooled memory
```

* Width 128, 4 heads, feed-forward 512, pre-layer-norm, tanh-GELU, tied
  input/output embeddings. {{params}} parameters.
* **Tokenizer** (`tokenizer.py`). Pre-tokens are letter runs, digit runs or
  single punctuation marks; BPE merges happen only inside a pre-token.
  Whitespace is not part of any token: it is a one-bit "space before" feature
  embedded alongside the token. Timestamps collapse to one `<ts>` token.
  Result: a value has the same token sequence in every context, so copying
  is exact, and the copy constraint can be checked on tokens.
* **Target format**. `<sub> camera <sev> error <comp> … <eos>`: one special
  token per field key, then the value's tokens. Keys appear in a fixed order.
  Enum values are spelled with ordinary tokens, so a new event type needs no
  new parameters.
* **Copy head** (`model.py`). A dedicated single-head attention over encoder
  states and a sigmoid gate; the final distribution adds copy mass onto the
  vocabulary ids of the input tokens.
* **Constraint** (`constrain.py`). A state machine over (current field,
  position in an enum trie, set of input positions a copy span may be at).
  Enum fields follow a token trie; the event trie is restricted to the
  subsystem already emitted; copy fields may only extend a contiguous input
  span. The decoder takes the argmax over allowed tokens. Confidence is the
  product of the model's *unconstrained* probabilities for the emitted tokens,
  so a step where the constraint overrules the model shows up as low
  confidence.
* **Relevance gate** (`gate.py`). The constrained decoder cannot decline: shown
  `Vold: fsck failed`, it still emits a camera, codec or display event.
  Confidence helps less than one would hope, because the decoder is often
  confidently wrong on text from outside its world. The gate is a logistic
  regression on the encoder memory, mean- and max-pooled over tokens (256
  inputs, 257 parameters), fitted on incident lines against unrelated
  warning and error lines (generated ones, plus about a thousand from a real
  phone log) with the model frozen. Its threshold keeps 95% of
  validation incidents. Merging an adapter changes the encoder, so each
  adapter ships its own probe.
* **Whole-log mode** (`mine.py`). Lines at warning level or worse are found by
  their logcat or kernel level, each is extracted on its own, and the gate
  decides whether the record is reported.

## 5. Data

Synthetic, from `datagen.py`, because real multimedia logs cannot be published.
24 event types (six per subsystem), four line formats (logcat threadtime,
logcat brief, kernel, ticket), zero to four distractor lines. Numbers, codes
and device names are sampled per incident; a third of component names are
random strings.

Splits (all stored in `artifacts/sluice.db`):

| Split | Size | Role |
|---|---|---|
| train / val | 9000 / 600 | |
| test_id | 900 | New values, seen phrasing |
| test_final | 900 | **Final held-out test.** 36 templates, 9 component names and 4 device families written before the final model was trained. Scored once. |
| test_fresh | 900 | Held-out development set B: 36 templates in plain wording |
| test_ood | 900 | Held-out development set A: 36 templates of deliberately free paraphrase, one extra ticket layout |
| test_noisy | 900 | Typos, shouting, two to four distractors (no typos or shouting in training) |
| audio_* | 800 / 150 / 300 / 300 | A fourth subsystem, unseen by the base model |

Invariant, enforced by a test: every copy-field value in a label is a
contiguous token span of its input.

## 6. Training and fine-tuning

Base: AdamW (β 0.9/0.98, weight decay 0.01), peak LR 2e-3, 200 warm-up steps,
cosine decay, batch 64, {{cfg:base.steps}} steps, length-bucketed batches, token dropout
(unprotected input tokens replaced by `<unk>` with p = 0.15 on 70% of the batch).
{{mins:base.train_seconds}} minutes on two CPU cores.

Adapters: LoRA with α = 2r on the chosen projections, base frozen, 400 steps
at batch 32 on 800 audio incidents mixed 1:1 with replayed base incidents.
Sweep: rank ∈ {1, 2, 4, 8, 16} on attention + FFN, rank ∈ {2, 8, 16} on attention
q,v only, all-attention at rank 8, learning rate ∈ {1e-3, 5e-3, 2e-2}, label budget
∈ {50, 100, 200, 400, 800}, and full fine-tuning with and without replay.

## 7. Evaluation and what it showed

Metrics: record exact match; micro-averaged field F1; schema validity;
hallucination rate (a copy field not present in the input, spaces ignored). All computed by
SQL views (`schema.sql`) over stored predictions.

Three iterations. The architecture never changed; each fix was to the training
data, and each came from a query over stored predictions.

**Iteration 1: templates only.** {{pct:base-iter1.test_id.exact}} in
distribution, {{pct:base-iter1.test_ood.exact}} on held-out phrasing (dev A).
Event F1 on held-out templates was {{pct:base-iter1.test_ood.evt_f1}} and copy
spans were truncated in unfamiliar sentences. Diagnosis: five templates per
event, so the model memorised sentence shapes.

**Iteration 2: fragment-composed messages.** Half of the training messages
are composed from shuffled fragments (cue phrase, one phrase per field,
fillers) built only from training-template wording (a test enforces this);
context length varies from zero to four distractor lines; token dropout.
Noisy went to {{pct:base-iter2.test_noisy.exact}}, dev A to
{{pct:base-iter2.test_ood.exact}}. A second held-out set in plain wording
(dev B) scored {{pct:base-iter2.test_fresh.exact}}, far behind the classical
baseline's 81.1%. Diagnosis from the database: component names seen in
training were copied correctly {{pct:base-iter2.test_fresh.comp_acc_seen_names}}
of the time, held-out names {{pct:base-iter2.test_fresh.comp_acc_held_out_names}}.
Numbers were sampled, so the model learned to copy them; names came from a
list of about seventeen, so it memorised them, and an unseen name also threw
off the subsystem and event.

**Iteration 3: sampled names.** A third of component names in training are
random strings; device names are drawn fresh per incident; cue phrases
sometimes lose a word. Because dev A and dev B had both been read, a final
set was written before this model was trained and scored once.

| | In distribution | Held-out, final | Dev B | Dev A | Noisy |
|---|---:|---:|---:|---:|---:|
| Sluice | {{pct:base.test_id.exact}} | {{pct:base.test_final.exact}} | {{pct:base.test_fresh.exact}} | {{pct:base.test_ood.exact}} | {{pct:base.test_noisy.exact}} |
| Classical baseline | {{pct:baseline.test_id.exact}} | {{pct:baseline.test_final.exact}} | {{pct:baseline.test_fresh.exact}} | {{pct:baseline.test_ood.exact}} | {{pct:baseline.test_noisy.exact}} |

**Ablation: the copy head.** The same data and schedule with a plain
vocabulary softmax in place of the pointer-generator mixture
(`--no-copy`) gives {{pct:nocopy.test_id.exact}} in distribution and
{{pct:nocopy.test_final.exact}} on the final held-out set, against
{{pct:base.test_id.exact}} and {{pct:base.test_final.exact}}. Both are decoded
under the schema constraint, so the no-copy model's values are still forced to
be input spans; what it loses is the ability to point, and it has to
spell every code and identifier out of an {{cfg:base.vocab}}-token vocabulary.
One run each.

**Uncertainty.** Percentile bootstrap over test incidents (`stats.py`): the
final held-out score has a 95% interval of {{ci:test_final.base}}; the paired
difference to the baseline is {{diff:test_final}} there and
{{diff:test_fresh}} on dev B, where the two systems are not distinguishable.
The base model was trained once, so these intervals cover test sampling only.
For fine-tuning, the main settings were run with three seeds: rank 8 gives
{{seed:lora-ff-r8.audio.mean}} on audio (range {{seed:lora-ff-r8.audio.range}}),
rank 16 {{seed:lora-ff-r16.audio.mean}}, full fine-tuning
{{seed:full-ft.audio.mean}}.

**Relevance gate.** Scored on 600 incident lines against 600 unrelated
warning and error lines, none of whose templates or component names were
used to fit it:

| | Seen wording | Held-out wording |
|---|---:|---:|
| AUROC, probe | {{raw:gate.base.in_distribution.probe_auroc}} | {{raw:gate.base.held_out.probe_auroc}} |
| AUROC, decoder confidence | {{raw:gate.base.in_distribution.confidence_auroc}} | {{raw:gate.base.held_out.confidence_auroc}} |
| Incidents kept at the threshold | {{pct:gate.base.in_distribution.incidents_kept}} | {{pct:gate.base.held_out.incidents_kept}} |
| Unrelated lines rejected | {{pct:gate.base.in_distribution.unrelated_rejected}} | {{pct:gate.base.held_out.unrelated_rejected}} |

End to end on generated 400-line logs with held-out wording: precision
{{pct:mine.precision}}, recall {{pct:mine.recall}}, and {{pct:mine.end_to_end}}
of labelled incidents returned with every field right. Two caveats. The
pooling (mean and max rather than mean alone) was chosen on the held-out lines,
so the held-out column is slightly optimistic. And with the audio adapter
merged the held-out AUROC drops to {{raw:gate.audio.held_out.probe_auroc}}:
adapting the encoder to a new subsystem makes "not mine" harder to tell.

**On a real log.** Everything above is generated data. On the Loghub Android
log (about {{x:log_lines_m}} million lines from a real phone) the first gate,
fitted on generated lines only, kept {{llmd:real_kept_pct}} of the sampled
warning and error lines, none of them from a multimedia component. Refitted
with {{x:gate_n_fit}} real unrelated lines from the first half of the log, it
keeps {{x:gate_after}} of later lines ({{x:gate_before}} before):
{{x:gate_seen_after}} for components it had examples of, {{x:gate_unseen_after}}
for the others. The log's own multimedia messages were then read and labelled:
{{x:media_failures}} of {{x:media_messages}} distinct messages report a
failure, {{x:media_known}} of them of a kind on Sluice's event list, and the
gate kept {{x:media_known_kept}} of those. The mechanism holds up; the
generated data does not transfer. That is the first item of section 10.

**What remains.** Held-out templates that share little vocabulary with the
event's training messages are still misclassified (per-template table in
RESULTS.md); dev A, which is built from such templates, is where both systems
are weakest. That is the expected limit of a model with no pretraining, and
the reason for section 8.

**Protocol.** Held-out sets become development sets the moment their failures
are read. Dev A and dev B are reported as such. The final set's templates,
component names and device families were committed before the final model
existed; `RESULTS.md` reports the mean vocabulary overlap of each set with
training as a check that the final set was not written to be easier than dev
B. All three sets have the same author, which a real deployment would fix
with logs from a source the author has not seen.

## 8. Cascade

`llm.py` implements: answer locally when confidence ≥ τ and the record
validates; otherwise send the text and the schema to a general LLM. τ is
chosen from the risk-coverage curve (RESULTS.md): it states, for each share of
traffic kept local, the accuracy on that share.

`scripts/cascade.py` measures what the cascade would give with the fine-tuned
LLM of the comparison as the second stage, from both models' stored answers to
the same 300 incidents per test set (LLM: mean of {{x:seeds}} seeds). With τ =
0.8, noisy input reaches {{x:casc_noisy_08}} with {{x:casc_noisy_08_sent}} of
incidents handed over (LLM alone: {{x:casc_noisy_llm}}). The final held-out set
reaches {{x:casc_final_08}} with {{x:casc_final_08_sent}} handed over, and
{{x:casc_final_half}} with half handed over, against {{x:llm_final_mean}} for
the LLM alone. The cascade is bounded by the small model's calibration: on
unseen wording Sluice is often sure and wrong, and τ = 0.8 catches only
{{x:caught_final_08}} of its errors there. The two models were not run
together as one service.

## 9. Deployment

One exported file, `web/model.json` (int8 matrices, float32 vectors, the
tokenizer, the schema and the gate), is read by two runtimes besides PyTorch:

* **Browser**: `web/engine.js` re-implements tokenizer, forward pass (with a
  decoder key/value cache), copy head, constraint and gate in plain JavaScript.
  `tests/js_parity.mjs` requires identical token ids to PyTorch on a fixture
  set and the same relevance scores as the NumPy runtime.
* **Server and CLI**: `runtime_np.py` does the same in NumPy, and
  `tests/test_runtime_np.py` holds it to PyTorch's token ids. FastAPI
  (`api.py`) and one `Extractor` are shared by REST, MCP, LangChain and the
  CLI. Serving therefore needs numpy, fastapi and uvicorn, not PyTorch: it
  starts in about a second and fits a free 512 MB instance with room to spare.
* **The site is the API's front end.** When the API answers, extraction,
  whole-log mining and SQL go to it; the JavaScript runtime drives the
  step-by-step view of an answer being written and the guessing game, and
  takes over completely while the API is asleep or absent. The site
  is static files on GitHub Pages, so it loads at once and never sleeps; the
  API is a free Render web service that does (`docs/DEPLOY.md`).
* **A hosted language model, optional and never trusted.** With `LLM_API_KEY`
  set, `POST /second-opinion` asks a general hosted model for its record of
  the same text, and `POST /ask` has it write one SELECT for a plain question
  (`sluice/assist.py`, standard library only). A record comes back checked
  against the schema and the text; a query runs only through the read-only
  guard of `POST /sql`. The API keeps its own rate limits because the key's
  free quota is small. This model is not the fine-tuned one of the measured
  comparison and adds no number to the results.
* **Two databases.** The evaluation database (SQLite, in the repository) is
  read-only at run time and served through `POST /sql` with a time limit. The
  live database (`live.py`) is written by the API: a `requests` table with one
  row per call (endpoint, event type found, confidence, relevance, model
  time; no column can hold request text) and a `corrections` table for records
  people confirm or fix on the site. A correction is accepted only if it
  satisfies the schema and every copied value occurs in its text, the same
  check the decoder enforces, and the model's own answer is recomputed on the
  server rather than trusted from the client. It is PostgreSQL in the hosted
  set-up and SQLite locally, through SQLAlchemy Core; the tests run the same
  statements on both. `python -m sluice.cli feedback pull` copies corrections
  into the training database as the split `feedback`, which closes the loop
  from deployment back to data.
* **A public write endpoint needs limits.** Thirty corrections per address
  per hour, 2,000 characters of text, a cap of 5,000 rows, and the request
  log keeps the newest 20,000 rows. Extraction never depends on the live
  database: if it is unreachable the API answers and logs nothing.
* **Adapters** ship as low-rank factors and are merged at load.

## 10. What I would do next

1. Start from real logs. On a real phone log Sluice found none of the
   {{x:media_known}} real failures of a kind on its event list, and
   {{x:media_other}} of the {{x:media_failures}} real failure messages were of
   kinds it has no event for (docs/RESULTS.md). So the event list comes first,
   derived from real logs, then a few hundred labelled real incidents
   (LLM-labelled, human-spot-checked), then a fine-tune. The pipeline,
   database and evaluation stay as they are.
2. Act on the pretrained-LLM comparison (`notebooks/llm_comparison.ipynb`),
   where a LoRA-fine-tuned Qwen2.5-0.5B scored
   {{x:llm_final_min}} to {{x:llm_final_max}} over {{x:seeds}} seeds against
   {{llmpct:splits.test_final.sluice.exact.0}} on the final held-out set:
   constrain its decoding to the schema, try a second model size, and distil
   it into the small model by labelling varied and real text with it.
3. Run the cascade as one service with a real LLM behind it. Its accuracy is
   worked out from stored answers (section 8); latency and cost under load
   are not measured. Better calibration of the small model would raise what
   the cascade recovers.
4. Whole-log mode reads one line at a time. Group neighbouring lines of the
   same process into one input so multi-line incidents keep their context.
5. Give the relevance gate real "other component" lines from many devices.
   Refitting it with {{x:gate_n_fit}} real lines from one phone log cut false
   alarms on later lines of that log from {{x:gate_before}} to
   {{x:gate_after}}, but only from {{x:gate_unseen_before}} to
   {{x:gate_unseen_after}} for components it had no examples of
   (docs/RESULTS.md). A calibrated reject option trained jointly with the
   decoder is the principled version.
6. Several seeds for the base model itself, not only for the adapters.
