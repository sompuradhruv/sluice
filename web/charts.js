// Small SVG chart kit for the figures: grouped bars, dumbbell rows, lines, scatter, paired histograms.
// Fixed mark specs: bars <= 22px with a rounded data end, 2px lines, 9px ringed markers, hairline grid,
// legend for two or more series, hover tooltip on every mark, numbers repeated in a table below.

const NS = "http://www.w3.org/2000/svg";
// Colours come from the page's CSS variables, so the two themes each get their own validated steps.
// T: inks and surfaces; C: the four categorical series colours, always assigned in this order.
export const T = { ink: "#10161D", ink2: "#4A5564", grid: "#E9EDF1", axis: "#BCC5D0", surface: "#FFFFFF", font: "Geist, system-ui, sans-serif" };
export const C = { s1: "#0b7a5c", s2: "#3a6fd8", s3: "#d9622b", s4: "#8a5cd6" };
// Re-read the theme from CSS.  Figures bake colours in when drawn, so the page redraws them after calling this.
export function readTheme() {
  const css = getComputedStyle(document.documentElement), v = (n, d) => css.getPropertyValue(n).trim() || d;
  Object.assign(T, { ink: v("--ink", T.ink), ink2: v("--ink-2", T.ink2), grid: v("--grid", T.grid), axis: v("--axis", T.axis), surface: v("--surface", T.surface) });
  Object.assign(C, { s1: v("--s1", C.s1), s2: v("--s2", C.s2), s3: v("--s3", C.s3), s4: v("--s4", C.s4) });
}

function svg(tag, attrs = {}, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
function text(parent, x, y, s, attrs = {}) {
  const t = svg("text", { x, y, "font-size": 11.5, fill: T.ink2, "font-family": T.font, ...attrs }, parent);
  t.textContent = s;
  return t;
}
function html(tag, cls, parent, txt) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt !== undefined) e.textContent = txt;
  if (parent) parent.appendChild(e);
  return e;
}
export const pct = (v, d = 1) => (v == null ? "n/a" : (100 * v).toFixed(d) + "%");
const niceTicks = (lo, hi, n = 5) => {
  const step0 = (hi - lo) / n, mag = Math.pow(10, Math.floor(Math.log10(step0))), norm = step0 / mag;
  const step = (norm >= 5 ? 5 : norm >= 2 ? 2 : 1) * mag, out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
};

// Creates the figure shell and re-draws on resize.  draw(ctx) gets {g, W, H, tip(evt, html)}.
export function figure(host, { num, title, caption, legend, table, height = 270, draw }) {
  const fig = html("figure", "fig", host);
  fig.id = `fig-${num}`;
  const plot = html("div", "plot", fig);
  if (legend && legend.length > 1) {
    const lg = html("div", "legend", plot);
    for (const s of legend) {
      const item = html("span", "", lg);
      const sw = html("i", "", item);
      sw.style.background = s.color;
      if (s.dash) { sw.style.background = "none"; sw.style.borderTop = `2px dashed ${s.color}`; sw.style.height = "0"; sw.style.width = "16px"; sw.style.borderRadius = "0"; }
      item.append(s.name);
    }
  }
  const root = svg("svg", { role: "img", "aria-label": title }, plot);
  const tipEl = html("div", "ctip", plot);
  const cap = html("figcaption", "", fig);
  html("b", "", cap, `Figure ${num}. ${title}`);
  if (caption) cap.append(" " + caption);
  if (table) {
    const d = html("details", "", fig);
    html("summary", "", d, "Data");
    const t = html("table", "", d), hr = html("tr", "", t);
    for (const h of table.head) html("th", "", hr, h);
    for (const r of table.rows) { const tr = html("tr", "", t); for (const c of r) html("td", "", tr, String(c)); }
  }
  const tip = (evt, lines) => {
    if (!evt) { tipEl.classList.remove("on"); return; }
    tipEl.replaceChildren();
    lines.forEach((l, i) => { if (i) tipEl.append(document.createElement("br")); tipEl.append(l); });
    const r = plot.getBoundingClientRect();
    tipEl.style.left = Math.min(Math.max(evt.clientX - r.left, 70), r.width - 70) + "px";
    tipEl.style.top = evt.clientY - r.top + "px";
    tipEl.classList.add("on");
  };
  const render = () => {
    const W = Math.max(280, Math.floor(plot.clientWidth - 20));
    root.replaceChildren();
    root.setAttribute("viewBox", `0 0 ${W} ${height}`);
    root.setAttribute("width", W);
    root.setAttribute("height", height);
    draw({ g: root, W, H: height, tip });
  };
  render();
  let last = plot.clientWidth;
  new ResizeObserver(() => { if (Math.abs(plot.clientWidth - last) > 4) { last = plot.clientWidth; render(); } }).observe(plot);
  return fig;
}

