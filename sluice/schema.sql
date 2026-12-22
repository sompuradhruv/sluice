-- Sluice evaluation database.  Shared verbatim by Python (sqlite3) and the site (sql.js).
CREATE TABLE IF NOT EXISTS samples (
  id              INTEGER PRIMARY KEY,
  split           TEXT NOT NULL,     -- train | val | test_id | test_ood | test_noisy | audio_*
  subsystem       TEXT NOT NULL,
  event           TEXT NOT NULL,
  format          TEXT NOT NULL,     -- threadtime | brief | kernel | ticket
  template        TEXT NOT NULL,     -- event/train3 or event/ood0: which message template produced it
  is_ood          INTEGER NOT NULL,  -- 1 = template held out of training
  is_noisy        INTEGER NOT NULL,
  distractors     INTEGER NOT NULL,  -- unrelated lines mixed in
  n_tokens        INTEGER NOT NULL,
  text            TEXT NOT NULL,     -- model input
  label           TEXT NOT NULL,     -- gold record, JSON
  dataset_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS samples_split ON samples(split);

CREATE TABLE IF NOT EXISTS runs (
  run_id     TEXT PRIMARY KEY,
  kind       TEXT NOT NULL,          -- base | lora | full_ft | baseline | ablation
  created_at TEXT NOT NULL,
  config     TEXT NOT NULL,          -- JSON
  metrics    TEXT NOT NULL,          -- JSON, filled in by evaluate
  notes      TEXT
);

CREATE TABLE IF NOT EXISTS predictions (
  run_id       TEXT NOT NULL,
  sample_id    INTEGER NOT NULL REFERENCES samples(id),
  pred         TEXT NOT NULL,        -- predicted record, JSON
  exact        INTEGER NOT NULL,     -- 1 = every field matches the label
  valid        INTEGER NOT NULL,     -- 1 = satisfies the schema
  hallucinated INTEGER NOT NULL,     -- 1 = some copy field is not present in the input
  conf         REAL,                 -- product of token probabilities
  latency_ms   REAL,
  PRIMARY KEY (run_id, sample_id)
);

CREATE TABLE IF NOT EXISTS train_log (
  run_id    TEXT NOT NULL,
  step      INTEGER NOT NULL,
  loss      REAL,
  lr        REAL,
  val_exact REAL,
  elapsed_s REAL,
  PRIMARY KEY (run_id, step)
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

-- Headline metrics per run and split.
CREATE VIEW IF NOT EXISTS run_split_metrics AS
SELECT p.run_id, s.split, COUNT(*) AS n,
       ROUND(AVG(p.exact), 4)        AS exact_match,
       ROUND(AVG(p.valid), 4)        AS valid_rate,
       ROUND(AVG(p.hallucinated), 4) AS hallucination_rate,
       ROUND(AVG(p.latency_ms), 2)   AS mean_latency_ms
FROM predictions p JOIN samples s ON s.id = p.sample_id
GROUP BY p.run_id, s.split;

-- Field-level true/false positives and negatives, straight from the JSON columns.
CREATE VIEW IF NOT EXISTS field_counts AS
WITH f(field) AS (VALUES ('sub'),('sev'),('comp'),('evt'),('code'),('dev'),('codec'),('res'),('fps'),('ms'),('n')),
x AS (
  SELECT p.run_id, s.split, f.field,
         json_extract(s.label, '$.' || f.field) AS gold,
         json_extract(p.pred,  '$.' || f.field) AS pred
  FROM predictions p JOIN samples s ON s.id = p.sample_id CROSS JOIN f
)
SELECT run_id, split, field,
       SUM(gold IS NOT NULL AND pred IS NOT NULL AND gold = pred)        AS tp,
       SUM(pred IS NOT NULL AND (gold IS NULL OR gold <> pred))          AS fp,
       SUM(gold IS NOT NULL AND (pred IS NULL OR gold <> pred))          AS fn
FROM x GROUP BY run_id, split, field;

CREATE VIEW IF NOT EXISTS field_f1 AS
SELECT run_id, split, field, tp, fp, fn,
       ROUND(1.0 * tp / NULLIF(tp + fp, 0), 4) AS precision,
       ROUND(1.0 * tp / NULLIF(tp + fn, 0), 4) AS recall,
       ROUND(2.0 * tp / NULLIF(2 * tp + fp + fn, 0), 4) AS f1
FROM field_counts;

CREATE VIEW IF NOT EXISTS micro_f1 AS
SELECT run_id, split, SUM(tp) AS tp, SUM(fp) AS fp, SUM(fn) AS fn,
       ROUND(2.0 * SUM(tp) / NULLIF(2 * SUM(tp) + SUM(fp) + SUM(fn), 0), 4) AS f1
FROM field_counts GROUP BY run_id, split;
