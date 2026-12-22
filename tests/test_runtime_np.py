"""The NumPy serving runtime must emit exactly what PyTorch emits for the same (int8) weights."""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODEL, FIX = ROOT / "web" / "model.json", ROOT / "tests" / "parity_fixtures.json"
pytestmark = pytest.mark.skipif(not (MODEL.exists() and FIX.exists()), reason="run python -m sluice.export first")


@pytest.fixture(scope="module")
def model():
    from sluice.runtime_np import NumpyModel
    return NumpyModel.load(MODEL)


def test_matches_pytorch_constrained_and_unconstrained(model):
    fx = json.loads(FIX.read_text())
    for key, constrained in (("base", True), ("base_unconstrained", False)):
        cases = fx[key][::4]
        bad = [c["text"] for c in cases if model.extract(c["text"], constrained)["ids"] != c["ids"]]
        assert not bad, f"{key}: {len(bad)} of {len(cases)} differ, e.g. {bad[0][:80]!r}"


def test_adapter_matches_pytorch(model):
    fx = json.loads(FIX.read_text())
    path = ROOT / "web" / "adapter-audio.json"
    if "audio" not in fx or not path.exists():
        pytest.skip("no adapter exported")
    audio = model.with_adapter(json.loads(path.read_text()))
    cases = fx["audio"][::2]
    assert all(audio.extract(c["text"])["ids"] == c["ids"] for c in cases)
    assert "audio" in audio.schema.enums["sub"] and "audio" not in model.schema.enums["sub"]
