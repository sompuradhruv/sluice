# Literature survey

Scope: what has been tried for turning raw logs into structured data, and which
ideas from neighbouring fields solve the parts that log-parsing work leaves
open. Each entry says what the work does, and what this project took from it or
decided against. Titles, authors and identifiers were checked against arXiv or
the publisher's page in December 2026.

## 1. The problem as the log-analysis community frames it

**Template mining.** The classical task is *log parsing*: recover the constant
template of each line and treat the rest as parameters. Drain [1] is the
standard online method: a fixed-depth parse tree routes each line by length and
leading tokens, then matches it against a small set of template groups. It is
fast and needs no labels, but its output is a template id and a list of
anonymous parameters. It does not say that the third parameter is an error code
or that the template means "decoder failed to start".

**Benchmarks.** Loghub [2] collected 19 real-world log datasets, from
distributed systems to mobile systems, and is the base of most parsing
benchmarks. Its Android log is a real phone's system log without labels: it
has warnings and errors from camera, codec, display and audio components, but
no incident is marked and no field is labelled. That gap is why this project
ships a synthetic corpus with a held-out-phrasing split instead of reusing a
public one. The Android log is used here three ways (`scripts/real_logs.py`,
docs/RESULTS.md): as a negative test, counting how many unrelated warnings and
errors the relevance gate wrongly keeps; as a source of real unrelated lines to
refit that gate; and, after its multimedia messages were labelled by reading
them, as a first check of whether Sluice finds real failures. It does not:
most real failures in that log are of kinds outside this project's event list.

**LLMs for parsing.** Two recent lines of work replace heuristics with language
models:

* *Prompting.* DivLog [3] selects a handful of labelled examples per target line
  and asks a large model for the template in-context, with no training; it
  reports 98.1% parsing accuracy averaged over 16 datasets. The cost is one LLM
  call per line.
* *Prompting plus a cache.* LILAC [4] keeps the in-context approach but adds an
  adaptive parsing cache that stores and refines templates, so the LLM is only
  queried for lines the cache cannot explain. The authors frame it as the first
  practical LLM-based parser because query counts drop by orders of magnitude.

What this project takes from [3, 4]: the *division of labour*. A cheap path
answers most inputs and a large model is reserved for what the cheap path
cannot handle. Here the cheap path is a trained 1.3 M-parameter model rather
than a template cache, and the hand-off signal is the model's own confidence
(section 5).

What it does differently: all of the above extract *templates*. The target
here is a typed record (subsystem, event type, error code, device, ...) that a
dashboard or an agent can use directly. That is closer to information
extraction than to template mining.

## 2. Extraction as structure generation

UIE [5] showed that entity, relation and event extraction can share one
text-to-structure generator instead of task-specific taggers: the model emits a
linearised structure and a schema prompt selects what to extract.

Taken: generate the record as a token sequence, key by key. One decoder then
handles both kinds of field: closed-set fields (event type) and values lifted
from the text (error code).

Not taken: a tagger (BIO labels over input tokens) would be the classical
alternative and is cheaper per step. It was rejected because it cannot produce
the enum fields without separate classification heads, and because adapters
that add new event types would need new output classes. A generated label is
spelled with existing tokens, so a new event type needs no new parameters.

## 3. Copying

Pointer Networks [6] introduced attention used *as* the output distribution:
the model points at input positions. See et al. [7] combined pointing with a
normal vocabulary softmax through a learned gate (the pointer-generator), so a
model can copy rare tokens and still generate common ones.

Taken: the pointer-generator head, unchanged in form. Error codes, device names
and resolutions are effectively unbounded vocabularies; copying is the only
sensible way to produce them. BPE [8] keeps the vocabulary closed, so the
"extended vocabulary" bookkeeping of the original paper is unnecessary.

Added: for copying to be *exact*, tokenization of a value must not depend on
its context. Standard BPE vocabularies attach a leading space to tokens, so
`imx766` after a space and after `=` are different sequences. This project
moves whitespace into a one-bit feature per token, after which a copied value
is always a contiguous run of input tokens. That property is what makes the
span constraint below possible.

## 4. Constrained decoding

PICARD [9] rejects tokens that cannot lead to valid SQL while decoding from a
fine-tuned model, by running an incremental parser alongside beam search.
Willard and Louf [10] reformulate the idea as a finite-state machine over the
vocabulary, built once from a regular expression or grammar, so the set of
allowed tokens at each step is a table lookup. Geng et al. [11] argue grammar
constraints are a general recipe for structured NLP tasks and introduce
*input-dependent* grammars, where the allowed outputs depend on the input.

