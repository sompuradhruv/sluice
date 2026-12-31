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
> device and so on. It is a 1.29 M-parameter transformer I wrote and
> trained from scratch, small enough to run in a browser tab, so logs never
> leave the machine. A copy mechanism points at values like error codes
> instead of recalling them, and a constrained decoder makes every record
> schema-valid. It gets 98.9% exact match on familiar
> wording and 71.7% on held-out wording, component
> names and device families. Then I tested my own premise three ways. I
> fine-tuned a pretrained LLM 383 times larger on the same
> data: it gets 95.0% to 99.0% on held-out wording
> over 3 runs, so with a GPU the LLM wins. I chained the two, mine
> first and the LLM only for low-confidence answers: on noisy input that
> matches the LLM with one request in ten. And I ran mine on a real phone log,
> where it found none of the real failures it has a name for, because my
> training data is generated. So the method holds up and the data is the next step. Every
> number is in a database the site lets you query, behind an API I deployed.

If they want more, the next three things to mention are the
434 kB LoRA adapter that adds a subsystem
without retraining, the relevance gate for whole log files, and the
PostgreSQL database that collects corrections for retraining.

## How it maps to the job description

| The posting says | Where it is in the project |
|---|---|
| "Understand the problem statements and define potential LLM-based solutions" | `docs/DESIGN.md` sections 1–3: requirements, six candidate approaches, why this one; a pretrained LLM prompted and fine-tuned on the same task and measured against it (`notebooks/llm_comparison.ipynb`); the two chained as a cascade and measured (`scripts/cascade.py`, `llm.py`) |
| "Perform literature survey of existing state-of-the-art" | `docs/LITERATURE.md`: 24 verified references, each with what was taken and what was rejected |
| "Identify, implement and test software solutions" | `sluice/` (about 2,000 lines of Python), `tests/` (pytest + JS parity) |
| "Create and maintain database used for training, evaluation and testing" | `artifacts/sluice.db`, `sluice/schema.sql`, `sluice/db.py`; metrics are SQL views; live SQL console on the site; samples of a real phone log and hand labels for its multimedia messages (`scripts/real_logs.py`, `artifacts/real_media_labels.json`) |
| "Make the solution available to other teams by integrating it into frameworks for AI applications" | REST (`api.py`), MCP server (`mcp_server.py`), LangChain tool (`langchain_tool.py`), CLI; live API on a free host |
| "Prepare summaries, presentations and documentation" | The datasheet site, README, design doc, results doc |
| "Framework definition: problem understanding, literature survey, selection of algorithm" | DESIGN.md section 3 options table |
| "Tool development: implementation, verification, deployment" | Verification = tests + three runtimes held to the same tokens + ablations (copy head, constraint, int8) + bootstrap intervals; deployment = static site on GitHub Pages, NumPy API on Render (`docs/DEPLOY.md`) |
| "NN fine tuning: optimization of NN parameters and configuration" | `finetune.py`: sweep over LoRA rank, placement, learning rate, label budget; full fine-tune comparison. LoRA fine-tuning of a pretrained LLM with Hugging Face `transformers` and `peft` in the notebooks, four runs, including fitting it into a 15 GB GPU and merging the adapter for speed |
| "Proficiency in Python", "Machine Learning/Deep Learning", "LLM and transformer-based architectures" | Transformer, attention, copy head, LoRA, BPE, training loop all written out by hand; a pretrained LLM (Qwen2.5-0.5B-Instruct) prompted, fine-tuned and evaluated |
| "Multimedia Software team" | Camera / codec / display / audio incidents; open-source Android and mainline Linux component names |

## Numbers to know cold

