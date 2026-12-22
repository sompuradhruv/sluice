"""Generate every split, train the tokenizer on the base training split, fill the database."""
import json, sys, statistics as st
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sluice import datagen, db
from sluice.tokenizer import Tokenizer

root = Path(__file__).resolve().parent.parent
art = root / "artifacts"; art.mkdir(exist_ok=True)
splits = {name: datagen.build_split(name) for name in datagen.SPLITS}

# tokenizer sees base training inputs and their records only (audio arrives later, as it would in practice)
corpus = [s.text for s in splits["train"]] + [" ".join(str(v) for v in s.record.values()) for s in splits["train"]]
tok = Tokenizer.train(corpus, n_merges=int(sys.argv[1]) if len(sys.argv) > 1 else 700)
tok.save(art / "tokenizer.json")

dbp = art / "sluice.db"
if dbp.exists(): dbp.unlink()
con = db.connect(dbp)
for name, ss in splits.items():
    bad = [s for s in ss if not datagen.copy_fields_are_spans(s, tok)]
    assert not bad, (name, bad[0])
    lens = [len(tok.encode(s.text)[0]) for s in ss]
    tl = [len(tok.encode_record(s.record)) for s in ss]
    db.insert_samples(con, ss, lens)
    print(f"{name:15s} n={len(ss):5d} src tokens mean={st.mean(lens):5.1f} p95={sorted(lens)[int(.95*len(lens))]:4d} max={max(lens):4d} | tgt mean={st.mean(tl):4.1f} max={max(tl)}")
con.execute("INSERT OR REPLACE INTO meta VALUES ('dataset_version', ?)", (db.DATASET_VERSION,))
con.execute("INSERT OR REPLACE INTO meta VALUES ('vocab_size', ?)", (str(len(tok)),))
con.commit()
print("vocab", len(tok))
tr = {s.text for s in splits["train"]}
print("train/test text overlap:", sum(s.text in tr for n in ("val","test_id","test_ood","test_noisy") for s in splits[n]))