function frame(g, W, H, m, { yTicks, yFmt, yLo, yHi, yLabel, xLabel }) {
  const x0 = m.l, x1 = W - m.r, y0 = H - m.b, y1 = m.t;
  const Y = (v) => y0 - ((v - yLo) / (yHi - yLo)) * (y0 - y1);
  for (const t of yTicks) {
    svg("line", { x1: x0, x2: x1, y1: Y(t), y2: Y(t), stroke: t === yLo ? T.axis : T.grid, "stroke-width": 1 }, g);
    text(g, x0 - 7, Y(t) + 4, yFmt(t), { "text-anchor": "end", style: "font-variant-numeric:tabular-nums" });
  }
  if (yLabel) text(g, x0 - m.l + 2, y1 - 10, yLabel, { fill: T.ink2, "font-size": 11 });
  if (xLabel) text(g, (x0 + x1) / 2, H - 4, xLabel, { "text-anchor": "middle", "font-size": 11 });
  return { x0, x1, y0, y1, Y };
}

// groups: ["A","B"], series: [{name,color,values:[..]}]; values in 0..1 by default
export function groupedBars({ g, W, H, tip }, { groups, series, yHi = 1, yFmt = (v) => pct(v, 0), labelSeries = 0, valueFmt = pct, maxBar = 22 }) {
  // on a narrow chart a group label wider than its band goes on two lines, split at the space nearest its middle
  const room = (W - 52) / groups.length, wide = (s) => s.length * 6.3 > room - 6;
  const lines = groups.map((gl) => {
    if (!wide(gl) || !gl.includes(" ")) return [gl];
    const cuts = [...gl.matchAll(/ /g)].map((x) => x.index), cut = cuts.reduce((a, b) => (Math.abs(b - gl.length / 2) < Math.abs(a - gl.length / 2) ? b : a));
    return [gl.slice(0, cut), gl.slice(cut + 1)];
  });
  const m = { l: 44, r: 8, t: 18, b: lines.some((l) => l.length > 1) ? 44 : 30 };
  const f = frame(g, W, H, m, { yTicks: niceTicks(0, yHi, 4), yFmt, yLo: 0, yHi });
  const band = (f.x1 - f.x0) / groups.length, bw = Math.min(maxBar, (band * 0.72) / series.length - 2);
  const labels = [];
  groups.forEach((gl, gi) => {
    const cx = f.x0 + band * (gi + 0.5), total = series.length * bw + (series.length - 1) * 2;
    series.forEach((s, si) => {
      const v = s.values[gi];
      if (v == null) return;
      const x = cx - total / 2 + si * (bw + 2), y = f.Y(v), h = Math.max(f.y0 - y, 1.5), r = Math.min(4, h);
      const d = `M${x},${f.y0}V${y + r}a${r},${r} 0 0 1 ${r},${-r}h${bw - 2 * r}a${r},${r} 0 0 1 ${r},${r}V${f.y0}Z`;
      const bar = svg("path", { d, fill: s.color }, g);
      const lo = s.lo?.[gi], hi = s.hi?.[gi], cxb = x + bw / 2;
      if (lo != null && hi != null) {  // interval whisker: a surface-coloured halo under an ink line, so it reads on the bar and above it
        for (const [stroke, w] of [[T.surface, 4], [T.ink, 1.5]]) {
          svg("path", { d: `M${cxb},${f.Y(lo)}V${f.Y(hi)}M${cxb - 3.5},${f.Y(hi)}h7M${cxb - 3.5},${f.Y(lo)}h7`, stroke, "stroke-width": w, fill: "none", "stroke-linecap": "round" }, g);
        }
      }
      const hit = svg("rect", { x: x - 1, y: f.y1, width: bw + 2, height: f.y0 - f.y1, fill: "transparent" }, g);
      hit.addEventListener("pointermove", (e) => { bar.setAttribute("opacity", 0.8); tip(e, [`${gl}`, `${s.name}: ${valueFmt(v)}`, ...(lo != null ? [`95% interval ${valueFmt(lo)} to ${valueFmt(hi)}`] : [])]); });
      hit.addEventListener("pointerleave", () => { bar.setAttribute("opacity", 1); tip(null); });
      if (labelSeries === "all" || si === labelSeries) labels.push([x + bw / 2, (hi != null ? f.Y(hi) : y) - 5, valueFmt(v)]);
    });
    lines[gi].forEach((part, k) => text(g, cx, f.y0 + 17 + 14 * k, part, { "text-anchor": "middle", fill: T.ink }));
  });
  // value labels last and with a surface halo, so a taller neighbouring bar cannot cover them
  for (const [x, y, s] of labels) text(g, x, y, s, { "text-anchor": "middle", fill: T.ink, "font-weight": 600, "font-size": 11, stroke: T.surface, "stroke-width": 3, "paint-order": "stroke", "stroke-linejoin": "round" });
}