| Quantity | Value |
|---|---:|
| Parameters | 1,289,345 |
| Layers / width / heads | 3 enc + 2 dec / 128 / 4 |
| Vocabulary | 811 |
| Training | 5000 steps, batch 64, 27 min on 2 CPU cores |
| Exact match, in distribution | 98.9% (baseline 88.8%) |
| Exact match, held-out, final | 71.7% (baseline 58.9%) |
| Exact match, held-out, dev b | 79.3% (baseline 79.6%) |
| Exact match, held-out, dev a | 40.2% (baseline 34.1%) |
| Exact match, noisy | 92.0% (baseline 85.3%) |
| Field F1, held-out final | 95.3% (baseline 94.8%) |
| Constraint off: hallucinated value, held-out final | 8.7% |
| Constraint off: invalid record, held-out final | 0.2% |
| int8 size / float32 size | 1.32 MB / 5.16 MB |
| int8 exact match, in distribution / held-out final | 98.8% / 71.8% |
| PyTorch latency, single request | 30.1 ms median, 47.4 ms p95 |
| 95% interval, held-out final | 68.8% to 74.6% |
| Sluice minus baseline, held-out final | +12.8 points (+10.0 to +15.6), McNemar p < 0.001 |
| No copy head: in distribution / held-out final | 55.2% / 38.0% |
| Relevance gate AUROC, seen / held-out wording | 0.978 / 0.938 (decoder confidence: 0.778) |
| Gate at threshold, held-out: incidents kept / unrelated rejected | 85.7% / 81.7% |
| Whole-log mode: precision / recall / found and exactly right | 89.8% / 91.8% / 72.1% |
| Real Android log, 2,000-line sample: unrelated warnings and errors kept by the gate | 0 of 173 |
| Real Android log, full, first gate: unrelated warnings and errors kept | 259 of 12,000 sampled (2.2%); 189 are one Thermal-daemon message |
| Gate refitted with 1,011 real lines: false alarms on 7,428 later real lines, before / after | 1.6% / 0.9% |
| Same, components it had examples of / components it never saw | 0.4% to 0.0% / 4.3% to 3.0% |
| Real log's multimedia messages, read and labelled: distinct / failures / of a kind Sluice knows | 155 / 35 / 6 |
| Of those known-kind real failures: kept by the gate / right event with the gate off / event and component both right | 0 / 3 / none of 6 |
| Pretrained LLM (Qwen2.5-0.5B-Instruct), fine-tuned with LoRA: held-out final | 97.7% against 72.3% for Sluice on the same 300 incidents (+25.3 points, +20.7 to +30.3) |
| Same, 3 more fine-tuning runs: held-out final | 95.0% to 99.0%, mean 97.7% (dev A: 74.7% to 82.3%) |
| Cascade, hand over when confidence is below 0.8: noisy | 96.2% with 10% handed to the LLM (Sluice alone 91.7%, LLM alone 96.0%) |
| Cascade, same rule: held-out final | 84.1% with 25% handed over; 91.4% with half handed over (Sluice alone 72.3%, LLM alone 97.7%) |
| Share of Sluice's errors on held-out final with confidence below 0.8 | 48% |
| Same LLM, only prompted: held-out final | 0.3% |
| LLM size / LoRA adapter / fine-tuning time | 494 M parameters (383 times Sluice) / 8,798,208 trainable (1.8%) / 7.3 min on a Tesla T4 |
| One incident: fine-tuned LLM on the GPU / Sluice on the same machine's CPU | 2,773 ms (156 ms each in batches of 32) / 39.6 ms |
| Same LLM with the adapter merged into the weights | 1,467 ms (2,811 ms unmerged in that session) |
| Fine-tuned LLM without a constraint: valid records / invented values, worst test set | 94.7% / 0.3% |
| Audio adapter (rank 8, attention + FFN) | 108,544 parameters, 434 kB |
| Audio exact match with adapter / held-out | 93.3% / 28.0% |
| Same, over 3 seeds | mean 92.1%, range 91.0% to 93.3% |
| Original subsystems with adapter on | 95.2% |
| Full fine-tune, audio / original | 95.0% / 96.3% |

## The story to tell (it is true, and it is the best part)

Three iterations, same architecture, every fix on the data side, every
diagnosis from a SQL query over stored predictions.