Taken: an FSM over the record schema ([10]), with an input-dependent part
([11]): a copy field may only be a contiguous span of the current input.
General JSON-schema constraints guarantee the *shape* of the output; the span
rule also guarantees that a value was not invented. Measured effect: see the
"constraint off" rows in `docs/RESULTS.md`.

Not taken: beam search as in [9]. Records are short and greedy decoding under
the constraint was already at the accuracy ceiling in distribution; beam search
would multiply latency for the browser build.

## 5. Knowing when not to answer

FrugalGPT [12] formalises LLM cascades: send a query to a cheap model first and
escalate only when a scorer judges the answer unreliable. Selective
classification [13] gives the evaluation tool: rank predictions by confidence
and plot accuracy against coverage.

Taken: the cascade design (`sluice/llm.py`) and the risk-coverage analysis
(Figure 7 on the site), which is how the escalation threshold is chosen.

The cascade was measured afterwards with a fine-tuned small LLM as the second
stage (`scripts/cascade.py`, docs/RESULTS.md). It matches that LLM on noisy
input while handing over about a tenth of the incidents, and recovers only part
of the gap on unseen wording, where the small model is often sure and wrong:
the cascade is only as good as the first model's confidence. Honest gap: this
is worked out from the two models' stored answers, and the code path that calls
a hosted LLM is still tested against a stub.

A different question from "is this answer right" is "is this input mine at
all". A decoder constrained to a schema cannot abstain, and on a whole log
most warnings and errors come from components the model was never trained on.
Hendrycks and Gimpel [22] set the standard baseline for this
out-of-distribution problem: threshold the model's own maximum softmax
probability, scored by AUROC. Alain and Bengio [23] introduced linear
classifier probes: a linear model fitted on a frozen network's intermediate
features, without touching the network.

Taken: both, as competitors. The relevance gate (`sluice/gate.py`) is a linear
probe on the frozen encoder's pooled states, and the decoder's confidence is
the baseline it is measured against, by AUROC on held-out lines as in [22].
The probe wins clearly on held-out wording (the numbers are in RESULTS.md).

Rejected for now: methods that change training (outlier exposure, an explicit
"none" class in the decoder). They are the better long-term answer, and they
would have meant retraining the base model after its final test set had been
scored.

## 6. Adapting a trained model

LoRA [14] freezes the trained weights and learns a low-rank update `B A` beside
chosen projections; only the factors are stored. QLoRA [15] showed the same
recipe works on top of a quantized base model.

Taken: LoRA for onboarding a new subsystem, with a sweep over rank, placement
(attention query/value only, all attention, attention plus feed-forward),
learning rate and label budget. Like [15], the deployed base is quantized (int8
in the browser) and the adapter stays in float.

The same recipe is also applied to a pretrained model as a point of comparison:
`notebooks/llm_comparison.ipynb` fine-tunes Qwen2.5-0.5B-Instruct [24] with LoRA
on this project's training set and scores it on the same test incidents.

Catastrophic forgetting [16] is the known risk when a model is adapted on new
data only. The study measures it directly, with and without replaying base
data during adaptation.

## 7. Compression

Knowledge distillation [17] trains a small student to imitate a large teacher.
Integer quantization [18] stores weights in 8 bits.

Taken: per-tensor symmetric int8 for the browser payload (weights only;
arithmetic stays in float32). Planned rather than done: using a large LLM as a
labelling teacher on real logs. The synthetic generator plays the teacher's role
in this version.

## 8. Building blocks

The transformer [19], pre-layer-norm residual blocks [20] for stable training
without long warm-up, and tying the input embedding to the output projection
[21].

## Summary table

| Need | Candidate approaches | Chosen | Why |
|---|---|---|---|
| Typed fields, not templates | Template miner + rules [1]; tagger; seq2seq [5]; LLM prompt [3, 4] | Seq2seq | One decoder for enum and copied fields; new labels need no new parameters |
| Unbounded values (codes, device ids) | Larger vocabulary; character model; copy head [6, 7] | Copy head | Exact by construction once whitespace is a feature bit |
| Always-valid output | Post-hoc validation and retry; FSM constraint [10]; incremental parser [9] | FSM with input spans [11] | Guarantee instead of retry; adds a no-invented-values guarantee |
| Privacy and cost | Hosted LLM per line [3]; cache [4]; small local model | Small local model, LLM fallback [12] | Proprietary logs stay on the machine; milliseconds per incident |
| New subsystem | Retrain; full fine-tune; LoRA [14] | LoRA with replay | Tens of kilobytes per team; base weights untouched |
| Lines that are not incidents at all | Confidence threshold [22]; "none" class; linear probe [23] | Linear probe on the frozen encoder | No retraining of a model whose test set was already scored; beats confidence on held-out lines |