// rows: [{label, a, b}] values 0..1; two systems per row joined by a line
export function dumbbell({ g, W, H, tip }, { rows, a, b, lo = 0, hi = 1 }) {
  const m = { l: 62, r: 14, t: 8, b: 26 }, x0 = m.l, x1 = W - m.r;
  const X = (v) => x0 + ((v - lo) / (hi - lo)) * (x1 - x0), rh = (H - m.t - m.b) / rows.length;
  for (const t of niceTicks(lo, hi, 5)) {
    svg("line", { x1: X(t), x2: X(t), y1: m.t, y2: H - m.b, stroke: T.grid }, g);
    text(g, X(t), H - m.b + 15, pct(t, 0), { "text-anchor": "middle" });
  }
  rows.forEach((r, i) => {
    const y = m.t + rh * (i + 0.5);
    text(g, x0 - 10, y + 4, r.label, { "text-anchor": "end", fill: T.ink, "font-family": "Martian Mono, ui-monospace, monospace", "font-size": 11 });
    if (r.a != null && r.b != null) svg("line", { x1: X(r.a), x2: X(r.b), y1: y, y2: y, stroke: T.axis, "stroke-width": 2 }, g);
    for (const [v, s] of [[r.b, b], [r.a, a]]) if (v != null) svg("circle", { cx: X(v), cy: y, r: 5, fill: s.color, stroke: T.surface, "stroke-width": 2 }, g);
    const hit = svg("rect", { x: 0, y: y - rh / 2, width: W, height: rh, fill: "transparent" }, g);
    hit.addEventListener("pointermove", (e) => tip(e, [r.label + (r.n ? ` (${r.n} labelled)` : ""), `${a.name}: ${pct(r.a)}`, `${b.name}: ${pct(r.b)}`]));
    hit.addEventListener("pointerleave", () => tip(null));
  });
}