1. **First run looked great and wasn't.** 98.7% in
   distribution, 18.8% on held-out phrasing. Event
   F1 on held-out templates was 39.3%. Five
   templates per event: the model had memorised sentence shapes.
2. **Fix: fragment-composed training messages**, variable context length,
   token dropout. Cue phrases use training vocabulary only, and a unit test
   enforces it so the fix cannot leak test wording. Noisy input went from
   71.9% to 88.6%.
3. **Second held-out set, second surprise.** On plain rewordings (dev B) the
   model scored 56.0% and my own regex baseline
   scored 81.1%. One GROUP BY found it: component names seen in training were
   copied 99.7% correctly, held-out
   names 13.2%. Numbers were
   sampled in training, so the model learned to copy them. Names came from a
   list of seventeen, so it memorised them.
4. **Fix: sample the names too.** A third of component names are random
   strings; device names are drawn per incident.
5. **I had now read both held-out sets, so neither was a test set any more.**
   I wrote a third (templates, component names and device families), before
   training the final model, and scored it once:
   71.7% against 58.9% for
   the baseline.
6. **I know what is still broken and why.** On free paraphrase (dev A) it is
   at 40.2%. A model with no pretraining cannot know
   that "scanout ran dry" means underrun. That is what the confidence
   threshold and the LLM fallback are for.

7. **Then I tested my own premise.** The whole project assumes a small
   from-scratch model is the right tool. So I fine-tuned a pretrained
   494 M-parameter LLM with LoRA on the same 9,000
   incidents (7.3 minutes on a free GPU) and scored it on the
   same incidents. It won: 97.7%
   against 72.3% on the final held-out
   set, 82.0% against
   39.0% on free paraphrase. Three more
   runs with seeds 0 to 2 gave 95.0% to 99.0% on
   the final set, so it was not a lucky run. Prompted without fine-tuning the
   same LLM gets at most 2.0%.
8. **So I used both.** Sluice answers first and hands over only what it is
   unsure about. On noisy input, a threshold of 0.8 gives
   96.2% with 10% of incidents reaching the
   LLM, the LLM's own accuracy. On the final held-out set it gives
   84.1% with 25% handed over, well short
   of the LLM's 97.7%, because Sluice is often sure and wrong
   on new wording: that threshold catches 48% of its errors.
9. **And I ran it on a real phone log.** The first relevance gate wrongly
   kept 2.2% of the unrelated warnings and errors I sampled.
   I refitted it with 1,011 real lines and compared both gates on
   later lines of the log: false alarms went from 1.6% to
   0.9%, and to
   0.0% for components it had examples of, but only from
   4.3% to 3.0% for components it had
   never seen. Then I read the log's own multimedia messages:
   35 real failure messages, 6 of a kind on
   my event list, and Sluice found none of them. My event
   list was invented; real failures are mostly other kinds.

The general lesson, in one sentence: *a model copies what was sampled in
training and memorises what was enumerated.* And the second one: *measure the
alternative you argued against; here it was better, and knowing by how much
and at what cost is worth more than the argument.* And the third: *test on
real data early; generated data told me the method works and hid that the
event list was wrong.*

## Questions you should expect

**Why not just call a big LLM with a JSON schema?**
Three reasons: proprietary logs cannot go to an external API; cost and latency
per line (this is ~30.1 ms on a CPU); and a JSON
schema guarantees shape, not that the error code was in the input. I keep the
LLM as the fallback for inputs the small model is unsure about.

**Why train from scratch instead of fine-tuning a pretrained model?**
I did both, and the fine-tuned pretrained model is more accurate. The
from-scratch model came first because the build machine had two CPU cores and
no model hub, and because a model small enough to read end to end is one I
can explain line by line. Then I
fine-tuned Qwen2.5-0.5B with LoRA on a free Colab GPU:
97.7% against
72.3% on the final held-out set. What
the from-scratch model keeps is size (383 times smaller),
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
pointer-generator mixture: 55.2% in distribution and
38.0% on the final held-out set, against
98.9% and 71.7%. With the
constraint off it invents a value in
55.6% of held-out records, against
8.7%. Why so large: with
811 tokens and no pretraining, a decoder that has to *spell* a
random device name or error code from memory of the encoder states is doing
something much harder than pointing at it. Two caveats to volunteer: it is
one training run each, and the no-copy model keeps its copy-attention
parameters allocated but unused, so the parameter count is the same.

