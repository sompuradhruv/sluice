#!/usr/bin/env bash
# Reproduces every number in the project, in order.  About two hours on 2 CPU cores, no GPU.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/build_data.py 700                                   # dataset + tokenizer + database
python3 -m sluice.train --run base --steps 5000 --lr 2e-3           # base model (~27 min)
python3 -m sluice.train --run nocopy --no-copy --steps 5000 --lr 2e-3   # ablation: the same model without the copy head
python3 -m sluice.evaluate                                          # base, constraint off, int8, no-copy
python3 -m sluice.baseline                                          # classical baseline
# LoRA / full fine-tuning study: 26 short runs (18 settings + two extra seeds for the main ones),
# two processes side by side (one thread each beats one process with two)
python3 -m sluice.finetune --sweep --shard 0/2 --threads 1 &
python3 -m sluice.finetune --sweep --shard 1/2 --threads 1 &
wait
python3 -m sluice.export                                            # browser/API model, adapter, data
python3 -m sluice.gate                                              # relevance gate: fit the probe on the exported model, score it
python3 -m sluice.export                                            # again, now with the gate: whole-log scores, sample log, parity fixtures
python3 scripts/make_results.py                                     # docs/RESULTS.md and number tokens in the docs
pytest -q                                                           # includes NumPy runtime == PyTorch
node tests/js_parity.mjs                                            # JavaScript runtime == PyTorch
