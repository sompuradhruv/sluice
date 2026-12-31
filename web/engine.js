// Sluice inference runtime: tokenizer, transformer forward pass, copy head and
// schema-constrained decoder in plain JavaScript (no dependencies, no WASM).
//
// It mirrors sluice/tokenizer.py, sluice/model.py and sluice/constrain.py line
// for line.  tests/js_parity.mjs checks that it emits exactly the token ids
// PyTorch emits for the same weights.  Runs unchanged in browsers and Node.

export const PAD = 0, BOS = 1, EOS = 2, NL = 3, TS = 4, UNK = 5;
const ENUM_FIELDS = ["sub", "sev", "evt"];
const COPY_FIELDS = ["comp", "code", "dev", "codec", "res", "fps", "ms", "n"];
const REQUIRED = ["sub", "sev", "evt"];
const MAX_VALUE_TOKENS = 16;

function b64(s) {
  if (typeof atob === "function") {
    const bin = atob(s), out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  return new Uint8Array(Buffer.from(s, "base64"));
}

// ---------------------------------------------------------------- tokenizer
export class Tokenizer {
  constructor(t) {
    this.keys = t.keys;
    this.vocab = [...t.specials, ...t.keys.map((k) => `<${k}>`), ...t.chars, ...t.merges.map(([a, b]) => a + b)];
    this.id = new Map(this.vocab.map((s, i) => [s, i]));
    this.rank = new Map(t.merges.map(([a, b], i) => [a + "\u0000" + b, i]));
    this.keyId = Object.fromEntries(t.keys.map((k) => [k, this.id.get(`<${k}>`)]));
    this.keyOf = new Map(t.keys.map((k) => [this.keyId[k], k]));
    this.pre = t.pre_pattern;
    this.cache = new Map();
  }

  // -> [{piece, sp, start, end}]
  pretokenize(text) {
    const re = new RegExp(this.pre, "g"), out = [];
    let m;
    while ((m = re.exec(text)) !== null) {
      if (m[0].length === 0) { re.lastIndex++; continue; }
      let ws = m[1], piece = m[2];
      const start = m.index + ws.length;
      if (ws.includes("\n") && out.length) {
        out.push({ piece: "<nl>", sp: false, start: m.index, end: start });
        ws = "";
      }
      if (piece.length > 1 && !/^[A-Za-z0-9]+$/.test(piece)) piece = "<ts>";
      out.push({ piece, sp: ws.length > 0 && out.length > 0, start, end: start + m[2].length });
    }
    return out;
  }

  // BPE inside one pre-token -> array of piece strings
  bpeParts(word) {
    let parts = this.cache.get(word);
    if (parts) return parts;
    parts = Array.from(word);
    while (parts.length > 1) {
      let best = -1, bestI = -1;
      for (let i = 0; i < parts.length - 1; i++) {
        const r = this.rank.get(parts[i] + "\u0000" + parts[i + 1]);
        if (r !== undefined && (best < 0 || r < best)) { best = r; bestI = i; }
      }
      if (best < 0) break;
      parts.splice(bestI, 2, parts[bestI] + parts[bestI + 1]);
    }
    this.cache.set(word, parts);
    return parts;
  }

  // -> {ids, flags, spans:[[start,end]]}   spans index into the original text
  encode(text, maxLen) {
    const ids = [], flags = [], spans = [];
    for (const { piece, sp, start, end } of this.pretokenize(text)) {
      if (piece === "<ts>" || piece === "<nl>") {
        ids.push(piece === "<ts>" ? TS : NL); flags.push(sp ? 1 : 0); spans.push([start, end]);
        continue;
      }
      let off = start, first = true;
      for (const part of this.bpeParts(piece)) {
        ids.push(this.id.has(part) ? this.id.get(part) : UNK);
        flags.push(first && sp ? 1 : 0);
        spans.push([off, off + part.length]);
        off += part.length; first = false;
      }
    }
    if (maxLen && ids.length > maxLen) { ids.length = maxLen; flags.length = maxLen; spans.length = maxLen; }
    return { ids, flags, spans };
  }

  encodeValue(value) {
    const ids = [], re = /[A-Za-z]+|[0-9]+|[^ \t\n\r\f\v]/g;
    let m;
    while ((m = re.exec(value)) !== null) for (const p of this.bpeParts(m[0])) ids.push(this.id.has(p) ? this.id.get(p) : UNK);
    return ids;
  }

  decodeRecord(ids) {
    const rec = {};
    let key = null, buf = "";
    for (const i of ids) {
      if (i === EOS) break;
      if (this.keyOf.has(i)) { if (key !== null) rec[key] = buf; key = this.keyOf.get(i); buf = ""; }
      else if (key !== null && i > UNK) buf += this.vocab[i];
    }
    if (key !== null) rec[key] = buf;
    return rec;
  }
}

// ------------------------------------------------------- constrained decoding
class Trie {
  constructor() { this.children = new Map(); this.terminal = false; }
  add(ids) { let n = this; for (const i of ids) { if (!n.children.has(i)) n.children.set(i, new Trie()); n = n.children.get(i); } n.terminal = true; }
}

export class Grammar {
  constructor(tok, schema) {
    this.tok = tok; this.schema = schema; this.keys = tok.keys;
    this.keyIds = tok.keys.map((k) => tok.keyId[k]);
    this.keyIndex = new Map(this.keyIds.map((id, i) => [id, i]));
    this.required = tok.keys.map((k) => REQUIRED.includes(k));
    this.tries = new Map();
    const trie = (vals) => { const t = new Trie(); for (const v of vals) t.add(tok.encodeValue(v)); return t; };
    this.tries.set("sub", trie(schema.enums.sub));
    this.tries.set("sev", trie(schema.enums.sev));
    this.tries.set("evt", trie(schema.enums.evt));
    for (const [sub, evs] of Object.entries(schema.events)) this.tries.set("evt:" + sub, trie(evs));
  }
  nextKeys(last) {
    const out = [];
    for (let j = last + 1; j < this.keys.length; j++) { out.push(this.keyIds[j]); if (this.required[j]) return out; }
    out.push(EOS);
    return out;
  }
}

export class State {
  constructor(g, src) { this.g = g; this.src = src; this.last = -1; this.n = 0; this.node = null; this.pos = []; this.sub = null; this.buf = []; this.done = false; }
  allowed() {
    const g = this.g;
    if (this.done) return [EOS];
    if (this.last < 0) return g.nextKeys(-1);
    const field = g.keys[this.last];
    const closers = this.n > 0 ? g.nextKeys(this.last) : [];
    if (ENUM_FIELDS.includes(field)) return [...this.node.children.keys(), ...(this.node.terminal ? closers : [])];
    if (this.n === 0) {
      const s = [...new Set(this.src.filter((t) => t > UNK))].sort((a, b) => a - b);
      return s.length ? s : g.nextKeys(this.last);
    }
    if (this.n >= MAX_VALUE_TOKENS) return closers;
    const nxt = new Set();
    for (const p of this.pos) if (p + 1 < this.src.length && this.src[p + 1] > UNK) nxt.add(this.src[p + 1]);
    return [...[...nxt].sort((a, b) => a - b), ...closers];
  }
  advance(t) {
    const g = this.g;
    if (t === EOS) { this.close(); this.done = true; return; }
    if (g.keyIndex.has(t)) {
      this.close();
      this.last = g.keyIndex.get(t); this.n = 0; this.buf = [];
      const field = g.keys[this.last];
      this.node = field === "evt" && this.sub !== null && g.tries.has("evt:" + this.sub) ? g.tries.get("evt:" + this.sub) : g.tries.get(field) || null;
      this.pos = [];
      return;
    }
    const field = this.last >= 0 ? g.keys[this.last] : null;
    if (ENUM_FIELDS.includes(field) && this.node) this.node = this.node.children.get(t) || new Trie();
    else if (this.n === 0) { this.pos = []; this.src.forEach((s, i) => { if (s === t) this.pos.push(i); }); }
    else this.pos = this.pos.filter((p) => p + 1 < this.src.length && this.src[p + 1] === t).map((p) => p + 1);
    this.buf.push(t); this.n++;
  }
  close() { if (this.last >= 0 && this.g.keys[this.last] === "sub") this.sub = this.buf.map((i) => this.g.tok.vocab[i]).join(""); }
}

// --------------------------------------------------------------------- math
// y[n,out] = x[n,in] W^T + b, W row-major [out,in]
function linear(x, n, W, b, inD, outD) {
  const y = new Float32Array(n * outD), m = inD & ~3;
  for (let i = 0; i < n; i++) {
    const xo = i * inD, yo = i * outD;
    for (let o = 0; o < outD; o++) {
      const wo = o * inD;
      let s0 = 0, s1 = 0, s2 = 0, s3 = 0, k = 0;
      for (; k < m; k += 4) {
        s0 += x[xo + k] * W[wo + k];
        s1 += x[xo + k + 1] * W[wo + k + 1];
        s2 += x[xo + k + 2] * W[wo + k + 2];
        s3 += x[xo + k + 3] * W[wo + k + 3];
      }
      for (; k < inD; k++) s0 += x[xo + k] * W[wo + k];
      y[yo + o] = (b ? b[o] : 0) + ((s0 + s1) + (s2 + s3));
    }
  }
  return y;
}
function layerNorm(x, n, d, w, b) {
  const y = new Float32Array(n * d);
  for (let i = 0; i < n; i++) {
    let mean = 0, v = 0;
    const o = i * d;
    for (let k = 0; k < d; k++) mean += x[o + k];
    mean /= d;
    for (let k = 0; k < d; k++) { const t = x[o + k] - mean; v += t * t; }
    const inv = 1 / Math.sqrt(v / d + 1e-5);
    for (let k = 0; k < d; k++) y[o + k] = (x[o + k] - mean) * inv * w[k] + b[k];
  }
  return y;
}
const GELU_C = Math.sqrt(2 / Math.PI);
function gelu(x) { for (let i = 0; i < x.length; i++) { const v = x[i]; x[i] = 0.5 * v * (1 + Math.tanh(GELU_C * (v + 0.044715 * v * v * v))); } return x; }
function addInto(a, b) { for (let i = 0; i < a.length; i++) a[i] += b[i]; return a; }
function softmaxInPlace(a, off, n) {
  let mx = -Infinity;
  for (let i = 0; i < n; i++) if (a[off + i] > mx) mx = a[off + i];
  let s = 0;
  for (let i = 0; i < n; i++) { a[off + i] = Math.exp(a[off + i] - mx); s += a[off + i]; }
  for (let i = 0; i < n; i++) a[off + i] /= s;
}
// multi-head attention of T queries over S keys; q,k,v already projected. causal: query t sees keys <= t.
function attend(q, k, v, T, S, d, heads, causal) {
  const dh = d / heads, scale = 1 / Math.sqrt(dh), out = new Float32Array(T * d), w = new Float32Array(S);
  for (let h = 0; h < heads; h++) {
    const ho = h * dh;
    for (let t = 0; t < T; t++) {
      const lim = causal ? t + 1 : S;
      for (let s = 0; s < lim; s++) {
        let a = 0;
        for (let j = 0; j < dh; j++) a += q[t * d + ho + j] * k[s * d + ho + j];
        w[s] = a * scale;
      }
      softmaxInPlace(w, 0, lim);
      for (let s = 0; s < lim; s++) {
        const ws = w[s];
        for (let j = 0; j < dh; j++) out[t * d + ho + j] += ws * v[s * d + ho + j];
      }
    }
  }
  return out;
}

// -------------------------------------------------------------------- model
export class Engine {
  // json: parsed model.json
  constructor(json, weights) {
    this.config = json.config;
    this.tok = json._tok || new Tokenizer(json.tokenizer);
    this.schema = json.schema;
    this.json = json;
    this.W = weights || Engine.decodeTensors(json.tensors);
    this.grammar = new Grammar(this.tok, this.schema);
    this.gate = json.gate || null;  // linear probe on pooled encoder states, see sluice/gate.py
    this.params = Object.values(json.tensors).reduce((a, t) => a + t.shape.reduce((x, y) => x * y, 1), 0);
  }

  static decodeTensors(tensors) {
    const W = {};
    for (const [name, t] of Object.entries(tensors)) {
      const raw = b64(t.data);
      if (t.dtype === "int8") {
        const q = new Int8Array(raw.buffer, raw.byteOffset, raw.byteLength), f = new Float32Array(q.length);
        for (let i = 0; i < q.length; i++) f[i] = q[i] * t.scale;
        W[name] = f;
      } else {
        W[name] = new Float32Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength));
      }
    }
    return W;
  }

  // New engine = these weights + a LoRA adapter merged in:  W' = W + scale * B A
  withAdapter(adapter) {
    const W = { ...this.W };
    let deltaParams = 0;
    for (const [name, l] of Object.entries(adapter.layers)) {
      const A = new Float32Array(b64(l.A).buffer), B = new Float32Array(b64(l.B).buffer);
      const [r, inD] = l.shapeA, outD = l.shapeB[0], key = name + ".weight", w = new Float32Array(this.W[key]);
      for (let o = 0; o < outD; o++) for (let j = 0; j < r; j++) {
        const bj = B[o * r + j] * l.scale;
        if (bj !== 0) for (let i = 0; i < inD; i++) w[o * inD + i] += bj * A[j * inD + i];
      }
      W[key] = w;
      deltaParams += A.length + B.length;
    }
    const e = new Engine({ ...this.json, schema: adapter.schema, gate: adapter.gate || null, _tok: this.tok }, W);
    e.adapter = { name: adapter.name, params: deltaParams, meta: adapter.meta };
    return e;
  }

  encodeSource(ids, flags) {
    const { d, heads, ff, enc_layers } = this.config, W = this.W, S = ids.length;
    let x = new Float32Array(S * d);
    for (let i = 0; i < S; i++) for (let k = 0; k < d; k++)
      x[i * d + k] = W["tok_emb.weight"][ids[i] * d + k] + W["space_emb.weight"][flags[i] * d + k] + W["pos_src.weight"][i * d + k];
    for (let l = 0; l < enc_layers; l++) {
      const p = `enc.${l}.`;
      const y = layerNorm(x, S, d, W[p + "ln1.weight"], W[p + "ln1.bias"]);
      const a = attend(linear(y, S, W[p + "attn.q.weight"], W[p + "attn.q.bias"], d, d), linear(y, S, W[p + "attn.k.weight"], W[p + "attn.k.bias"], d, d),
        linear(y, S, W[p + "attn.v.weight"], W[p + "attn.v.bias"], d, d), S, S, d, heads, false);
      addInto(x, linear(a, S, W[p + "attn.o.weight"], W[p + "attn.o.bias"], d, d));
      const z = layerNorm(x, S, d, W[p + "ln2.weight"], W[p + "ln2.bias"]);
      addInto(x, linear(gelu(linear(z, S, W[p + "ff.ff1.weight"], W[p + "ff.ff1.bias"], d, ff)), S, W[p + "ff.ff2.weight"], W[p + "ff.ff2.bias"], ff, d));
    }
    return layerNorm(x, S, d, W["enc_ln.weight"], W["enc_ln.bias"]);
  }

  // Relevance gate: sigmoid(w . [mean over tokens, max over tokens] + b).  null if the model ships no gate.
  relevance(mem, S) {
    if (!this.gate) return null;
    const d = this.config.d, w = this.gate.w;
    let z = this.gate.b;
    for (let k = 0; k < d; k++) {
      let sum = 0, mx = -Infinity;
      for (let i = 0; i < S; i++) { const v = mem[i * d + k]; sum += v; if (v > mx) mx = v; }
      z += (sum / S) * w[k] + mx * w[d + k];
    }
    return 1 / (1 + Math.exp(-Math.max(-60, Math.min(60, z))));
  }

  // Decoder with a key/value cache: one new position per call.
  makeDecoder(mem, S, srcIds) {
    const { d, heads, ff, dec_layers, vocab } = this.config, W = this.W, useCopy = this.config.copy !== false;
    const memK = [], memV = [], selfK = [], selfV = [];
    for (let l = 0; l < dec_layers; l++) {
      const p = `dec.${l}.cross_attn.`;
      memK.push(linear(mem, S, W[p + "k.weight"], W[p + "k.bias"], d, d));
      memV.push(linear(mem, S, W[p + "v.weight"], W[p + "v.bias"], d, d));
      selfK.push([]); selfV.push([]);
    }
    const copyK = useCopy ? linear(mem, S, W["copy_k.weight"], W["copy_k.bias"], d, d) : null;
    let t = 0;
    return (prevId) => {
      let x = new Float32Array(d);
      for (let k = 0; k < d; k++) x[k] = W["tok_emb.weight"][prevId * d + k] + W["pos_tgt.weight"][t * d + k];
      for (let l = 0; l < dec_layers; l++) {
        const p = `dec.${l}.`;
        const y = layerNorm(x, 1, d, W[p + "ln1.weight"], W[p + "ln1.bias"]);
        selfK[l].push(linear(y, 1, W[p + "self_attn.k.weight"], W[p + "self_attn.k.bias"], d, d));
        selfV[l].push(linear(y, 1, W[p + "self_attn.v.weight"], W[p + "self_attn.v.bias"], d, d));
        const T = selfK[l].length, K = new Float32Array(T * d), V = new Float32Array(T * d);
        for (let i = 0; i < T; i++) { K.set(selfK[l][i], i * d); V.set(selfV[l][i], i * d); }
        const q = linear(y, 1, W[p + "self_attn.q.weight"], W[p + "self_attn.q.bias"], d, d);
        addInto(x, linear(attend(q, K, V, 1, T, d, heads, false), 1, W[p + "self_attn.o.weight"], W[p + "self_attn.o.bias"], d, d));
        const y2 = layerNorm(x, 1, d, W[p + "ln2.weight"], W[p + "ln2.bias"]);
        const q2 = linear(y2, 1, W[p + "cross_attn.q.weight"], W[p + "cross_attn.q.bias"], d, d);
        addInto(x, linear(attend(q2, memK[l], memV[l], 1, S, d, heads, false), 1, W[p + "cross_attn.o.weight"], W[p + "cross_attn.o.bias"], d, d));
        const y3 = layerNorm(x, 1, d, W[p + "ln3.weight"], W[p + "ln3.bias"]);
        addInto(x, linear(gelu(linear(y3, 1, W[p + "ff.ff1.weight"], W[p + "ff.ff1.bias"], d, ff)), 1, W[p + "ff.ff2.weight"], W[p + "ff.ff2.bias"], ff, d));
      }
      t++;
      const h = layerNorm(x, 1, d, W["dec_ln.weight"], W["dec_ln.bias"]);
      const P = linear(h, 1, W["tok_emb.weight"], null, d, vocab);
      softmaxInPlace(P, 0, vocab);
      if (!useCopy) return { P, copy: new Float32Array(S), gate: 1 };
      const cq = linear(h, 1, W["copy_q.weight"], W["copy_q.bias"], d, d), a = new Float32Array(S), sc = 1 / Math.sqrt(d);
      for (let s = 0; s < S; s++) { let v = 0; for (let k = 0; k < d; k++) v += cq[k] * copyK[s * d + k]; a[s] = v * sc; }
      softmaxInPlace(a, 0, S);
      let g = W["gate.bias"][0];
      for (let k = 0; k < d; k++) g += h[k] * W["gate.weight"][k];
      g = 1 / (1 + Math.exp(-g));
      for (let i = 0; i < vocab; i++) P[i] *= g;
      for (let s = 0; s < S; s++) P[srcIds[s]] += (1 - g) * a[s];
      return { P, copy: a, gate: g };
    };
  }

  // Full extraction.  Returns the record plus everything the UI visualises.
  extract(text, opts = {}) {
    const constrained = opts.constrained !== false, c = this.config, tok = this.tok;
    const t0 = performance.now();
    const src = tok.encode(text, c.max_src), S = src.ids.length;
    if (S === 0) return { record: {}, steps: [], src, ms: { encode: 0, decode: 0, total: 0 }, conf: 0, fieldConf: {}, problems: ["empty input"], ids: [], relevance: null };
    const mem = this.encodeSource(src.ids, src.flags);
    const t1 = performance.now();
    const step = this.makeDecoder(mem, S, src.ids), st = new State(this.grammar, src.ids);
    const ids = [], steps = [];
    let prev = BOS, logp = 0, field = null;
    for (let n = 0; n < c.max_tgt - 1; n++) {
      const { P, copy, gate } = step(prev);
      let top = 0;
      for (let i = 1; i < P.length; i++) if (P[i] > P[top]) top = i;
      let pick = top, nAllowed = P.length, allowed = null;
      if (constrained) {
        allowed = st.allowed();
        nAllowed = allowed.length;
        pick = allowed[0];
        for (const a of allowed) if (P[a] > P[pick]) pick = a;
      }
      const p = P[pick];
      // opts.trace: the five most likely tokens at this step and whether the schema allowed each (for "Watch it write")
      let cands = null;
      if (opts.trace) {
        const ok = allowed && new Set(allowed), best = [];
        for (let i = 0; i < P.length; i++) {
          if (best.length < 5) best.push(i); else if (P[i] > P[best[4]]) best[4] = i; else continue;
          best.sort((x, y) => P[y] - P[x]);
        }
        cands = best.map((i) => ({ id: i, str: tok.vocab[i], p: P[i], ok: !ok || ok.has(i), pick: i === pick }));
        if (!cands.some((x) => x.pick)) cands.push({ id: pick, str: tok.vocab[pick], p, ok: true, pick: true });
      }
      logp += Math.log(Math.max(p, 1e-12));
      const isKey = tok.keyOf.has(pick);
      if (isKey) field = tok.keyOf.get(pick);
      steps.push({ id: pick, str: tok.vocab[pick], p, gate, copy, top, topStr: tok.vocab[top], topP: P[top], overridden: pick !== top, nAllowed, cands,
        kind: pick === EOS ? "eos" : isKey ? "key" : "value", field: pick === EOS ? null : field });
      ids.push(pick);
      if (constrained) st.advance(pick);
      if (pick === EOS) break;
      prev = pick;
    }
    const t2 = performance.now();
    const record = tok.decodeRecord(ids), fieldConf = {};
    let key = null, acc = 1;
    for (const s of steps) {
      if (s.kind !== "value") { if (key !== null) fieldConf[key] = acc; key = s.kind === "key" ? s.field : null; acc = s.p; }
      else acc *= s.p;
    }
    return { record, ids, steps, src, conf: Math.exp(logp), fieldConf, problems: validate(record, this.schema, text), relevance: this.relevance(mem, S),
      ms: { encode: t1 - t0, decode: t2 - t1, total: t2 - t0 } };
  }
}

