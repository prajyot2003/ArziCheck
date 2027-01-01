"""Questions answered from the official pages: what the search finds, what the model sees, and which answers are held back."""
import json
from collections import Counter
from urllib.parse import urlparse

import pytest
from openai import OpenAIError

from agent import extract, official, workflow
from evals.questions import load, missed
from tests.test_loop import Script
from tests.test_service import api  # noqa: F401 (api is a fixture)


@pytest.fixture
def ask(api, monkeypatch):
    def ask(text, reply, earlier=()):
        model = Script(json.dumps(reply) if isinstance(reply, dict) else reply)
        monkeypatch.setattr(extract, "client", lambda: model)
        r = api.post("/v1/ask", json={"text": text, "earlier": list(earlier)})
        assert r.status_code == 200
        return r.json(), model
    return ask


def test_every_note_comes_from_a_government_page():
    about = Counter(n["about"] for n in official.NOTES)
    assert set(about.values()) == {1}  # evals/questions.yaml names notes by it
    for n in official.NOTES:
        host = urlparse(n["page"]["url"]).hostname
        assert host == "cdn.s3waas.gov.in" or host.endswith((".delhi.gov.in", ".delhigovt.nic.in")), n["page"]["url"]
        assert n["page"]["read_on"]
    topics = Counter(n["disagrees"] for n in official.NOTES if "disagrees" in n)
    assert min(topics.values()) >= 2


@pytest.mark.parametrize("q", [q for q in load() if q["group"] != "hard" and q["want"]], ids=lambda q: q["ask"])
def test_the_search_finds_the_note_with_the_answer(q):
    assert not missed(q)


def test_two_pages_that_disagree_are_always_given_together():
    days = {n["page"]["site"]: n["text"] for n in official.search("income certificate kitne din mein banta hai?") if n.get("disagrees") == "income-time"}
    assert "21 days" in days["e-District Delhi"] and "14 days" in days["Revenue Department"]


def test_the_answer_links_to_the_pages_it_used(ask):
    got, model = ask("income certificate kitne din mein banta hai?", {"found": True, "answer": " e-District par 21 din. ", "notes": [1, 1, 99]})
    assert got["text"] == "e-District par 21 din."
    [page] = got["sources"]
    assert page["url"].startswith("https://edistrict.delhigovt.nic.in/") and page["read_on"] == "2027-01-01"
    system, question = model.seen[0]
    assert system["content"] == official.SYSTEM_PROMPT and question["content"].count("\n[") <= official.BEST + 3
    [call] = workflow.store.calls()
    assert call["purpose"] == "official" and call["run_id"].startswith("ask_") and call["session_id"] is None


def test_it_remembers_the_question_before(ask):
    earlier = [{"role": "operator", "text": "domicile certificate ke liye kya documents lagenge?"}, {"role": "agent", "text": "Ek identity proof..."}]
    _, model = ask("aur uski fees?", {"found": True, "answer": "Koi fee nahi.", "notes": [1]}, earlier)
    assert [m["role"] for m in model.seen[0]] == ["system", "user", "assistant", "user"]
    assert "Domicile Certificate: fee" in model.seen[0][-1]["content"]


@pytest.mark.parametrize("reply", [
    {"found": False, "answer": "You need Form 10.", "notes": [1]},
    {"found": True, "answer": "You need Form X.", "notes": []},
    {"found": True, "answer": "You need Form X.", "notes": [99, 0, -1]},
])
def test_an_answer_without_a_source_is_held_back(ask, reply):
    assert ask("How do I renew my passport?", reply)[0] | {"at": 0} == {"role": "agent", "at": 0, "text": official.NOT_FOUND["en"], "sources": []}
    assert ask("पासपोर्ट कैसे बनेगा?", reply)[0]["text"] == official.NOT_FOUND["hi"]


@pytest.mark.parametrize("reply, error", [
    ({"found": True, "answer": "The fee is Rs 250.", "notes": [1]}, "NUMBER_NOT_IN_NOTES"),
    ({"found": True, "answer": "इसमें ४५ दिन लगते हैं", "notes": [1]}, "NUMBER_NOT_IN_NOTES"),
    ("not json", "INVALID_REPLY"),
    (OpenAIError("out of quota"), "OpenAIError"),
])
def test_without_a_sound_answer_it_shows_the_notes(ask, reply, error):
    got, _ = ask("photo ka size kya hona chahiye", reply)
    assert got["text"].startswith(official.ONLY_NOTES["en"]) and "5 cm by 4.5 cm" in got["text"] and got["sources"]
    assert workflow.store.calls()[0]["error"] == error


def test_long_numbers_never_reach_the_model(ask):
    _, model = ask("mera aadhaar 0000 1111 2222 hai, chalega?", {"found": False, "answer": "", "notes": []}, [{"role": "operator", "text": "0000 1111 3333"}])
    sent = json.dumps(model.seen)
    assert "1111" not in sent and "XXXX XXXX 2222" in sent


def test_it_refuses_too_much(api):
    assert api.post("/v1/ask", json={"text": " "}).status_code == 422
    assert api.post("/v1/ask", json={"text": "a" * 1001}).status_code == 422
    assert api.post("/v1/ask", json={"text": "a", "earlier": [{"role": "system", "text": "a"}]}).status_code == 422
    assert api.post("/v1/ask", json={"text": "a", "earlier": [{"role": "agent", "text": "a"}] * 5}).status_code == 422