## References

1. P. He, J. Zhu, Z. Zheng, M. R. Lyu. *Drain: An Online Log Parsing Approach with Fixed Depth Tree.* IEEE ICWS 2017.
2. J. Zhu, S. He, P. He, J. Liu, M. R. Lyu. *Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics.* ISSRE 2023. arXiv:2008.06448.
3. J. Xu, R. Yang, Y. Huo, C. Zhang, P. He. *DivLog: Log Parsing with Prompt Enhanced In-Context Learning.* ICSE 2024. arXiv:2307.09950.
4. Z. Jiang, J. Liu, Z. Chen, Y. Li, J. Huang, Y. Huo, P. He, J. Gu, M. R. Lyu. *LILAC: Log Parsing using LLMs with Adaptive Parsing Cache.* Proc. ACM Softw. Eng. 1 (FSE), 2024. arXiv:2310.01796.
5. Y. Lu, Q. Liu, D. Dai, X. Xiao, H. Lin, X. Han, L. Sun, H. Wu. *Unified Structure Generation for Universal Information Extraction.* ACL 2022. arXiv:2203.12277.
6. O. Vinyals, M. Fortunato, N. Jaitly. *Pointer Networks.* NeurIPS 2015. arXiv:1506.03134.
7. A. See, P. J. Liu, C. D. Manning. *Get To The Point: Summarization with Pointer-Generator Networks.* ACL 2017. arXiv:1704.04368.
8. R. Sennrich, B. Haddow, A. Birch. *Neural Machine Translation of Rare Words with Subword Units.* ACL 2016. arXiv:1508.07909.
9. T. Scholak, N. Schucher, D. Bahdanau. *PICARD: Parsing Incrementally for Constrained Auto-Regressive Decoding from Language Models.* EMNLP 2021. arXiv:2109.05093.
10. B. T. Willard, R. Louf. *Efficient Guided Generation for Large Language Models.* 2023. arXiv:2307.09702.
11. S. Geng, M. Josifoski, M. Peyrard, R. West. *Grammar-Constrained Decoding for Structured NLP Tasks without Finetuning.* EMNLP 2023. arXiv:2305.13971.
12. L. Chen, M. Zaharia, J. Zou. *FrugalGPT: How to Use Large Language Models While Reducing Cost and Improving Performance.* 2023. arXiv:2305.05176.
13. Y. Geifman, R. El-Yaniv. *Selective Classification for Deep Neural Networks.* NeurIPS 2017. arXiv:1705.08500.
14. E. J. Hu, Y. Shen, P. Wallis, Z. Allen-Zhu, Y. Li, S. Wang, L. Wang, W. Chen. *LoRA: Low-Rank Adaptation of Large Language Models.* ICLR 2022. arXiv:2106.09685.
15. T. Dettmers, A. Pagnoni, A. Holtzman, L. Zettlemoyer. *QLoRA: Efficient Finetuning of Quantized LLMs.* NeurIPS 2023. arXiv:2305.14314.
16. J. Kirkpatrick et al. *Overcoming catastrophic forgetting in neural networks.* PNAS 2017. arXiv:1612.00796.
17. G. Hinton, O. Vinyals, J. Dean. *Distilling the Knowledge in a Neural Network.* 2015. arXiv:1503.02531.
18. B. Jacob et al. *Quantization and Training of Neural Networks for Efficient Integer-Arithmetic-Only Inference.* CVPR 2018. arXiv:1712.05877.
19. A. Vaswani et al. *Attention Is All You Need.* NeurIPS 2017. arXiv:1706.03762.
20. R. Xiong et al. *On Layer Normalization in the Transformer Architecture.* ICML 2020. arXiv:2002.04745.
21. O. Press, L. Wolf. *Using the Output Embedding to Improve Language Models.* EACL 2017. arXiv:1608.05859.
22. D. Hendrycks, K. Gimpel. *A Baseline for Detecting Misclassified and Out-of-Distribution Examples in Neural Networks.* ICLR 2017. arXiv:1610.02136.
23. G. Alain, Y. Bengio. *Understanding intermediate layers using linear classifier probes.* 2016. arXiv:1610.01644.
24. Qwen Team. *Qwen2.5 Technical Report.* 2024. arXiv:2412.15115.