const LEVEL_PATTERNS = [/^\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}\s+\d+\s+\d+ ([WEF]) /, /^([WEF])\/[^(]+\(\s*\d+\):/, /^<([0-4])>/];
// [{line (1-based), text}] for every line at warning level or worse
export function candidates(text) {
  const out = [];
  text.split(/\r?\n/).forEach((raw, i) => {
    const line = raw.replace(/\s+$/, "");
    if (LEVEL_PATTERNS.some((p) => p.test(line))) out.push({ line: i + 1, text: line });
  });
  return out;
}

export function validate(record, schema, source) {
  const problems = [], keys = ["sub", "sev", "comp", "evt", "code", "dev", "codec", "res", "fps", "ms", "n"];
  for (const k of Object.keys(record)) if (!keys.includes(k)) problems.push(`unknown field "${k}"`);
  for (const k of REQUIRED) if (!(k in record)) problems.push(`missing required field "${k}"`);
  for (const k of ENUM_FIELDS) if (k in record && !schema.enums[k].includes(record[k])) problems.push(`${k}="${record[k]}" is not in the schema`);
  if ("sub" in record && "evt" in record) {
    const owner = Object.keys(schema.events).find((s) => schema.events[s].includes(record.evt));
    if (owner && owner !== record.sub) problems.push(`evt "${record.evt}" belongs to "${owner}", not "${record.sub}"`);
  }
  if (source !== undefined) {
    const squashed = source.replace(/\s+/g, "");
    for (const k of COPY_FIELDS) if (k in record && !squashed.includes(String(record[k]).replace(/\s+/g, ""))) problems.push(`${k}="${record[k]}" does not occur in the input`);
  }
  return problems;
}
