# Sluice

**Mines raw multimedia-pipeline logs into structured incident records, with a
1.29 M-parameter transformer written and trained from scratch, served by
a small API with a database behind it.**

> Live demo: <https://sompuradhruv.github.io/sluice/> &nbsp;·&nbsp; hosting steps: [docs/DEPLOY.md](docs/DEPLOY.md)

```
<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110
<6>[ 5739.311207] thermal: thermal_zone3: temp 47765
```
```json
{"sub": "camera", "sev": "error", "comp": "exynos-is", "evt": "sensor_i2c_fail", "code": "-110", "dev": "imx766"}
```

Engineers on camera, video, display and audio teams read logs like the first
block all day. Sluice turns them into rows that can be counted, filtered and
handed to an agent, without sending proprietary logs to an external API. Give
it one incident or a whole log file: a relevance gate sets aside the warnings
and errors that belong to other components.

**Where it stands.** On unseen phrasing Sluice beats a classical baseline, and a
pretrained LLM fine-tuned on the same data beats Sluice:
97.7% against
72.3% exact match on the same held-out
incidents. Sluice is 383 times smaller and needs no GPU. Both
are measured here, with the trade-off, under
[Against a pretrained LLM](#against-a-pretrained-llm), and so is using the two
together. Training data is synthetic, and on a real phone log Sluice does not
work yet: unrelated errors raise false alarms, which real examples only partly
fix, and it found none of the log's real failures of a kind it knows
([On real logs](#on-real-logs)).

## What is in here

| | |
|---|---|
| **Model** | Encoder-decoder transformer with a pointer-generator copy head, written from scratch in PyTorch (`sluice/model.py`). 1,289,345 parameters. |
| **Structured output** | A state machine constrains decoding to the record schema and, for copied fields, to spans of the input (`sluice/constrain.py`). Output is always valid, and a copied value is always taken from the input: a run of it, with spaces ignored. |
| **Fine-tuning** | LoRA adapters for onboarding a new subsystem, with a sweep over rank, placement, learning rate and label budget, compared against full fine-tuning and measured for forgetting (`sluice/finetune.py`). |
| **Database** | One SQLite file holds the labelled data, every run's config and metrics, per-sample predictions and training curves. Reported numbers are SQL views over it (`sluice/schema.sql`). |
| **Live data** | The API logs each request (event type, scores, timing; never the text) and stores records people confirm or fix on the site, validated against the schema and the text. PostgreSQL through SQLAlchemy, SQLite locally; tests run on both (`sluice/live.py`). |
| **Whole-log mode** | A linear probe on the frozen encoder scores whether a line is an incident the model knows at all, so a full logcat capture can be mined line by line (`sluice/gate.py`, `sluice/mine.py`). |
| **Evaluation** | In-distribution, held-out-phrasing and noisy test sets; a classical baseline; ablations for the copy head, the schema constraint and int8 quantization; bootstrap intervals and a paired test (`sluice/evaluate.py`, `sluice/baseline.py`, `sluice/stats.py`). |
| **Against an LLM, and on real logs** | A pretrained LLM prompted and LoRA-fine-tuned on the same data and scored on the same incidents (`notebooks/`), the two chained as a cascade (`scripts/cascade.py`), and three tests on a real phone log, including hand labels for its multimedia messages (`scripts/real_logs.py`, `scripts/real_media.py`). |
| **Deployment** | The same weights run in three runtimes held to identical output tokens by tests: PyTorch for training, NumPy behind the API (`sluice/runtime_np.py`), and dependency-free JavaScript in the browser (`web/engine.js`). The site is static files on GitHub Pages; the API is a free Render service. |
| **Integration** | REST API, MCP server, LangChain tool, CLI, and an LLM cascade for low-confidence inputs (`sluice/api.py`, `mcp_server.py`, `langchain_tool.py`, `llm.py`). |
| **Docs** | [Design](docs/DESIGN.md) · [Literature survey](docs/LITERATURE.md) · [Results](docs/RESULTS.md) · [Deploying](docs/DEPLOY.md) |

## Results

900 test incidents per set. **Held-out, final** is the number to trust for
unseen phrasing: its 36 message templates, component names and device families
were written before the final model was trained, and it was scored once. Dev A
and dev B are earlier held-out sets that were read during error analysis. Noisy
adds typos, shouting and two to four unrelated lines.

| Exact match | In distribution | Held-out, final | Held-out, dev B | Held-out, dev A | Noisy |
|---|---:|---:|---:|---:|---:|
| **Sluice** | 98.9% | 71.7% | 79.3% | 40.2% | 92.0% |
| Classical baseline | 88.8% | 58.9% | 79.6% | 34.1% | 85.3% |
| Sluice, constraint off | 97.0% | 68.9% | 75.4% | 38.2% | 90.4% |
| No copy head | 55.2% | 38.0% | 41.2% | 25.6% | 40.1% |
| No copy head, constraint off | 31.9% | 26.6% | 23.6% | 16.6% | 22.6% |

On the final held-out set the 95% bootstrap interval for Sluice is
68.8% to 74.6%, and the paired difference to the baseline is
+12.8 points (95% interval +10.0 to +15.6, p < 0.001). On dev B the two are not distinguishable (−0.2 points (95% interval −3.2 to +3.0, p = 0.94)).

Under the schema constraint every record is schema-valid and every copied value
occurs in the input, spaces aside, on every set. (Ignoring spaces is what reads
“4096 x 2160” as `4096x2160`; it also lets the model join two neighbouring
pieces by mistake, which it does in 16 values of the 900 final-set answers.) With the constraint off, 8.7%
of held-out records contain a value that is not in the input.

Trained without the copy head, the same architecture reaches
55.2% in distribution and 38.0%
on the final held-out set, against 98.9% and
71.7% with it.

Adding a fourth subsystem (audio) with a rank-8 LoRA adapter
(108,544 parameters, 434 kB) reaches
92.1% exact match on audio (mean of 3 seeds,
range 91.0% to 93.3%), with the original subsystems at
95.0% while the adapter is on
(98.9% without it; the base weights are never modified).

Whole-log mode: the relevance gate separates incident lines from other
components' warnings and errors with an area under the ROC curve of
0.9379 on held-out wording (the decoder's own
confidence manages 0.7776). On generated
400-line logs with held-out wording it reports incidents with
89.8% precision and 91.8% recall, and
72.1% of labelled incidents come back with every field right.

It took three training iterations to get here, each driven by reading failures
in the database and each fixing the data rather than the model. The full
account, the sweep and the ablations are in [docs/RESULTS.md](docs/RESULTS.md)
and [docs/DESIGN.md](docs/DESIGN.md#7-evaluation-and-what-it-showed).

### Against a pretrained LLM

Sluice is trained from scratch, so the obvious question is what a pretrained
model does with the same data.
[`notebooks/llm_comparison.ipynb`](https://colab.research.google.com/github/sompuradhruv/sluice/blob/main/notebooks/llm_comparison.ipynb)
answers it on a free Colab GPU with Hugging Face `transformers` and `peft`:
Qwen2.5-0.5B-Instruct, first only prompted with the schema and two examples,
then fine-tuned with a rank-16 LoRA adapter on the same
9,000 training incidents. 300 incidents per test set, the
same ones for every system.

| Exact match | Sluice | LLM, fine-tuned | Difference, points (95% interval) | LLM, prompted | Baseline | Valid records, fine-tuned LLM | Invented values, fine-tuned LLM |
|---|---:|---:|---:|---:|---:|---:|---:|
| In distribution | 99.7% | **100.0%** | +0.3 (+0.0 to +1.0) | 2.0% | 89.7% | 100.0% | 0.0% |
| Held-out, final | 72.3% | **97.7%** | +25.3 (+20.7 to +30.3) | 0.3% | 56.0% | 99.3% | 0.0% |
| Held-out, dev B | 78.7% | **98.7%** | +20.0 (+15.3 to +24.7) | 1.3% | 81.0% | 100.0% | 0.0% |
| Held-out, dev A | 39.0% | **82.0%** | +43.0 (+36.3 to +49.7) | 0.0% | 35.0% | 94.7% | 0.0% |
| Noisy | 91.7% | **95.7%** | +4.0 (+0.3 to +7.7) | 0.7% | 85.7% | 99.0% | 0.3% |

* **Prompting alone does not work at this size**: at most
  2.0% exact match on any set, and no more than
  55.3% of its answers are valid records.
* **Fine-tuned, it is far more accurate on unseen phrasing**:
  +25.3 points on the final
  held-out set (95% interval
  +20.7 to
  +30.3), and
  20 to 43 points across the three
  held-out sets. In distribution the two are level. The likely reason is
  pretrained language knowledge, which a from-scratch model lacks when the
  wording is new.
* **What Sluice keeps**: 1,289,345 parameters against 494,032,768
  (383 times fewer); 39.6 ms per incident on
  a CPU, where the LLM took 2.8 s on a Tesla T4 GPU for one
  incident and about 156 ms each in batches of 32 (not
  optimised); it runs in a browser tab; and its decoder cannot return an invalid
  record, where the unconstrained LLM's answers were valid
  94.7% to 100% of the time.
* **How far to trust it**: the table is one fine-tuning run
  (7.3 minutes), settings fixed in advance, the final set
  scored once, 300 incidents per set, all on synthetic data. Fine-tuned
  3 more times ([`notebooks/followup.ipynb`](notebooks/followup.ipynb),
  seeds 0, 1 and 2) the LLM got 95.0% to 99.0% on
  the final held-out set, mean 97.7%, so the lead is not one
  lucky run. The runs differ by several points on the held-out sets, and even
  the two runs that share a seed differ: training on a GPU does not repeat bit
  for bit.

The practical reading: with a GPU available, fine-tune the small LLM. Sluice is
the option for a phone, a browser or a CPU-only machine.

### Using both

The two can be chained: Sluice answers every incident, and only when its
confidence is below a threshold is the fine-tuned LLM's answer used instead.
`scripts/cascade.py` works this out from both models' stored answers to the
same incidents (LLM: mean of 3 seeds; thresholds fixed in advance).

| Test set | Sluice alone | Sluice, then the LLM when confidence is below 0.8 | Handed to the LLM | LLM alone |
|---|---:|---:|---:|---:|
| Noisy | 91.7% | **96.2%** | 10% | 96.0% |
| Held-out, final | 72.3% | **84.1%** | 25% | 97.7% |
| Held-out, dev A | 39.0% | **65.2%** | 43% | 78.1% |

On noisy but familiar input the pair matches the LLM while the LLM sees one
incident in ten. On unseen wording it closes only part of the gap, because
Sluice is often sure and wrong there: a threshold of 0.8 catches
48% of its errors on the final held-out set. All thresholds
and test sets are in [docs/RESULTS.md](docs/RESULTS.md). The two models were
not run together as one service. The other next step is to distil the LLM into
Sluice ([docs/DESIGN.md](docs/DESIGN.md)).

### On real logs

Sluice does not work on a real phone log yet. Three tests on the Android logs
of the [Loghub](https://github.com/logpai/loghub) collection (a
2,000-line sample and the full log of about
1.56 million lines) show where it fails.

* **False alarms.** The first relevance gate, fitted on generated lines only,
  set aside all 173 warning and error lines of the
  small sample. On the full log it wrongly kept 259 of
  12,000 sampled lines (2.2%),
  189 of them a single `Thermal-daemon` message.
* **The fix, and its limit.** The gate was refitted with 1,011 real
  unrelated lines from the first half of the log and half of its components.
  On 7,428 later lines its false alarms fell from 1.6% to
  0.9%: to 0.0% for components it had examples of,
  but only from 4.3% to 3.0% for
  components it had never seen. Real examples fix what they cover.
* **Finding real failures.** The log has 155 distinct warning
  and error messages from components that sound like camera, codec, display or
  audio. Read and labelled one by one, 35 report a failure,
  and only 6 of those are of a kind in Sluice's event list. The
  gate kept none of the 6. With the gate off,
  Sluice names the right event for 3 and gets event and
  component name both right for none.

The event list was written for this project, and real failures are mostly
other kinds, worded differently. A usable version would start from real logs:
a real event list, a few hundred labelled real incidents, and a fine-tune. The
labels are one reading of each message, a first pass made with an AI assistant
and not checked by a domain expert; they are in
[`artifacts/real_media_labels.json`](artifacts/real_media_labels.json). The
logs are downloaded by `scripts/real_logs.py` and not redistributed here.
Tables: [docs/RESULTS.md](docs/RESULTS.md).

## Quick start

To use it (no PyTorch needed; the trained model ships in `web/model.json`):

```bash
pip install -r requirements-serve.txt

python -m sluice.cli extract "E/CCodec( 912): hevc decoder init failed rc=-12 (3840x2160)"
python -m sluice.cli mine device.log --csv incidents.csv     # a whole log file
python -m sluice.cli serve                 # site + REST API on http://localhost:7860
```

To train, evaluate and test:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt

pytest && node tests/js_parity.mjs         # tests; NumPy and JavaScript runtimes against PyTorch
./scripts/run_experiments.sh               # rebuild everything from scratch (about 2 hours, 2 CPU cores)
```

To put it online for free (GitHub Pages for the site, Render for the API, Neon
for PostgreSQL): [docs/DEPLOY.md](docs/DEPLOY.md).

```python
from sluice.service import get_extractor
get_extractor().extract(["<log text>"], adapter=None)   # or adapter="audio"
```

MCP (desktop assistants, IDE agents): `{"mcpServers": {"sluice": {"command": "python", "args": ["-m", "sluice.mcp_server"]}}}`

## Layout

```
sluice/       schema, tokenizer, data generator, model, constrained decoder, training, fine-tuning,
              evaluation, baseline, statistics, relevance gate, log mining, export, NumPy runtime,
              service, REST API, MCP server, LangChain tool, cascade, CLI,
              assist.py (optional hosted language model: second opinion, question to SQL)
web/          the site: index.html, app.js, stories.js (results), diagram.js (how it works), game.js (You vs Sluice),
              intro.js, engine.js (JS runtime), worker.js, guide.js (tour, explanations), config.js, fonts,
              model.json, adapter, data
tests/        pytest suite and the JavaScript parity check
scripts/      build_data.py, run_experiments.sh, make_results.py, real_logs.py, real_media.py, cascade.py,
              configure_site.py, smoke_api.py
notebooks/    llm_comparison.ipynb: Sluice against a prompted and a LoRA-fine-tuned pretrained LLM (Colab, free GPU)
              followup.ipynb: three more seeds of that comparison, and samples of a real phone log for the relevance gate
render.yaml   the API as a free Render web service;  .github/workflows/  CI and GitHub Pages

The running system has three parts: the site (static files, `web/`), the API
(`sluice/api.py`, FastAPI over a NumPy runtime), and two databases. The
evaluation database is SQLite and read-only at run time. The live database
(`sluice/live.py`, PostgreSQL in the hosted set-up) is written by the API: a
log of every request it serves, without the request text, and the records
people confirm or fix on the site, which `python -m sluice.cli feedback pull`
turns into a new split of the training data.
artifacts/    trained weights, tokenizer, adapters, sluice.db
docs/         design, literature survey, results, deployment
```

## Limitations

* The training data is synthetic, generated by `sluice/datagen.py`. Component
  names come from open-source Android and mainline Linux; device identifiers
  are random. On a real phone log it found none of the real failures it could
  have found (above). Real logs need a real event list, real labels and a
  fine-tuning pass.
* The model has no pretrained language knowledge. It generalises to new
  sentences built from familiar vocabulary and fails on paraphrases that share
  little of it (40.2% on the free-paraphrase set;
  [per-template results](docs/RESULTS.md#held-out-templates)). Those are what
  the confidence threshold and the LLM cascade are for.
* A fine-tuned pretrained LLM is 20 to
  43 points more accurate on held-out phrasing (above). That
  comparison is one small model, four fine-tuning runs and 300 incidents per
  test set. The cascade is worked out from the two models' stored answers; the
  code path that calls an LLM (`sluice/llm.py`) is unit-tested against a stub,
  and the two were not run together as one service.
* The relevance gate was fitted on generated lines and about a thousand real
  unrelated lines from one phone's log. On held-out generated wording it keeps
  85.7% of incidents and rejects
  81.7% of unrelated lines. On the real
  log it still keeps 3.0% of error lines from components it
  has no examples of. Whole-log output is a shortlist, not a verdict.
* The labels for the real log's multimedia messages are one reading, not a
  domain expert's, on one log from one phone.
* The base model and the no-copy ablation were each trained once. Three seeds
  were run for the main fine-tuning settings only; the intervals in the tables
  cover sampling of test incidents, not retraining.

MIT licensed.
