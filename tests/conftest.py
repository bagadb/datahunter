from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "food_intelligence"


@pytest.fixture
def fixtures_dir():
    return FIXTURES
