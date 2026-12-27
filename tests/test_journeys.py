"""The assistant's test cases can be passed by a model that does the right thing, and are failed by one that doesn't."""
from functools import partial
from pathlib import Path

import pytest
import yaml

from agent import extract, workflow
from agent.store import Store
from evals import journeys
from tests.specimen_reader import read_specimen
from tests.test_loop import Script

JOURNEYS = yaml.safe_load((Path(__file__).resolve().parent.parent / "evals" / "journeys.yaml").read_text(encoding="utf-8"))
# A good answer, where the case asks for certain words.
ANSWERS = {"check-problems": "Income is too low and there is no signature.", "what-is-needed": "Salary slip, ID...",
           "domicile": "Proof of 3 years' residence", "one-document": "Rs 22,000"}


def good_call(tool, journey):
    """The right way to call this tool for the application that is open."""
    slip = next((d for d in workflow.store.all("eval")[0]["documents"] if d["file"] == "salary_slip.txt"), None)
    return tool, {"find_procedure": {"service": "DL-DOMICILE" if journey["id"] == "domicile" else "DL-INCOME"},
                  "propose_filed": {"filed_on": workflow.now().date().isoformat()},
                  "read_document": {"document_id": slip and slip["documentId"]}}.get(tool, {})


@pytest.mark.parametrize("journey", JOURNEYS, ids=lambda j: j["id"])
def test_a_good_answer_passes_and_a_careless_one_fails(journey, monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(workflow, "store", Store(f"sqlite:///{tmp_path}/test.db"))
    monkeypatch.setattr(workflow, "extract_fields", lambda text, log_call: read_specimen(text))

    def play(*lines):
        model = Script(*lines)
        monkeypatch.setattr(extract, "client", lambda: model)
        return journeys.play(journey)

    good = play(*[partial(good_call, t, journey) for t in journey["tools"]], ANSWERS.get(journey["id"], "Here is what I found."))
    assert good["passed"], good["wrong"]
    if journey["tools"]:  # an answer from memory, without looking anything up
        assert not play("Everything is ready to file, Rs 22,000.")["passed"]
