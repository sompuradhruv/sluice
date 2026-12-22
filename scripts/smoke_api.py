"""Start the API the way the host does and call every endpoint once.  Needs requirements-serve.txt only.

    python scripts/smoke_api.py            # starts uvicorn on a free port, checks, stops it
    python scripts/smoke_api.py https://sluice-api.onrender.com     # checks a deployed API instead
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINE = "<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110"
OTHER = "09-22 20:13:11.963 22930  6751 W Vold: fsck failed on /dev/block/dm-4 with status 5"


def call(base: str, path: str, body: dict | None = None, timeout: float = 90):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def check(base: str) -> None:
    h = call(base, "/health")
    assert h["status"] == "ok" and "torch" not in h["runtime"], h
    print(f"health   ok: {h['parameters']:,} parameters, runtime {h['runtime']}, adapters {h['adapters']}")
    r = call(base, "/extract", {"text": LINE})
    assert r["record"] == {"sub": "camera", "sev": "error", "comp": "exynos-is", "evt": "sensor_i2c_fail", "code": "-110", "dev": "imx766"}, r
    print(f"extract  ok: {r['record']}  relevance {r['relevance']}  {r['latency_ms']} ms")
    b = call(base, "/extract/batch", {"texts": [LINE, LINE]})
    assert len(b["results"]) == 2
    m = call(base, "/mine", {"text": "\n".join(["09-22 20:13:11.100  1200  1300 I ActivityManager: Displayed com.example/.Main", LINE, OTHER])})
    assert m["lines"] == 3 and m["candidates"] == 2 and [x["incident"] for x in m["rows"]] == [True, False], m
    print(f"mine     ok: {m['candidates']} candidate lines, {m['incidents']} incident, threshold {m['threshold']}")
    s = call(base, "/schema")
    assert "evt" in s["enums"]
    q = call(base, "/sql", {"sql": "SELECT COUNT(*) FROM samples"})
    print(f"sql      ok: {q['rows'][0][0]:,} samples in the evaluation database")
    time.sleep(1.0)   # the request log is written just after each response
    lv = call(base, "/live/stats")
    if lv.get("available"):
        kind = "PostgreSQL (kept across restarts)" if lv["persistent"] else "SQLite file (lost when the service restarts)"
        print(f"live db  ok: {kind}; {lv['requests']['total']:,} requests logged, {lv['corrections']['total']:,} saved records")
        assert lv["requests"]["total"] >= 3, "the calls above should be in the request log"
    else:
        print(f"live db  NOT REACHABLE: configured as {lv.get('kind')}; check DATABASE_URL.  Extraction works without it.")


def main():
    if len(sys.argv) > 1:
        return check(sys.argv[1].rstrip("/"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "sluice.api:app", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env={**os.environ, "PORT": str(port)})
    base, t0 = f"http://127.0.0.1:{port}", time.time()
    try:
        while True:
            try:
                call(base, "/health", timeout=2)
                break
            except Exception:
                if proc.poll() is not None or time.time() - t0 > 60:
                    raise SystemExit("the API did not start")
                time.sleep(0.3)
        print(f"started in {time.time() - t0:.1f} s")
        check(base)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    main()
