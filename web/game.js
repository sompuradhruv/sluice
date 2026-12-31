// You vs Sluice: five log lines from the held-out test set, picked at random.  The visitor says what went wrong, then
// sees the right answer and what the model in this tab answers, and at the end how long each of them took.  Nothing
// is staged: the lines are drawn from the evaluation data the site already ships, and the model runs on each one.
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt !== undefined) e.textContent = txt; return e; };

// the 18 kinds of failure, in plain words
export const EVENT_NAMES = {
  sensor_i2c_fail: "Camera sensor did not answer", request_timeout: "A capture request timed out", stream_config_fail: "Camera stream could not be set up",
  frame_drop: "Camera frames were dropped", csi_crc_error: "Corrupted data from the sensor", af_converge_timeout: "Autofocus did not settle",
  decoder_init_fail: "Video decoder failed to start", bitstream_error: "Corrupted video data", unsupported_profile: "Video format not supported",
  encoder_frame_drop: "Encoder dropped frames", output_buffer_timeout: "Decoder output timed out", hw_watchdog_reset: "Video hardware was reset",
  vsync_missed: "A screen refresh was missed", panel_underrun: "The screen ran out of data", mode_set_fail: "Resolution change failed",
  hwc_validate_fail: "Display compositor rejected a frame", link_training_fail: "Display link failed to connect", te_timeout: "Panel sync signal timed out",
};
const ROUNDS = 5, SPLIT = "test_final";
const shuffle = (a) => { for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };

// samples: () => Promise of the site's samples table (first row is the list of column names)
// events: the schema's kinds of failure for each part of the device, { camera: [...], codec: [...], display: [...] }
export function setupGame({ host, engine, samples, events }) {
  let pool = null, rounds = [], at = 0, score = { you: 0, sluice: 0 }, took = { you: 0, sluice: 0 }, busy = false;
  const name = (e) => EVENT_NAMES[e] || e || "no answer";
  const tally = () => ["You ", el("b", "", String(score.you)), " · Sluice ", el("b", "", String(score.sluice))];

  function intro() {
    host.replaceChildren();
    const box = el("div", "g-final");
    box.append(el("h2", "", "Can you read a log better than the model?"), el("p", "note", `${ROUNDS} log lines the model never trained on. You and Sluice each say what went wrong.`));
    const go = el("div", "go"), b = el("button", "btn", "Start");
    b.type = "button"; b.addEventListener("click", start);
    go.append(b); box.append(go); host.append(box);
  }

  async function start() {
    if (busy) return;
    busy = true;
    try {
      if (!pool) {
        host.replaceChildren(el("p", "note", "Drawing five test lines…"));
        const rows = await samples(), col = (c) => rows[0].indexOf(c), [iSplit, iSub, iText, iLabel] = ["split", "subsystem", "text", "label"].map(col);
        pool = rows.slice(1).filter((r) => r[iSplit] === SPLIT && events[r[iSub]]).map((r) => ({ text: r[iText], sub: r[iSub], evt: JSON.parse(r[iLabel]).evt }));
      }
      rounds = shuffle(pool.slice()).slice(0, ROUNDS);
      at = 0; score = { you: 0, sluice: 0 }; took = { you: 0, sluice: 0 };
      round();
    } catch (e) { host.replaceChildren(el("p", "note", `Could not load the test lines: ${e.message}`)); }
    busy = false;
  }

  function round() {
    const r = rounds[at], eng = engine(), shownAt = performance.now();
    host.replaceChildren();
    const top = el("div", "game-top"), sc = el("span");
    sc.append(...tally());
    top.append(el("span", "", `Line ${at + 1} of ${rounds.length}`), sc);
    const line = el("pre", "well", r.text); line.id = "g-line";
    const choices = el("div", "g-choices"), reveal = el("div", "g-reveal"), go = el("div", "go");
    reveal.hidden = true;
    // the right answer and three other kinds of failure from the same part of the device
    const others = shuffle(events[r.sub].filter((e) => e !== r.evt)).slice(0, 3), opts = shuffle([r.evt, ...others]);
    for (const e of opts) {
      const b = el("button");
      b.type = "button"; b.dataset.e = e;
      b.append(el("b", "", name(e)), el("code", "", e));
      b.addEventListener("click", () => {
        took.you += performance.now() - shownAt;
        const res = eng.extract(r.text), sluice = res.record.evt;
        took.sluice += res.ms.total;
        choices.querySelectorAll("button").forEach((x) => { x.disabled = true; if (x.dataset.e === r.evt) x.classList.add("right"); else if (x === b) x.classList.add("wrong"); });
        score.you += e === r.evt; score.sluice += sluice === r.evt;
        for (const [who, ans] of [["You", e], ["Sluice", sluice]]) {
          const d = el("div", ans === r.evt ? "yes" : "no");
          d.append(el("span", "", who), el("b", "", name(ans)));
          reveal.append(d);
        }
        reveal.hidden = false;
        sc.replaceChildren(...tally());
        const next = el("button", "btn", at + 1 < rounds.length ? "Next line" : "See the result");
        next.type = "button";
        next.addEventListener("click", () => { at++; if (at < rounds.length) round(); else end(); });
        go.append(next); next.focus();
      });
      choices.append(b);
    }
    host.append(top, line, el("p", "lbl", "What went wrong?"), choices, reveal, go);
  }

  function end() {
    host.replaceChildren();
    const n = rounds.length, box = el("div", "g-final"), k = el("div", "kpis");
    box.append(el("h2", "", score.you > score.sluice ? "You beat the model." : score.you === score.sluice ? "A draw with the model." : "The model read them better."));
    const secs = (ms) => (ms < 950 ? `${(ms / 1000).toFixed(2)} s` : `${Math.round(ms / 1000)} s`);
    for (const [who, v, other, ms] of [["You", score.you, score.sluice, took.you], ["Sluice", score.sluice, score.you, took.sluice]]) {
      const d = el("div", "kpi" + (v >= other ? " good" : ""));
      d.append(el("b", "", `${v} of ${n}`), el("span", "", `${who}, in ${secs(ms)}`));
      k.append(d);
    }
    const go = el("div", "go"), again = el("button", "btn", "Play again");
    again.type = "button"; again.addEventListener("click", start);
    go.append(again);
    box.append(k, go);
    host.append(box);
  }

  intro();
}