**How do you know the difference to the baseline is real?**
Bootstrap over the 900 test incidents and a paired test (`stats.py`). On the
final held-out set the difference is +12.8 points (95% interval +10.0 to +15.6, p < 0.001). On dev B it is
−0.2 points (95% interval −3.2 to +3.0, p = 0.94): no measurable difference, and I say so. The intervals
cover test sampling only; the base model was trained once.

**What happens when you give it a line that is not a multimedia incident?**
The decoder cannot refuse, so it will name one of its events. That is why
whole-log mode has a relevance gate: a logistic regression on the frozen
encoder's mean- and max-pooled states, 257 parameters. On held-out wording
its AUROC is 0.9379; thresholding the
decoder's own confidence gives 0.7776.
At the shipped threshold it keeps 85.7%
of held-out incidents and rejects
81.7% of unrelated lines. Be ready
for the follow-up "why is confidence so bad at this?": the model is trained
only on incidents, so its probabilities say which incident, never whether.
And the honest weaknesses: the generated unrelated lines are of about thirty
kinds and the real ones come from a single phone's log; I chose mean-plus-max
pooling after looking at held-out lines;
with the audio adapter merged the held-out AUROC falls to
0.7869.

**Has it ever seen a real log?**
Yes, and it does not work there yet. I ran three tests on the Android log of
the Loghub collection, a real phone, about 1.56 million lines.
One, false alarms: the first gate, fitted on generated lines only, wrongly
kept 259 of 12,000 sampled warnings and errors,
2.2%, most of them one `Thermal-daemon` message about an
invalid battery temperature. Two, the fix: I refitted the gate with
1,011 real unrelated lines from the first half of the log and half
of its components, and tested both gates on 7,428 later lines. False
alarms went from 1.6% to 0.9%: to
0.0% for components it had examples of, and only from
4.3% to 3.0% for components it never
saw. Real examples fix what they cover and do not generalise. Three, finding
real failures: I went through all 155 distinct warning and
error messages from the log's camera, codec, display and audio components.
35 report a failure, only 6 of a kind on my
event list, and the gate kept none of those
6. With the gate off Sluice named the right event for
3 and got the component name right as well for
none (each time it stopped copying one token early:
`VideoCapabiliti`).

Two follow-ups to be ready for. "Is 0.0% real?" Mostly it is
memory: 4,980 of the 5,182 later lines from known
components repeat a message the gate was shown. On the 202 lines
with new messages it also kept none, but that is a small sample. "Who
labelled the messages?" A first pass was made with an AI assistant, reading
each message; it is one reading, not a domain expert's, and the labels are in
`artifacts/real_media_labels.json`. Read the failure labels yourself before
the interview so that you can say which ones you checked.

**Your own numbers say the LLM is better. So what would you ship?**
It depends on where it runs. On a server with a GPU: the fine-tuned LLM, with
my constrained decoder put on top of it, because unconstrained it returned
invalid records up to 5.3% of the time on the hardest set. On
a phone, in a browser or on a CPU-only machine: Sluice, at
39.6 ms an incident against 2.8 s for the LLM
on a GPU (about 156 ms each when batched), and 1.3 MB against
about 1.0 GB. In between, both: Sluice first, the LLM only when
Sluice's confidence is below 0.8. On noisy input that gives
96.2% with 10% of requests reaching the
LLM, which is the LLM's own accuracy, at an estimated
180 ms an incident on average instead of
1,470 (my estimate from the two measured times; I did not run
them as one service). And the step that improves the small model itself: use
the LLM as a teacher, label a large amount of varied and real text with it,
and train the small model on that. The gap is largest exactly where Sluice
lacks language knowledge, so that is what distillation should buy back.

