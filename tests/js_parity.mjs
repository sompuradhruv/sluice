// Verifies the JavaScript runtime against PyTorch: same weights in, same token ids out.
//   node tests/js_parity.mjs
import { readFileSync, existsSync } from "node:fs";
import { Engine, candidates } from "../web/engine.js";

const root = new URL("..", import.meta.url).pathname;
const model = JSON.parse(readFileSync(root + "web/model.json", "utf8"));
const fx = JSON.parse(readFileSync(root + "tests/parity_fixtures.json", "utf8"));
const base = new Engine(model);
let fail = 0, total = 0, ms = [];

function check(engine, cases, constrained, label) {
  let bad = 0, tokBad = 0;
  for (const c of cases) {
    const src = engine.tok.encode(c.text, engine.config.max_src).ids;
    if (JSON.stringify(src) !== JSON.stringify(c.src)) tokBad++;
    const r = engine.extract(c.text, { constrained });
    ms.push(r.ms.total);
    if (JSON.stringify(r.ids) !== JSON.stringify(c.ids)) { bad++; if (bad <= 2) console.log("  mismatch:", c.text.slice(0, 90), "\n   js:", JSON.stringify(r.record)); }
  }
  console.log(`${label.padEnd(28)} tokenizer ${cases.length - tokBad}/${cases.length}   decode ${cases.length - bad}/${cases.length}`);
  fail += bad + tokBad; total += cases.length;
}

check(base, fx.base, true, "base, constrained");
check(base, fx.base_unconstrained, false, "base, unconstrained");
if (fx.audio && existsSync(root + "web/adapter-audio.json")) {
  const audio = base.withAdapter(JSON.parse(readFileSync(root + "web/adapter-audio.json", "utf8")));
  check(audio, fx.audio, true, "base + audio adapter");
}
// relevance gate and candidate-line scan against the NumPy runtime
if (fx.base[0].rel !== undefined) {
  let bad = 0;
  for (const c of fx.base) if (Math.abs(base.extract(c.text).relevance - c.rel) > 2e-3) bad++;
  console.log(`${"relevance score".padEnd(28)} within 0.002 of NumPy: ${fx.base.length - bad}/${fx.base.length}`);
  fail += bad; total += fx.base.length;
}
if (fx.log) {
  const got = candidates(fx.log.text).map((c) => c.line), same = JSON.stringify(got) === JSON.stringify(fx.log.lines);
  console.log(`${"log line scan".padEnd(28)} ${same ? "same" : "DIFFERENT"} ${got.length} candidate lines as Python`);
  fail += same ? 0 : 1; total += 1;
}
ms.sort((a, b) => a - b);
console.log(`node latency per extraction: p50 ${ms[ms.length >> 1].toFixed(1)} ms, p95 ${ms[Math.floor(ms.length * 0.95)].toFixed(1)} ms`);
console.log(fail === 0 ? `PARITY OK (${total} cases)` : `PARITY FAILED: ${fail} mismatches in ${total}`);
process.exit(fail === 0 ? 0 : 1);