// series: [{name,color,points:[{x,y,label?}]}]; refs: [{y,name}]
export function lines({ g, W, H, tip }, { series, refs = [], xLog = false, xFmt = (v) => v, yFmt = (v) => pct(v, 0), yLo = 0, yHi = 1, xLabel, endLabels = true, xTicks, markers = true, tipFmt }) {
  series = series.filter((s) => s.points.length);
  if (!series.length) return;
  const m = { l: 44, r: endLabels ? 104 : 14, t: 18, b: xLabel ? 42 : 28 };
  const f = frame(g, W, H, m, { yTicks: niceTicks(yLo, yHi, 4), yFmt, yLo, yHi, xLabel });
  const xs = series.flatMap((s) => s.points.map((p) => p.x)), xmin = Math.min(...xs), xmax = Math.max(...xs);
  const tx = (v) => (xLog ? Math.log(v) : v);
  const X = (v) => f.x0 + 10 + ((tx(v) - tx(xmin)) / (tx(xmax) - tx(xmin) || 1)) * (f.x1 - f.x0 - 20);
  for (const t of xTicks || [...new Set(xs)].sort((a, b) => a - b)) text(g, X(t), f.y0 + 15, xFmt(t), { "text-anchor": "middle", style: "font-variant-numeric:tabular-nums" });
  const ends = [];
  for (const r of refs) {
    svg("line", { x1: f.x0, x2: f.x1, y1: f.Y(r.y), y2: f.Y(r.y), stroke: T.ink2, "stroke-width": 1.5, "stroke-dasharray": "6 4" }, g);
    ends.push({ y: f.Y(r.y), s: { name: r.name }, v: r.y, ref: true });
  }
  for (const s of series) {
    const d = s.points.map((p, i) => `${i ? "L" : "M"}${X(p.x).toFixed(1)},${f.Y(p.y).toFixed(1)}`).join("");
    svg("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, g);
    const last = s.points[s.points.length - 1];
    for (const p of s.points) if (p.lo != null && p.hi != null && p.hi > p.lo) {  // spread over repeated runs
      svg("path", { d: `M${X(p.x)},${f.Y(p.lo)}V${f.Y(p.hi)}M${X(p.x) - 4},${f.Y(p.hi)}h8M${X(p.x) - 4},${f.Y(p.lo)}h8`, stroke: s.color, "stroke-width": 1.5, fill: "none", "stroke-linecap": "round" }, g);
    }
    if (markers) for (const p of s.points) svg("circle", { cx: X(p.x), cy: f.Y(p.y), r: 4.5, fill: s.color, stroke: T.surface, "stroke-width": 2 }, g);
    else svg("circle", { cx: X(last.x), cy: f.Y(last.y), r: 4.5, fill: s.color, stroke: T.surface, "stroke-width": 2 }, g);
    ends.push({ y: f.Y(last.y), s, v: last.y });
  }
  if (endLabels) {  // nudge end labels apart
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 13) ends[i].y = ends[i - 1].y + 13;
    for (const e of ends) text(g, f.x1 + 6, e.y + 4, `${e.s.short || e.s.name} ${pct(e.v)}`, { fill: e.ref ? T.ink2 : T.ink, "font-size": 11, "font-weight": e.ref ? 400 : 600 });
  }
  // hover: nearest x across all series
  const hit = svg("rect", { x: f.x0, y: f.y1, width: f.x1 - f.x0, height: f.y0 - f.y1, fill: "transparent" }, g);
  const cross = svg("line", { y1: f.y1, y2: f.y0, stroke: T.ink2, "stroke-width": 1, opacity: 0 }, g);
  const allX = [...new Set(xs)];
  hit.addEventListener("pointermove", (e) => {
    const r = g.getBoundingClientRect(), px = ((e.clientX - r.left) / r.width) * W;
    const nx = allX.reduce((b, v) => (Math.abs(X(v) - px) < Math.abs(X(b) - px) ? v : b), allX[0]);
    cross.setAttribute("x1", X(nx)); cross.setAttribute("x2", X(nx)); cross.setAttribute("opacity", 0.5);
    const rows = series.map((s) => { const p = s.points.find((q) => q.x === nx); return p ? `${s.name}: ${pct(p.y)}` + (p.lo != null ? ` (${pct(p.lo)} to ${pct(p.hi)}, ${p.k} runs)` : "") : null; }).filter(Boolean);
    tip(e, [tipFmt ? tipFmt(nx) : `${xLabel || "x"}: ${xFmt(nx)}`, ...rows]);
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("opacity", 0); tip(null); });
}

