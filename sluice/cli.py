"""Command line.

    python -m sluice.cli extract "E CCodec: hevc decoder init failed rc=-12 (3840x2160)"
    python -m sluice.cli extract --file incidents.log --adapter audio
    python -m sluice.cli mine device.log --csv incidents.csv
    python -m sluice.cli db "SELECT * FROM run_split_metrics WHERE run_id='base'"
    python -m sluice.cli serve
"""
from __future__ import annotations

import argparse
import json
import re
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sluice")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract", help="extract records from text or a file (incidents separated by blank lines)")
    ex.add_argument("text", nargs="?")
    ex.add_argument("--file")
    ex.add_argument("--adapter")
    ex.add_argument("--unconstrained", action="store_true")
    mn = sub.add_parser("mine", help="mine a whole log file: one record per warning-or-worse line the gate accepts")
    mn.add_argument("file")
    mn.add_argument("--adapter")
    mn.add_argument("--csv", help="write the incidents to this CSV file")
    mn.add_argument("--all", action="store_true", help="include lines the relevance gate rejected")
    q = sub.add_parser("db", help="run a read-only SQL query on the evaluation database")
    q.add_argument("sql")
    fb = sub.add_parser("feedback", help="corrections collected by the live API (reads the database named by DATABASE_URL)")
    fb.add_argument("action", choices=["export", "pull"], help="export: print them as JSON lines; pull: add them to the training database as split 'feedback'")
    sv = sub.add_parser("serve", help="start the REST API and the site")
    sv.add_argument("--port", type=int, default=7860)
    a = ap.parse_args(argv)

    if a.cmd == "extract":
        from .service import get_extractor
        if a.file:
            texts = [b.strip() for b in re.split(r"\n\s*\n", open(a.file).read()) if b.strip()]
        elif a.text:
            texts = [a.text]
        else:
            texts = [sys.stdin.read()]
        for r in get_extractor().extract(texts, a.adapter, not a.unconstrained):
            print(json.dumps(r))
    elif a.cmd == "mine":
        import csv
        from .schema import KEYS
        from .service import get_extractor
        res = get_extractor().mine(open(a.file, errors="replace").read(), a.adapter)
        rows = [r for r in res["rows"] if a.all or r["incident"]]
        print(f"{res['lines']} lines, {res['candidates']} at warning level or worse, {res['incidents']} incidents", file=sys.stderr)
        cols = ["line", "incident", "relevance", "confidence", *KEYS, "text"]
        out = csv.writer(open(a.csv, "w", newline="") if a.csv else sys.stdout)
        out.writerow(cols)
        for r in rows:
            out.writerow([r["line"], int(r["incident"]), r["relevance"], r["confidence"], *(r["record"].get(k, "") for k in KEYS), r["text"]])
    elif a.cmd == "db":
        from .api import read_only_query
        res = read_only_query(a.sql, 1000)
        print("\t".join(res["columns"]))
        for row in res["rows"]:
            print("\t".join(str(x) for x in row))
    elif a.cmd == "feedback":
        from .live import LiveDB
        rows = LiveDB().export_corrections()
        if a.action == "export":
            for r in rows:
                print(json.dumps(r))
        else:
            from . import db
            from .tokenizer import Tokenizer
            tok = Tokenizer.load(db.DEFAULT_DB.parent / "tokenizer.json")
            con = db.connect()
            have = {t for (t,) in con.execute("SELECT template FROM samples WHERE split = 'feedback'")}
            new = [r for r in rows if f"feedback/{r['id']}" not in have]
            for r in new:
                rec = r["corrected"]
                con.execute("INSERT INTO samples(split, subsystem, event, format, template, is_ood, is_noisy, distractors, n_tokens, text, label, dataset_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            ("feedback", rec.get("sub", ""), rec.get("evt", ""), "user", f"feedback/{r['id']}", 1, 0, max(0, r["text"].count("\n")),
                             len(tok.encode(r["text"])[0]), r["text"], json.dumps(rec), "feedback"))
            con.commit()
            print(f"{len(rows)} corrections in the live database, {len(new)} new; split 'feedback' now holds {len(have) + len(new)} samples", file=sys.stderr)
    else:
        import uvicorn
        uvicorn.run("sluice.api:app", host="0.0.0.0", port=a.port)


if __name__ == "__main__":
    main()
