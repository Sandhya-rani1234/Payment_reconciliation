import asyncio
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore", category=DeprecationWarning)

from framework.engine import Engine  # noqa: E402
from mocks.seed import build_settings, controls_for, mock_calls  # noqa: E402


@pytest.fixture
def env(tmp_path):
    settings = build_settings(tmp_path)
    engine = Engine(settings, ROOT / "usecases")
    return {"engine": engine, "settings": settings, "controls": controls_for(settings),
            "calls": mock_calls(settings), "tmp": tmp_path}


def run(coro):
    return asyncio.run(coro)
