import os
from pathlib import Path

import pytest

# Keep HTTP budget tests on the CI profile even if a local harness session exported local.
os.environ.pop("DATAHUNTER_HTTP_PROFILE", None)

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "food_intelligence"


@pytest.fixture
def fixtures_dir():
    return FIXTURES
