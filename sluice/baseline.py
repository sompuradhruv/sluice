"""Classical baseline: TF-IDF + logistic regression for the event, regular expressions for the rest.

This is the pipeline a careful engineer would build without a neural model, and
it is built in good faith:

* severity and component are parsed from the line header (deterministic);
* the incident line is chosen as the most severe line, so distractors are ignored;
* the event classifier is a character n-gram logistic regression;
* value regexes only fire for fields that the predicted event was ever seen
  with in training.

Regexes are written from the *training* phrasing only, as they would be in
practice -- the held-out split measures what happens when phrasing drifts.

    python -m sluice.baseline
"""
from __future__ import annotations

import json
import re
from collections import defaultdict

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

from . import db
from .evaluate import BASE_TESTS, summarize, write_predictions
from .schema import SCHEMAS

LOGCAT_TT = re.compile(r"^\S+ \S+\s+\d+\s+\d+ ([VDIWEF]) (\S+?)\s*: (.*)$")
LOGCAT_BRIEF = re.compile(r"^([VDIWEF])/([^(]+)\(\s*\d+\): (.*)$")
KERNEL = re.compile(r"^<(\d)>\[[^\]]+\] ([\w-]+)[^:]*: (.*)$")
TICKETS = [
    re.compile(r"^\S+ \| Severity: (\w+) \| Component: (\S+) \| (.*)$"),
    re.compile(r"^\[(\w+)\]\[([^\]]+)\] (.*)$"),
    re.compile(r"^Issue \S+ \((\w+)\) in ([\w-]+): (.*)$"),
]
LEVEL = {"F": "fatal", "E": "error", "W": "warn", "2": "fatal", "3": "error", "4": "warn"}
WORD = {"critical": "fatal", "blocker": "fatal", "major": "error", "high": "error", "minor": "warn", "low": "warn"}
RANK = {"fatal": 3, "error": 2, "warn": 1, None: 0}

CODE = [re.compile(r"(?:rc|err|ret|error|status|errno)[= ]\(?(-\d+|0x[0-9a-f]+)"), re.compile(r"\((-\d+|0x[0-9a-f]{6,})\)"),
        re.compile(r"(0x8[0-9a-f]{7}|(?<![\w.-])-\d+)")]
RES = re.compile(r"(?<!\d)(\d{3,4} ?[xX] ?\d{3,4})(?!\d)")
FPS = re.compile(r"(?:(\d+) ?(?:fps|FPS|Hz)\b|fps=(\d+)|@(\d+))")
MS = re.compile(r"(\d+) ?ms(?:ec)?\b")
COUNT = re.compile(r"(?:count=(\d+)|(\d+) (?:corrupted |bad |missing |consecutive |vsync )?(?:frames|buffers|packets|lines|vsyncs|macroblocks|CTUs|blocks|slices|NAL units|units|layers|attempts|retries|tries|times|occurrences|events|interrupts|errors|inputs|training attempts|ECC errors|CRC errors|underrun|underflow|packet|line)\b)", re.I)
DEV = re.compile(r"(?<![\w])(imx\d{3}|ov\d{2}[a-z]\d{2}|s5k[a-z]{2}\d|gc\d{2}[a-z]\d|hi\d{4}|ams\d{3}[a-z]{2}\d{2}|s6e3[a-z]{2}\d|nt36\d{3}|td43\d{2}|DSI-\d|DP-\d)(?![\w])")
CODEC = re.compile(r"(?<![A-Za-z0-9])(hevc|h\.?26[45]|avc|av1|vp[89]|mpeg4)(?![A-Za-z0-9])", re.I)


def parse_header(line: str):
    """-> (severity, component, message) or (None, None, line)."""
    for rx in (LOGCAT_TT, LOGCAT_BRIEF, KERNEL):
        m = rx.match(line)
        if m:
            return LEVEL.get(m.group(1)), m.group(2).strip(), m.group(3)
    for rx in TICKETS:
        m = rx.match(line)
        if m:
            return WORD.get(m.group(1).lower()), m.group(2), m.group(3)
    return None, None, line


def incident_line(text: str):
    best = (None, None, text.split("\n")[0])
    for line in text.split("\n"):
        p = parse_header(line)
        if RANK[p[0]] > RANK[best[0]]:
            best = p
    return best


def first(rx, s):
    m = rx.search(s)
    return next((g for g in m.groups() if g), None) if m else None


class Baseline:
    def fit(self, rows):
        msgs = [incident_line(r["text"])[2] for r in rows]
        labels = [json.loads(r["label"]) for r in rows]
        self.clf = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=2),
                                 LogisticRegression(max_iter=300, C=10.0))
        self.clf.fit(msgs, [l["evt"] for l in labels])
        self.fields = defaultdict(set)
        for l in labels:
            self.fields[l["evt"]] |= set(l)
        return self

    def predict(self, texts):
        parsed = [incident_line(t) for t in texts]
        evts = self.clf.predict([p[2] for p in parsed])
        out = []
        for (sev, comp, msg), evt in zip(parsed, evts):
            rec = {"sub": SCHEMAS["base"].subsystem_of(evt), "sev": sev or "error", "evt": evt}
            if comp:
                rec["comp"] = comp
            ok = self.fields[evt]
            cands = {
                "code": next((v for v in (first(rx, msg) for rx in CODE) if v), None),
                "res": first(RES, msg), "fps": first(FPS, msg), "ms": first(MS, msg), "n": first(COUNT, msg),
                "dev": first(DEV, msg), "codec": first(CODEC, msg),
            }
            for k, v in cands.items():
                if v and k in ok:
                    rec[k] = "".join(v.split())
            out.append(rec)
        return out


def main():
    con = db.connect()
    b = Baseline().fit(db.load_split(con, "train"))
    db.start_run(con, "baseline", "baseline", {"classifier": "TF-IDF char 2-5gram + logistic regression (C=10)",
                                               "extraction": "regular expressions gated by per-event field whitelist"},
                 "Classical pipeline: header regex, most-severe-line selection, n-gram classifier, value regexes.")
    for sp in BASE_TESTS:
        rows = db.load_split(con, sp)
        write_predictions(con, "baseline", rows, b.predict([r["text"] for r in rows]), SCHEMAS["base"])
    print(json.dumps(summarize(con, "baseline"), indent=1))
    for r in con.execute("SELECT split, field, precision, recall, f1 FROM field_f1 WHERE run_id='baseline' AND split IN ('test_id','test_ood') ORDER BY split, field"):
        print(tuple(r))


if __name__ == "__main__":
    main()