// points: [{x,y,label,n}], one series
export function scatter({ g, W, H, tip }, { points, color, xLabel, xFmt = (v) => pct(v, 0), yFmt = (v) => pct(v, 0) }) {
  const m = { l: 44, r: 14, t: 18, b: 42 };
  const f = frame(g, W, H, m, { yTicks: niceTicks(0, 1, 4), yFmt, yLo: 0, yHi: 1, xLabel });
  const X = (v) => f.x0 + 10 + v * (f.x1 - f.x0 - 20);
  for (const t of [0, 0.25, 0.5, 0.75, 1]) text(g, X(t), f.y0 + 15, xFmt(t), { "text-anchor": "middle" });
  for (const p of points) {
    const cx = X(p.x), cy = f.Y(p.y), base = { fill: p.color || color, "fill-opacity": 0.88, stroke: T.surface, "stroke-width": 1.5 };
    const c = p.shape === "square" ? svg("rect", { x: cx - 4.5, y: cy - 4.5, width: 9, height: 9, ...base }, g)
      : p.shape === "triangle" ? svg("path", { d: `M${cx},${cy - 6}L${cx + 5.5},${cy + 4}H${cx - 5.5}Z`, ...base }, g)
      : svg("circle", { cx, cy, r: 5, ...base }, g);
    const hit = svg("circle", { cx: X(p.x), cy: f.Y(p.y), r: 12, fill: "transparent" }, g);
    hit.addEventListener("pointermove", (e) => { c.setAttribute("fill-opacity", 1); c.setAttribute("stroke", T.ink); tip(e, p.tip); });
    hit.addEventListener("pointerleave", () => { c.setAttribute("fill-opacity", 0.88); c.setAttribute("stroke", T.surface); tip(null); });
  }
}

// Two distributions over the same 0..1 axis, one above the other, with a vertical threshold.
// rows: [{name, color, bins:[share per bin]}]; threshold in 0..1
export function histPair({ g, W, H, tip }, { rows, threshold, xLabel, thresholdLabel = "threshold" }) {
  const m = { l: 44, r: 14, t: 20, b: 42 }, x0 = m.l, x1 = W - m.r, gap = 22;
  const ph = (H - m.t - m.b - gap * (rows.length - 1)) / rows.length;
  const top = Math.max(...rows.flatMap((r) => r.bins)), yHi = Math.ceil(top * 10) / 10 || 1;
  const X = (v) => x0 + v * (x1 - x0);
  rows.forEach((r, ri) => {
    const y1 = m.t + ri * (ph + gap), y0 = y1 + ph, Y = (v) => y0 - (v / yHi) * ph, n = r.bins.length, bw = (x1 - x0) / n;
    for (const t of [0, yHi / 2, yHi]) {
      svg("line", { x1: x0, x2: x1, y1: Y(t), y2: Y(t), stroke: t === 0 ? T.axis : T.grid }, g);
      text(g, x0 - 7, Y(t) + 4, pct(t, 0), { "text-anchor": "end", style: "font-variant-numeric:tabular-nums" });
    }
    text(g, x0 + 6, y1 + 3, r.name, { fill: T.ink, "font-weight": 600 });
    r.bins.forEach((v, i) => {
      if (!v) return;
      const x = x0 + i * bw + 1, w = bw - 2, y = Y(v), h = Math.max(y0 - y, 1.5), rad = Math.min(3, h, w / 2);
      const bar = svg("path", { d: `M${x},${y0}V${y + rad}a${rad},${rad} 0 0 1 ${rad},${-rad}h${w - 2 * rad}a${rad},${rad} 0 0 1 ${rad},${rad}V${y0}Z`, fill: r.color }, g);
      const hit = svg("rect", { x: x - 1, y: y1, width: bw, height: ph, fill: "transparent" }, g);
      hit.addEventListener("pointermove", (e) => { bar.setAttribute("opacity", 0.8); tip(e, [r.name, `score ${(i / n).toFixed(2)} to ${((i + 1) / n).toFixed(2)}: ${pct(v)} of lines`]); });
      hit.addEventListener("pointerleave", () => { bar.setAttribute("opacity", 1); tip(null); });
    });
  });
  if (threshold != null) {
    svg("line", { x1: X(threshold), x2: X(threshold), y1: m.t - 6, y2: H - m.b, stroke: T.ink, "stroke-width": 1.5, "stroke-dasharray": "5 3" }, g);
    text(g, X(threshold) - 6, m.t - 8, `${thresholdLabel} ${threshold.toFixed(2)}`, { "text-anchor": "end", fill: T.ink, "font-size": 11 });
  }
  for (const t of [0, 0.25, 0.5, 0.75, 1]) text(g, X(t), H - m.b + 15, t.toFixed(2).replace(/0$/, "").replace(/\.$/, ""), { "text-anchor": "middle" });
  if (xLabel) text(g, (x0 + x1) / 2, H - 4, xLabel, { "text-anchor": "middle", "font-size": 11 });
}
