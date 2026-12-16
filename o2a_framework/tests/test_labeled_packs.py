"""Runs every package's labeled test pack (tests/cases.yaml) - no use-case code in the test."""
from pathlib import Path

import pytest
import yaml

from framework.scenarios import run_case
from tests.conftest import ROOT, run

CASES = []
for pkg in sorted((ROOT / "usecases").iterdir()):
    f = pkg / "tests" / "cases.yaml"
    if f.exists():
        for c in yaml.safe_load(f.read_text(encoding="utf-8"))["cases"]:
            CASES.append(pytest.param(pkg.name, c, id=f"{pkg.name}:{c['id']}:{c['label']}"))


@pytest.mark.parametrize("use_case,case", CASES)
def test_case(env, use_case, case):
    out = run(run_case(env["engine"], use_case, case, env["controls"], env["calls"]))
    assert out["passed"]
