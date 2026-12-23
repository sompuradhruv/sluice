# Sluice

**Mines raw multimedia-pipeline logs into structured incident records, with a
{{params_m}} M-parameter transformer written and trained from scratch, served by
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
{{llmpct:splits.test_final.llm_finetuned.exact}} against
{{llmpct:splits.test_final.sluice.exact.0}} exact match on the same held-out
incidents. Sluice is {{llmd:params_ratio}} times smaller and needs no GPU. Both
are measured here, with the trade-off, under
[Against a pretrained LLM](#against-a-pretrained-llm). Training data is
synthetic, and on a real phone log whole-log mode raises false alarms
([On real logs](#on-real-logs)).

## What is in here

| | |
|---|---|
| **Model** | Encoder-decoder transformer with a pointer-generator copy head, written from scratch in PyTorch (`sluice/model.py`). {{params}} parameters. |
| **Structured output** | A state machine constrains decoding to the record schema and, for copied fields, to spans of the input (`sluice/constrain.py`). Output is always valid; values cannot be invented. |
| **Fine-tuning** | LoRA adapters for onboarding a new subsystem, with a sweep over rank, placement, learning rate and label budget, compared against full fine-tuning and measured for forgetting (`sluice/finetune.py`). |
| **Database** | One SQLite file holds the labelled data, every run's config and metrics, per-sample predictions and training curves. Reported numbers are SQL views over it (`sluice/schema.sql`). |
| **Live data** | The API logs each request (event type, scores, timing; never the text) and stores records people confirm or fix on the site, validated against the schema and the text. PostgreSQL through SQLAlchemy, SQLite locally; tests run on both (`sluice/live.py`). |
| **Whole-log mode** | A linear probe on the frozen encoder scores whether a line is an incident the model knows at all, so a full logcat capture can be mined line by line (`sluice/gate.py`, `sluice/mine.py`). |
| **Evaluation** | In-distribution, held-out-phrasing and noisy test sets; a classical baseline; ablations for the copy head, the schema constraint and int8 quantization; bootstrap intervals and a paired test (`sluice/evaluate.py`, `sluice/baseline.py`, `sluice/stats.py`). |
| **Deployment** | The same weights run in three runtimes held to identical output tokens by tests: PyTorch for training, NumPy behind the API (`sluice/runtime_np.py`), and dependency-free JavaScript in the browser (`web/engine.js`). The site is static files on GitHub Pages; the API is a free Render service. |
| **Integration** | REST API, MCP server, LangChain tool, CLI, and an LLM cascade for low-confidence inputs (`sluice/api.py`, `mcp_server.py`, `langchain_tool.py`, `llm.py`). |
| **Docs** | [Design](docs/DESIGN.md) · [Literature survey](docs/LITERATURE.md) · [Results](docs/RESULTS.md) · [Deploying](docs/DEPLOY.md) |

## Results

900 test incidents per set. **Held-out, final** is the number to trust for
unseen phrasing: its 36 message templates, component names and device families
were written before the final model was trained, and it was scored once. Dev A
and dev B are earlier held-out sets that were read during error analysis. Noisy
adds typos, shouting and two to four unrelated lines.

{{table:headline}}

On the final held-out set the 95% bootstrap interval for Sluice is
{{ci:test_final.base}}, and the paired difference to the baseline is
{{diff:test_final}}. On dev B the two are not distinguishable ({{diff:test_fresh}}).

Under the schema constraint every record is schema-valid and no copied value is
invented, on every set. With the constraint off, {{pct:base-unconstrained.test_final.halluc}}
of held-out records contain a value that is not in the input.

Trained without the copy head, the same architecture reaches
{{pct:nocopy.test_id.exact}} in distribution and {{pct:nocopy.test_final.exact}}
on the final held-out set, against {{pct:base.test_id.exact}} and
{{pct:base.test_final.exact}} with it.

Adding a fourth subsystem (audio) with a rank-8 LoRA adapter
({{cfg:lora-ff-r8.trainable_params}} parameters, {{kb:lora-ff-r8.update_bytes_fp32}} kB) reaches
{{seed:lora-ff-r8.audio.mean}} exact match on audio (mean of {{seed:lora-ff-r8.n}} seeds,
range {{seed:lora-ff-r8.audio.range}}), with the original subsystems at
{{seed:lora-ff-r8.original.mean}} while the adapter is on
({{pct:base.test_id.exact}} without it; the base weights are never modified).

Whole-log mode: the relevance gate separates incident lines from other
components' warnings and errors with an area under the ROC curve of
{{raw:gate.base.held_out.probe_auroc}} on held-out wording (the decoder's own
confidence manages {{raw:gate.base.held_out.confidence_auroc}}). On generated
400-line logs with held-out wording it reports incidents with
{{pct:mine.precision}} precision and {{pct:mine.recall}} recall, and
{{pct:mine.end_to_end}} of labelled incidents come back with every field right.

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
then fine-tuned with a rank-{{llm:lora.rank}} LoRA adapter on the same
{{llm:n_train}} training incidents. {{llm:n_eval}} incidents per test set, the
same ones for every system.

{{table:llm}}

* **Prompting alone does not work at this size**: at most
  {{llmd:prompted_max}} exact match on any set, and no more than
  {{llmd:prompted_valid_max}} of its answers are valid records.
* **Fine-tuned, it is far more accurate on unseen phrasing**:
  {{llmpts:splits.test_final.finetuned_minus_sluice.diff}} points on the final
  held-out set (95% interval
  {{llmpts:splits.test_final.finetuned_minus_sluice.diff_lo}} to
  {{llmpts:splits.test_final.finetuned_minus_sluice.diff_hi}}), and
  {{llmd:held_gain_min}} to {{llmd:held_gain_max}} points across the three
  held-out sets. In distribution the two are level. The likely reason is
  pretrained language knowledge, which a from-scratch model lacks when the
  wording is new.
* **What Sluice keeps**: {{params}} parameters against {{llm:model_params}}
  ({{llmd:params_ratio}} times fewer); {{llm:sluice_cpu_ms}} ms per incident on
  a CPU, where the LLM took {{llmd:single_s}} s on a {{llm:gpu}} GPU for one
  incident and about {{llmd:batched_ms}} ms each in batches of 32 (not
  optimised); it runs in a browser tab; and its decoder cannot return an invalid
  record, where the unconstrained LLM's answers were valid
  {{llmd:valid_min}} to 100% of the time.
* **How far to trust it**: one fine-tuning run ({{llm:train_minutes}} minutes),
  settings fixed in advance, the final set scored once, 300 incidents per set,
  all on synthetic data.

The practical reading: with a GPU available, fine-tune the small LLM. Sluice is
the option for a phone, a browser or a CPU-only machine, and the next step is
to distil the LLM into it ([docs/DESIGN.md](docs/DESIGN.md)).

### On real logs

Whole-log mode has been run on real data only to count false alarms, and the
result shows what synthetic training costs.

* On the {{raw:real-android.lines}}-line Android sample of the
  [Loghub](https://github.com/logpai/loghub) collection, the relevance gate set
  aside all {{raw:real-android.candidates}} warning and error lines (none is a
  multimedia incident).
* On the full log ({{llmd:real_lines}} lines, {{llmd:real_candidates}} at
  warning level or worse), an evenly spaced sample of {{llmd:real_examined}}
  went through it. The gate wrongly kept {{llmd:real_kept}}
  ({{llmd:real_kept_pct}}); {{llmd:real_top_kept}} of those are a single
  `{{llmd:real_top}}` message. None of the kept lines came from a camera, codec
  or display component. At that rate the whole log would raise about
  {{llmd:real_scaled}} false alarms.

The log has no labels, so finding real incidents is not measured at all. The
gate was fitted on about thirty synthetic kinds of unrelated error; it needs
real ones before whole-log mode is usable on a device log.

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
              service, REST API, MCP server, LangChain tool, cascade, CLI
web/          the site: index.html, app.js, charts.js, engine.js (JS runtime), guide.js (tour, explanations), config.js, fonts,
              model.json, adapter, data
tests/        pytest suite and the JavaScript parity check
scripts/      build_data.py, run_experiments.sh, make_results.py, real_logs.py, configure_site.py, smoke_api.py
notebooks/    llm_comparison.ipynb: Sluice against a prompted and a LoRA-fine-tuned pretrained LLM (Colab, free GPU)
              followup.ipynb: three seeds of that comparison, and samples of a real phone log for the relevance gate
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
  are random. Real logs will need real labels and a fine-tuning pass.
* The model has no pretrained language knowledge. It generalises to new
  sentences built from familiar vocabulary and fails on paraphrases that share
  little of it ({{pct:base.test_ood.exact}} on the free-paraphrase set;
  [per-template results](docs/RESULTS.md#held-out-templates)). Those are what
  the confidence threshold and the LLM cascade are for.
* A fine-tuned pretrained LLM is {{llmd:held_gain_min}} to
  {{llmd:held_gain_max}} points more accurate on held-out phrasing (above). That
  comparison is one small model, one fine-tuning run and 300 incidents per test
  set. The cascade that escalates low-confidence inputs to an LLM is unit-tested
  against a stub, not benchmarked end to end.
* The relevance gate was fitted on synthetic lines from about thirty kinds of
  unrelated error. On held-out wording it keeps
  {{pct:gate.base.held_out.incidents_kept}} of incidents and rejects
  {{pct:gate.base.held_out.unrelated_rejected}} of unrelated lines. Whole-log
  output is a shortlist, not a verdict. On a real phone log it wrongly kept
  {{llmd:real_kept_pct}} of the unrelated warning and error lines sampled
  (above), and finding incidents in real logs is unmeasured.
* The base model and the no-copy ablation were each trained once. Three seeds
  were run for the main fine-tuning settings only; the intervals in the tables
  cover sampling of test incidents, not retraining.

MIT licensed.
