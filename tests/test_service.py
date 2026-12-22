"""End-to-end tests against the trained checkpoint (skipped if it has not been built)."""
import json

import pytest

LOG = "<3>[ 5739.303916] exynos-is: sensor imx766 i2c transfer failed on bus 2 rc=-110"
OTHER = "09-22 20:13:11.963 22930  6751 W Vold: fsck failed on /dev/block/dm-4 with status 5"
LOGFILE = "\n".join(["09-22 20:13:11.100  1200  1300 I ActivityManager: Displayed com.example/.Main: +350ms", LOG, "<6>[ 5739.400000] usb 1-1: new high-speed USB device", OTHER])


def test_extractor_copies_values(trained):
    r = trained.extract([LOG])[0]
    assert r["record"]["sub"] == "camera" and r["record"]["sev"] == "error"
    assert r["record"]["code"] == "-110" and r["record"]["dev"] == "imx766"
    assert r["problems"] == [] and 0 < r["confidence"] <= 1


def test_values_follow_the_input(trained):
    r = trained.extract([LOG.replace("imx766", "ov48b21").replace("-110", "-71")])[0]["record"]
    assert r["dev"] == "ov48b21" and r["code"] == "-71"


def test_rest_api(trained):
    from fastapi.testclient import TestClient
    from sluice.api import app
    c = TestClient(app)
    assert c.get("/health").json()["status"] == "ok"
    assert c.post("/extract", json={"text": LOG}).json()["record"]["evt"] == "sensor_i2c_fail"
    assert len(c.post("/extract/batch", json={"texts": [LOG, LOG]}).json()["results"]) == 2
    assert c.post("/extract", json={"text": LOG, "adapter": "nope"}).status_code == 404
    assert c.post("/sql", json={"sql": "SELECT COUNT(*) FROM samples"}).json()["rows"][0][0] > 0
    assert c.post("/sql", json={"sql": "DELETE FROM samples"}).status_code == 400
    assert c.post("/sql", json={"sql": "SELECT 1; DROP TABLE samples"}).status_code == 400
    assert "evt" in c.get("/schema").json()["enums"]
    m = c.post("/mine", json={"text": LOGFILE}).json()
    assert m["lines"] == 4 and m["candidates"] == 2
    assert [r["line"] for r in m["rows"]] == [2, 4] and m["rows"][0]["record"]["dev"] == "imx766"


def test_public_endpoints_bound_the_work_per_request(trained, monkeypatch):
    from fastapi.testclient import TestClient
    from sluice import api
    c = TestClient(api.app)
    monkeypatch.setattr(api, "SQL_SECONDS", 0.3)
    endless = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c"
    r = c.post("/sql", json={"sql": endless})
    assert r.status_code == 400 and "stopped" in r.json()["detail"]
    monkeypatch.setattr(api, "MAX_MINE_LINES", 1)
    m = c.post("/mine", json={"text": LOGFILE}).json()
    assert m["candidates"] == 2 and m["examined"] == 1 and m["truncated"] is True


def test_mcp_tools(trained):
    from sluice import mcp_server
    assert mcp_server.extract_incident(LOG)["record"]["dev"] == "imx766"
    assert len(mcp_server.extract_incidents([LOG, LOG])) == 2
    assert "audio" in mcp_server.get_schema("audio")["enums"]["sub"]
    assert mcp_server.query_eval_db("SELECT 1 AS one")["rows"] == [[1]]
    import asyncio
    listed = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in getattr(listed, "tools", listed)}
    assert names == {"extract_incident", "extract_incidents", "mine_log", "get_schema", "query_eval_db"}
    assert mcp_server.mine_log(LOGFILE)["candidates"] == 2


def test_langchain_tool(trained):
    pytest.importorskip("langchain_core")
    from sluice.langchain_tool import openai_function_schema, sluice_tool
    out = sluice_tool().invoke({"text": LOG})
    assert out["record"]["comp"] == "exynos-is"
    assert openai_function_schema()["function"]["parameters"]["required"] == ["text"]


def test_cli(trained, capsys, tmp_path):
    from sluice.cli import main
    main(["extract", LOG])
    assert json.loads(capsys.readouterr().out)["record"]["sub"] == "camera"
    f = tmp_path / "device.log"
    f.write_text(LOGFILE)
    main(["mine", str(f), "--all"])
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0].startswith("line,incident,relevance,confidence,sub") and len(out) == 3


def test_relevance_gate_separates_an_incident_from_another_components_error(trained):
    if not trained.model().gate:
        pytest.skip("no gate fitted; run python -m sluice.gate")
    inc, other = trained.extract([LOG, OTHER])
    thr = trained.model().gate["threshold"]
    assert inc["relevance"] > thr > other["relevance"]
    rows = trained.mine(LOGFILE)["rows"]
    assert [r["incident"] for r in rows] == [True, False]


def test_serving_does_not_import_pytorch():
    """The API host installs requirements-serve.txt only."""
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    code = "import sys; import sluice.api, sluice.cli, sluice.mcp_server; assert 'torch' not in sys.modules and 'sklearn' not in sys.modules"
    assert subprocess.run([sys.executable, "-c", code], cwd=root).returncode == 0