**Why does the cascade not close the gap on new wording?**
Because it can only hand over what Sluice doubts. On the final held-out set a
threshold of 0.8 hands over 25% of incidents and lifts
accuracy from 72.3% to 84.1%; handing over
half gives 91.4%; the LLM alone gets 97.7%.
Only 48% of Sluice's errors there have confidence below
0.8. The rest it is sure about, so they are never handed over. The likely reason: the model was
trained only on incidents in familiar wording, so its confidence says little
about wording it has never seen. Better calibration, or a separate
"have I seen this wording" check like the relevance gate, is what would raise
it. On noisy but familiar input the confidence is informative, and the
cascade works.

**Why does the fine-tuned LLM generalise where yours does not?**
The likely reason is pretraining; I did not run an experiment that isolates
it. My held-out sets change the wording, the component names and the device
families. A model pretrained on a large amount of text already relates "ran
dry" to "underrun" and has seen many kinds of identifier; mine has only its
9,000 training incidents. In distribution the
two are level (100.0% and
99.7%); the gap opens with distance from
the training wording: +4.0
points on noisy input,
+25.3 on the final
held-out set, +43.0 on free
paraphrase.

**Why did prompting the same LLM fail?**
At most 2.0% exact match, with the schema and two worked
examples in the prompt. Exact match is strict: all eleven fields must be
right. No more than 55.3% of its answers were even
valid records, and at least 15.7% contained a value
that is not in the log. The likely reason is size: a 494 M
model does not reliably follow a schema with three lists of allowed values
from a prompt alone. I did not do an error analysis beyond those rates, and I
did not measure a larger model, which may well do better prompted.
The point for this project: at a size you can run cheaply, fine-tuning is
what makes the difference, not the prompt.

**Is that comparison fair?**
Same 9,000 training incidents, same 300 test incidents
per set, settings fixed before the run, final set scored once, paired
difference with a bootstrap interval. It is unfair to the LLM in two ways: it
decodes without a constraint and I ran no hyperparameter search. Its speed is
plain `generate`; merging the adapter into the weights took a single request
from 2,811 to 1,467 ms. The table is one run. I repeated
the fine-tuning 3 times and got 95.0% to
99.0% on the final set, so I would not quote the second
decimal, and a few points between two runs mean nothing, but a
+20.7-point lower bound
is not noise. One detail to know: the first run and the first repeat share
seed 0 and still differ, because training on a GPU does not repeat bit for
bit.

**The notebook first crashed with out-of-memory. What happened?**
(Only if they ask about the notebook.) The first version computed scores over
the 152,000-token vocabulary for every position of 16 examples at once, about
6 GB for the scores alone. The loss only uses the answer positions, so I now
score only those, and run 8 examples per pass with gradients accumulated to a
batch of 16. Same loss and gradients, checked against the library's own; peak
memory 8.3 GB on a 15 GB GPU.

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
At rank 8, q,v-only adapters reach 46.3% on
audio against 93.3% with the feed-forward
layers included. The original LoRA paper adapts q and v in large pretrained
models, where the frozen network already knows the target vocabulary. Here
the six new event names have to be *spelled* through frozen embeddings by a
model that never produced them: steering attention changes where the model
looks, while FFN adapters change what each position writes. That is my
explanation, not something I isolated with a further experiment.

**Why rank 8?**
From the sweep: 44.7% at rank 1,
87.3% at 4,
93.3% at 8,
94.0% at 16. Rank 8 is where the curve
flattens. Ranks 4, 8 and 16 were repeated with three seeds: means
86.2%, 92.1% and
94.8%, with ranges of
82.3% to 89.0%, 91.0% to 93.3% and
94.0% to 95.7%. So rank 16 is better than rank 8 by about
two and a half points for twice the size, and the shipped rank-8 adapter is
the best of its three seeds; quote the mean. Learning rate mattered as much
as rank: 53.7% at 1e-3,
93.3% at 5e-3,
83.7% at 2e-2 (single runs).

