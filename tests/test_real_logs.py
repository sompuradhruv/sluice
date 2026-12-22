"""The real-log analysis and the notebook, checked without any network access."""
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

LOG = """03-17 16:13:38.811  1702  2395 D WindowManager: printFreezingDisplayLogs opening app
03-17 16:13:40.001  1702 17632 W ActivityManager: getRunningAppProcesses: caller 10111 does not hold REAL_GET_TASKS; limiting output
03-17 16:13:40.105  1702 17633 W ActivityManager: getRunningAppProcesses: caller 10113 does not hold REAL_GET_TASKS; limiting output
03-17 16:13:41.220  2227  2227 W KeyguardUpdateMonitor: registerCallback not in UI.
03-17 16:13:42.330   612   800 E CameraService: sensor imx766 i2c transfer failed on bus 2 rc=-110
"""


def test_analyse_counts_components_and_gate_decisions(trained):
    from real_logs import analyse
    out = analyse(LOG, trained.model())
    assert out["lines"] == 5 and out["candidates"] == 4 and out["examined"] == 4
    assert out["distinct_messages"] == 3, "the two ActivityManager lines differ only in a number"
    assert out["kept"] + out["rejected"] == 4
    comps = {c["component"]: c for c in out["components"]}
    assert comps["ActivityManager"]["lines"] == 2 and comps["ActivityManager"]["kept"] == 0 and not comps["ActivityManager"]["in_scope"]
    assert comps["CameraService"]["in_scope"] and comps["CameraService"]["kept"] == 1 and out["in_scope_kept"] == 1
    assert out["examples_kept"][0]["record"]["dev"] == "imx766" and out["kept_events"] == {"sensor_i2c_fail": 1}
    assert analyse(LOG, trained.model(), limit=2)["examined"] == 2


def test_notebook_is_valid_and_its_code_parses():
    nb = json.loads((ROOT / "notebooks" / "llm_comparison.ipynb").read_text())
    assert nb["nbformat"] == 4
    code = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code) >= 8
    for src in code:
        ast.parse(src)
    assert not any(c.get("outputs") for c in nb["cells"] if c["cell_type"] == "code"), "the notebook ships without outputs"


def test_site_ships_no_llm_numbers_that_were_not_measured():
    d = json.loads((ROOT / "web" / "data" / "llm_comparison.json").read_text())
    assert d["status"] in ("not_run", "ok"), "a dry run of the notebook must never be published"
