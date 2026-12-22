
# Tests must never write to a real live database: drop any configured PostgreSQL URL and send the
# request log and corrections of every API call made by the suite to a throwaway SQLite file.
import os as _os
import tempfile as _tempfile

_os.environ.pop("DATABASE_URL", None)
_os.environ["SLUICE_LIVE_DB"] = _os.path.join(_tempfile.mkdtemp(prefix="sluice-test-live-"), "live.db")

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def tok():
    from sluice import datagen
    from sluice.tokenizer import Tokenizer
    path = ROOT / "artifacts" / "tokenizer.json"
    if path.exists():
        return Tokenizer.load(path)
    g = datagen.Generator(1)
    return Tokenizer.train([g.sample(datagen.events_of(*datagen.BASE_SUBS)).text for _ in range(1500)], n_merges=300)


@pytest.fixture(scope="session")
def trained():
    """(extractor) if a trained checkpoint is present, else skip."""
    if not (ROOT / "artifacts" / "base.pt").exists():
        pytest.skip("no trained checkpoint; run scripts/run_experiments.sh")
    from sluice.service import get_extractor
    return get_extractor()