**What about forgetting?**
Without replay, both methods learn audio and lose everything else: original
subsystems drop to 0.0% (adapter) and
1.3% (full fine-tune). Mixing in an equal
number of base incidents keeps them at 95.2% and
96.3%. That is still below the
98.9% of the untouched base model: sharing one set of
adapted weights costs a few points on the old subsystems. The base model is
one switch away, because its weights are never modified. Full fine-tuning is
slightly ahead on accuracy; the adapter wins on size
(434 kB against a full copy of the model) and
on keeping one base model for every team.

**How many labels does a new team need?**
62.7% with 50,
72.7% with 100,
89.0% with 200,
91.0% with 400,
93.3% with 800. A couple of hundred gets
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
It scores 88.8% in distribution and
58.9% on the final held-out set, so it is not a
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
Start with the event list, because that is what the real log showed to be
wrong: of 35 real failure messages only 6
were of a kind I had an event for. So first read a few thousand real failure
lines from the target devices and derive the events from them. Then label a
few thousand incidents with the fine-tuned LLM plus spot checks, keep the
schema mechanism, fine-tune both models, and hold out whole devices or
builds as the test set. Feed the gate unrelated lines from many devices, not
one. The database, the evaluation and the three runtimes stay as they are.

**What are the weaknesses?**
Synthetic data, and it does not transfer: on a real phone log it found none
of the 6 real failures of a kind it knows, and most real
failures were kinds it does not know. No pretraining, and a fine-tuned
pretrained LLM beats it by 20 to 43
points on held-out phrasing. The relevance gate still keeps
3.0% of real error lines from components it has no
examples of. Its confidence is poorly calibrated on new wording, which limits
the cascade. One incident per input, and whole-log mode reads one line at a
time. Greedy decoding. The base model trained once. The LLM comparison is one
small model; the cascade is worked out from stored answers, not run as a
service. The real-log labels are one reading. Say these before you are asked.

**Transformer basics they may probe:** scaled dot-product attention and why
the √d; pre- vs post-layer-norm; why causal masking; what the key/value cache
saves at inference (see `makeDecoder` in `web/engine.js`); weight tying;
warm-up and cosine decay; why AdamW; what gradient clipping protects against.

## A demo, in the order the site is built

Open the site a few minutes early so the API is awake (the pill at the top
right says "API online").

The site carries its own notes, and little else: the pages show, and the
explaining is yours. **Tour** (the green button on the start page, and the pill
at the top right on every other page) walks through ten stops and shows a
sentence or two to say at each; the arrow keys move between stops. The small
**i** beside each page title says what the page shows, and every other **i**
explains one term in plain words. If you lose your thread, open one and read
it out.

The pages are **Start, Try it, Results, How it works, Data, API**. Results
opens on five cards, one per finding; a card opens three or four large figures
and at most one thing to play with. The tables and figures that used to sit
behind them are in `RESULTS.md` and the slides.

The first visit opens with a seven-second intro: three captions that are your
opening lines. Any key or click skips it; the logo on the start page replays it.

0. **Start.** "A device writes a line like this when something fails. The
   tool fills in this form. The amber values are copied from the text." Point
   at an amber value: its place in the line lights up. Press **Unrelated
   line**: "and this one it sets aside, because it is not a failure it knows."
   Then **Open this line in Try it**.
1. **Try it.** Pick **Camera**. Point at a field: a line joins it to the place
   in the log it was copied from.
2. Change the error code and the device name in the log: the record follows
   as you type. "Values are copied, not recalled."
3. Press **Watch it write**. The record is written one piece at a time. The
   left box shows where the model is looking, the middle one the record so
   far, the right one the pieces it thought likely. Drag the slider back and
   forth. Press **Another example** a few times until a bar is crossed out in
   red: "here its first choice was not allowed, and the rule checker made it
   take the next one. The checker guarantees the form, not the meaning."
4. Pick **Audio**: the audio adapter switches itself on (Advanced settings
   shows it). "434 kB on top of frozen weights."
5. **Whole log file**, load the sample log. "400 lines. Only the warnings and
   errors are examined, and most of those are other components'." Open one
   incident: its line and its record.
