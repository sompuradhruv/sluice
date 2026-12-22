// Whole-log mode runs the model here, off the page's main thread, so the page stays responsive
// and several lines are read at once on multi-core devices.  Same engine, same weights.
import { Engine } from "./engine.js";

let base = null, audio = null;

onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.type === "init") {
      base = new Engine(await (await fetch(m.model)).json());
      if (m.adapter) { try { audio = base.withAdapter(await (await fetch(m.adapter)).json()); } catch { audio = null; } }
      postMessage({ type: "ready" });
    } else if (m.type === "lines") {
      const eng = m.audio && audio ? audio : base;
      postMessage({ type: "done", out: m.lines.map((t) => { const r = eng.extract(t); return { record: r.record, conf: r.conf, relevance: r.relevance }; }) });
    }
  } catch (err) {
    postMessage({ type: "error", message: String(err && err.message || err) });
  }
};
