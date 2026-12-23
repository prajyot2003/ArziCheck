"""Every labelled income case gets its expected verdict and issues when the documents are read correctly."""
import json
from pathlib import Path

import pytest

import agent.check
from tests.specimen_reader import read_specimen

ROOT = Path(__file__).resolve().parent.parent
CASES = [c for c in json.loads((ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))
         if json.loads((ROOT / "data" / "bundles" / c["bundle"] / "form.json").read_text(encoding="utf-8"))["service"] == "DL-INCOME"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["bundle"])
def test_income_case(case, monkeypatch):
    monkeypatch.setattr(agent.check, "extract_fields", read_specimen)
    got = agent.check.run(ROOT / "data" / "bundles" / case["bundle"])
    assert (got["verdict"], {i["code"] for i in got["issues"]}) == (case["verdict"], set(case["issues"]))
