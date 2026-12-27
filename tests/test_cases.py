"""Every labelled income case gets its expected verdict and issues when the documents are read correctly."""
import json
from pathlib import Path

import pytest

import agent.check
from agent.extract import drop_unprinted, mask_aadhaar
from tests.specimen_reader import read_specimen

ROOT = Path(__file__).resolve().parent.parent
CASES = [c for c in json.loads((ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))
         if json.loads((ROOT / "data" / "bundles" / c["bundle"] / "form.json").read_text(encoding="utf-8"))["service"] == "DL-INCOME"]


def read(text):
    """What extract_fields does around the model: hide long numbers first, then drop anything that isn't printed."""
    text = mask_aadhaar(text)
    return drop_unprinted(read_specimen(text), text)


# A case with a known_gap has the right label but the checker can't get there yet. strict: once the gap is closed the test
# fails until known_gap is removed from the case.
@pytest.mark.parametrize("case", [
    pytest.param(c, id=c["bundle"], marks=[pytest.mark.xfail(reason=c["known_gap"], strict=True)] if "known_gap" in c else [])
    for c in CASES])
def test_income_case(case, monkeypatch):
    monkeypatch.setattr(agent.check, "extract_fields", read)
    got = agent.check.run(ROOT / "data" / "bundles" / case["bundle"])
    assert (got["verdict"], {i["code"] for i in got["issues"]}) == (case["verdict"], set(case["issues"]))
