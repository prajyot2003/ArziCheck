"""An eval that hits the daily limit carries on where it stopped, without paying for a reply twice."""
import json
from types import SimpleNamespace

import httpx
import pytest
from openai import RateLimitError

from agent import extract
from evals import run as evals_run
from tests.specimen_reader import read_specimen


class FakeModel:
    def __init__(self, quota):
        self.quota, self.requests = quota, 0
        self.chat = self.completions = self

    def with_options(self, **_):
        return self

    def create(self, messages, **_):
        if self.requests == self.quota:
            raise RateLimitError("quota", response=httpx.Response(429, request=httpx.Request("POST", "http://test")), body=None)
        self.requests += 1
        # The first reply ever is broken, so the run also has to replay a retry.
        reply = "not json" if self.requests == 1 and self.quota == 9 else read_specimen(messages[1]["content"]).model_dump_json()
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))], usage=None)


def test_stopped_run_carries_on(tmp_path, monkeypatch):
    monkeypatch.setattr(evals_run, "RESULTS", tmp_path / "results")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.chdir(tmp_path)  # keeps the call log out of the repo

    def run(quota):
        model = FakeModel(quota)
        monkeypatch.setattr(extract, "client", lambda: model)
        evals_run.main("v1")
        return model.requests

    result = tmp_path / "results" / "v1.json"
    with pytest.raises(SystemExit, match="with 2 of 60 cases done"):
        run(quota=9)  # 1 broken reply, 4 for b001, 4 for b002
    assert not result.exists()  # never a score from part of the cases
    documents = len(list((evals_run.ROOT / "data" / "bundles").glob("*/*.txt")))
    assert run(quota=1000) == documents - 8
    first = json.loads(result.read_text(encoding="utf-8"))
    assert first["summary"]["cases"] == 60 and first["summary"]["errors"] == 0
    assert run(quota=0) == 0  # everything is replayed
    assert json.loads(result.read_text(encoding="utf-8")) == first
