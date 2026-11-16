import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from smartwater.config import load_config


@pytest.fixture(scope="session")
def cfg():
    return load_config()