6. **You vs Sluice.** Hand over the keyboard. Five lines the model never
   trained on, four choices each. "Reading these is harder than it looks, and
   the model does it in a few hundredths of a second." It can lose a round:
   that is the honest part.
7. **Results → How accurate is it?** "Almost always right on familiar wording,
   about seven in ten on wording it has never seen, ahead of a rule program."
8. **Results → Real phone logs.** "And this is where it fails. A real phone
   log: false alarms, a partial fix, and none of the real failures it has a
   name for found, because my event list was invented." Show **A false
   alarm** and **Failures it missed**. These two minutes are the strongest
   part of the demo; do not skip them.
9. **Results → Against an LLM.** "I measured the alternative, and it is more
   accurate. So I let them share the work." Drag the slider: "the further
   right, the more requests need the GPU and the more answers are right."
   Switch to **Familiar wording**: "here, handing over one request in ten
   already matches the big model."
10. **How it works.** Press **Follow a line through**, or click a box. Note
    that the relevance check is a branch off the encoder's output: the
    extractor still answers, and the check decides whether the record is
    reported. Then **Take a part out**: switch the copy head off and the score
    on new wording falls from 71.7% to
    38.0%; switch the schema constraint off and
    8.7% of records contain a made-up
    value. "That is why both parts are there."
11. **Data.** Press a question: the answer is worked out from the database on
    the spot. "Show me its mistakes" is the one to end on: "I can show you my
    failures." **View SQL** shows the query behind any answer.

If the API has a language-model key (`docs/DEPLOY.md`), two more things work.
**Ask a bigger model** on Try it sends the line to a hosted language model and
shows its record beside Sluice's, with differences marked. A box on Data takes
a question in plain words, has that model write the query, and shows the
answer and the SQL. Say this precisely: it is a general hosted model, not the
one you fine-tuned, and it was not measured. The measured comparison is the
fine-tuned model on the Results page. Saving a fix on Try it now answers
"Saved as training example #N" with a link to the live data: that is the
"maintain a database for training" line of the posting, shown working.

One thing to know before someone asks. The game scores only the kind of
failure, and on that one question the rule program is slightly better than
Sluice on the final held-out set (96.4% against 93.7%). The
rule program falls behind on the whole record, where the values have to be
found as well (58.9% against
71.7%). That is why the game is you against Sluice
only, and why the accuracy on the site is always the whole record.

Three things to say precisely, because an earlier version of the site was
loose about them:

* The relevance gate does not stop the extractor. It reads the encoder's
  output, and whole-log mode uses its score to decide whether a record is
  reported.
* Whole-log mode examines only lines at warning level or worse.
* A copied value is a run of the input with spaces ignored. That reads
  "4096 x 2160" as `4096x2160`, and it can also join two neighbouring pieces
  by mistake (16 values in the 900 final-set answers). So say "copied from
  the input", not "cannot be wrong".

## Make it yours: changes worth an evening each

* Train the no-copy ablation for twice as many steps and see how much of the
  gap is under-training: `python -m sluice.train --run nocopy --no-copy
  --steps 10000 --lr 2e-3`, then evaluate, export, `make_results.py`.
* Check the real-log labels. `artifacts/real_media_labels.json` holds one
  label per distinct message; the 35 failures are quoted
  there. Read them, change any you disagree with, then run
  `python scripts/real_logs.py --full` (downloads the log) and
  `python scripts/real_media.py`. Being able to say "I checked the labels and
  changed these two" is worth a lot.
* Derive events from the 29 real failure messages Sluice has
  no event for: add templates for a few of them in `datagen.py`, train an
  adapter, re-run `scripts/real_media.py` and report how many it now finds.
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
* Repeat the notebook with the 1.5 B model and report whether the gap to
  Sluice and the spread over seeds change.
* Calibrate Sluice's confidence (temperature scaling on the validation set)
  and re-run `scripts/cascade.py`: does the cascade recover more on held-out
  wording?
