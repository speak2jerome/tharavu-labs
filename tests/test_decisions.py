"""Decisions: the question types, recording, training a small model, shadow, approval, live, and going back.
A scripted teacher stands in for the large model; the last test asks the real one (marked `model`)."""
from __future__ import annotations

import os
import random

import pytest

from da_server import approvals as approvals_mod
from da_server import config, decisions, llm
from da_server.approvals import approvals

TOPICS = {
    "Cards": ["my debit card was declined at the shop", "credit card charged twice for one purchase", "card blocked after wrong pin",
              "new card never arrived by post", "contactless card payment failed again"],
    "Loans": ["home loan interest rate was raised without notice", "personal loan closure letter not sent", "emi deducted twice this month",
              "loan application pending for six weeks", "foreclosure charges on my loan are wrong"],
    "Mobile App": ["the app logs me out during upi", "app crashes when i open statements", "cannot log in to the mobile app after update",
                   "upi payment stuck in the app", "app shows wrong balance until restart"],
    "ATM": ["atm swallowed my cash deposit", "atm did not dispense cash but debited", "atm out of service every weekend",
            "cash withdrawal at atm short by 500", "atm screen frozen mid transaction"],
}
FILLER = ["please fix", "this is unacceptable", "third time now", "since monday", "at the main branch", "very urgent", "kindly look into it",
          "i have been a customer for years", "no reply from support", "thanks"]


def texts(n: int, seed: int = 1) -> list[tuple[str, str]]:
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        topic = list(TOPICS)[i % len(TOPICS)]
        out.append((f"{rnd.choice(TOPICS[topic])}, {rnd.choice(FILLER)} {rnd.choice(FILLER)} ref {rnd.randint(1000, 9999)}", topic))
    return out


@pytest.fixture()
def teacher(monkeypatch):
    """Answers by keyword, with full confidence, and counts how often it is asked."""
    calls = {"n": 0}

    def fake_ask(state, questions):
        calls["n"] += 1
        out = {}
        for qid, q in questions.items():
            labels = decisions._labels(q)
            low = state.lower()
            if q["type"] == "noul":
                p = 0.97 if ("close my account" in low or "cancel" in low) else 0.04
                out[qid] = decisions._answer(q, [p, 1 - p])
                continue
            words = {"Loans": ("loan", "emi "), "ATM": ("atm",), "Cards": ("card",), "Mobile App": ("app ", "the app", "upi")}
            hit = next((lab for lab in ("Loans", "ATM", "Cards", "Mobile App") if lab in labels and any(w in low for w in words[lab])), labels[0])
            out[qid] = decisions._answer(q, [0.94 if lab == hit else 0.06 / (len(labels) - 1) for lab in labels])
        return out
    monkeypatch.setattr(decisions, "ask", fake_ask)
    monkeypatch.setattr(approvals_mod, "WAIT_S", 0.2)
    yield calls
    import shutil
    shutil.rmtree(config.STATE / "decisions", ignore_errors=True)
    decisions._models.clear()
    for a in approvals().list():
        approvals().decide(a["id"], "deny")


OPTIONS = "Cards | Loans | Mobile App | ATM"


def test_questions_and_answers_have_the_wire_shape():
    q = decisions.make_question("choice", "  What is it   about? ", ["Cards", "Loans"])
    assert q == {"type": "choice", "instructions": "What is it about?", "criteria": {"Cards": None, "Loans": None}}
    assert decisions._answer(q, [0.9, 0.1]) == {"type": "choice", "choice": "Cards", "label": "Cards", "confidence": 0.9,
                                                "probabilities": {"Cards": 0.9, "Loans": 0.1}}
    n = decisions._answer(decisions.make_question("noul", "Refund asked?"), [0.2, 0.8])
    assert n["noul"] == 0.2 and n["label"] == "no" and n["confidence"] == 0.8
    s = decisions._answer(decisions.make_question("score", "How angry?", ["calm", "annoyed", "furious"]), [0.1, 0.3, 0.6])
    assert s["score"] == pytest.approx(1.5) and s["label"] == "furious" and s["legend"] == {"0": "calm", "1": "annoyed", "2": "furious"}
    for bad in (("choice", "q", ["only one"]), ("choice", "q", ["a", "A"]), ("score", "q", ["x"]), ("noul", "", None), ("essay", "q", None)):
        with pytest.raises(decisions.DecisionError):
            decisions.make_question(*bad)
    prompt, n_opts = decisions._prompt("some text", decisions.make_question("choice", "Topic?", ["Cards", "Loans"], {"Cards": "debit or credit card"}))
    assert n_opts == 2 and "A. Cards: debit or credit card" in prompt and prompt.rstrip().endswith("Answer with the letter only.")


def test_one_text_and_the_three_question_types(teacher, da):
    r = da("decide", {"question": "What is the complaint about?", "options": OPTIONS, "text": "the app logs me out during upi"})
    assert r["ok"] and r["summary"].startswith("Mobile App · confidence 94%"), r
    r = da("decide", {"question": "Is the customer threatening to leave?", "text": "refund me or I close my account"})
    assert r["summary"].startswith("yes · confidence 97%")
    assert not da("decide", {"question": "Topic?", "options": "one"})["ok"]
    assert not da("decide", {"question": "Topic?", "options": OPTIONS})["ok"]                     # nothing to decide about
    assert "named decision" in da("decide", {"question": "Topic?", "options": OPTIONS, "table": "files.regional_plan", "column": "region"})["error"]


def test_a_table_is_decided_once_and_continues_where_it_stopped(teacher, da):
    rows = texts(60)
    values = ", ".join(f"({i}, '{t}')" for i, (t, _) in enumerate(rows))
    assert da("sql", {"query": f"SELECT * FROM (VALUES {values}) AS t(cid, body)", "save_as": "dt_complaints"})["ok"]
    args = {"question": "What is the complaint about?", "options": OPTIONS, "table": "cache.dt_complaints", "column": "body",
            "id_col": "cid", "name": "dt_topic", "limit": 25}
    first = da("decide", args)
    assert first["ok"] and first["summary"] == "25 of 60 row(s) decided" and any("35 row(s) left" in n for n in first["notes"]), first
    assert teacher["n"] == 25
    second = da("decide", {**args, "limit": 100})
    assert second["summary"] == "60 of 60 row(s) decided" and teacher["n"] == 60 and any("25 known from before" in n for n in second["notes"])
    third = da("decide", args)                                                              # everything known: no model calls
    assert third["summary"] == "60 of 60 row(s) decided" and teacher["n"] == 60
    assert dict(third["table"]["rows"]) == {"Cards": 15, "Loans": 15, "Mobile App": 15, "ATM": 15}
    got = da("sql", {"query": "SELECT c.cid, d.answer, d.decided_by FROM cache.dt_complaints c JOIN cache.dt_topic_decided d ON d.id = c.cid ORDER BY 1"})
    answers = [r[1] for r in got["table"]["rows"]]
    assert answers[:4] == ["Cards", "Loans", "Mobile App", "ATM"]
    wrong = da("decide", {**args, "options": "Cards | Loans"})
    assert not wrong["ok"] and "different question or options" in wrong["error"]
    da("drop", {"name": "dt_complaints"})
    da("drop", {"name": "dt_topic_decided"})


def test_record_train_shadow_approve_live_and_back(teacher, da, monkeypatch):
    q = decisions.make_question("choice", "What is the complaint about?", OPTIONS.split(" | "))
    decisions.define("lt_topic", q)
    r = da("decide train", {"name": "lt_topic"})
    assert not r["ok"] and "needs at least 150" in r["error"]

    for t, _ in texts(200, seed=3):                                   # record: the teacher answers everything
        assert decisions.decide("lt_topic", t)["by"] == "teacher"
    assert teacher["n"] == 200 and decisions.status("lt_topic")["examples"] >= 150

    trained = da("decide train", {"name": "lt_topic"})
    assert trained["ok"], trained
    d = decisions.load("lt_topic")
    m = d["model"]
    assert d["mode"] == "shadow" and m["cv_accuracy"] > 0.95 and m["threshold"] <= 1 and m["coverage"] > 0.5
    assert len(m["board"]) == 3 and m["candidate"] in {b["candidate"] for b in m["board"]}
    report = (config.STATE / "decisions" / "lt_topic" / "report.md").read_text(encoding="utf-8")
    assert "Confusion on held-out folds" in report and "Gates for going live" in report and "(chosen)" in report

    blocked = da("decide promote", {"name": "lt_topic"})               # trained is not enough: it has to prove itself in shadow
    assert not blocked["ok"] and "shadow decisions" in blocked["error"]
    for t, _ in texts(60, seed=11):                                   # shadow: both answer, the teacher's answer is used
        assert decisions.decide("lt_topic", t)["by"] == "teacher"
    s = decisions.status("lt_topic")
    assert s["decision"]["counts"]["shadow_n"] >= 40 and s["shadow_agreement"] > 0.9 and s["ready"]
    assert "ready to go live" in da("decide status", {"name": "lt_topic"})["text"]

    ask = da("decide promote", {"name": "lt_topic"})                   # and then the user has to say yes
    assert not ask["ok"] and "needs the user's approval" in ask["error"]
    req = next(a for a in approvals().list() if a["kind"] == "decision_live")
    assert "lt_topic" in req["action"] and "agreed on" in req["detail"]
    approvals().decide(req["id"], "allow")
    assert da("decide promote", {"name": "lt_topic"})["ok"] and decisions.load("lt_topic")["mode"] == "live"

    before = teacher["n"]
    monkeypatch.setattr(decisions.random, "random", lambda: 0.99)     # no spot checks in this stretch
    by = [decisions.decide("lt_topic", t)["by"] for t, _ in texts(40, seed=23)]
    assert by.count("model") >= 30 and teacher["n"] - before == by.count("teacher")       # the large model is mostly not asked
    odd = decisions.decide("lt_topic", "quarterly statement format query about something else entirely")
    assert odd["by"] in ("teacher", "model")
    listing = da("decide status", {})
    assert listing["table"]["rows"][0][:2] == ["lt_topic", "live"]

    # drift: the teacher starts disagreeing; spot checks notice and the decision goes back to shadow
    monkeypatch.setattr(decisions.random, "random", lambda: 0.0)      # check every answer
    monkeypatch.setattr(decisions, "ask", lambda state, qs: {"q": decisions._answer(q, [0.01, 0.01, 0.01, 0.97])})
    for t, _ in texts(40, seed=31):
        decisions.decide("lt_topic", t)
    d = decisions.load("lt_topic")
    assert d["mode"] == "shadow" and "fell to" in d["demoted"]["why"]
    assert da("decide demote", {"name": "lt_topic"})["ok"]


def test_a_decision_server_can_stand_in_for_the_loaded_model(monkeypatch):
    seen = {}

    class Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"model": "laya:en", "answers": {"topic": {"type": "choice", "choice": "Loans", "confidence": 0.8,
                                                              "probabilities": {"Cards": 0.1, "Loans": 0.9}},
                                                    "leaving": {"type": "noul", "noul": 0.93}}, "usage": {"input_tokens": 40, "output_tokens": 0}}

    def post(url, json=None, **kw):
        seen.update(url=url, body=json)
        return Resp()
    import httpx
    monkeypatch.setattr(httpx, "post", post)
    keep = {k: config.settings()[k] for k in ("decision_endpoint", "decision_model")}
    config.save_settings({"decision_endpoint": "http://127.0.0.1:11435/", "decision_model": "laya"})
    try:
        qs = {"topic": decisions.make_question("choice", "Topic?", ["Cards", "Loans"]), "leaving": decisions.make_question("noul", "Leaving?")}
        out = decisions.ask("my loan emi was deducted twice", qs)
        assert seen["url"] == "http://127.0.0.1:11435/v1/systemone" and seen["body"]["model"] == "laya"
        assert seen["body"]["questions"]["topic"] == {"type": "choice", "instructions": "Topic?", "criteria": {"Cards": None, "Loans": None}}
        assert out["topic"]["label"] == "Loans" and out["topic"]["confidence"] == 0.9 and out["leaving"]["label"] == "yes"
        assert decisions.teacher_name() == "endpoint:laya"
    finally:
        config.save_settings(keep)


@pytest.mark.model
def test_the_loaded_model_answers_typed_questions_in_one_token(monkeypatch):
    import httpx
    url = os.environ.get("LOCALDA_TEST_LLM", "http://127.0.0.1:18180")
    try:
        httpx.get(url + "/health", timeout=3)
    except Exception:
        pytest.skip("the model server is not running")
    monkeypatch.setenv("LOCALDA_LLM_UPSTREAM", url)
    q = {"topic": decisions.make_question("choice", "What is the complaint mainly about?", OPTIONS.split(" | ")),
         "leaving": decisions.make_question("noul", "Is the customer threatening to leave the bank?"),
         "anger": decisions.make_question("score", "How angry is the customer?", ["calm", "annoyed", "furious"])}
    import time
    t0 = time.time()
    a = decisions.ask_builtin("The mobile app keeps logging me out when I pay by UPI. Fix it this week or I am closing my account.", q)
    assert a["topic"]["label"] == "Mobile App" and a["topic"]["confidence"] > 0.8, a["topic"]
    assert a["leaving"]["label"] == "yes" and a["leaving"]["noul"] > 0.8, a["leaving"]
    assert a["anger"]["label"] in ("annoyed", "furious") and a["anger"]["score"] > 0.8
    b = decisions.ask_builtin("Thank you, the new debit card arrived and works fine.", q)
    assert b["topic"]["label"] == "Cards" and b["leaving"]["label"] == "no" and b["anger"]["label"] == "calm"
    assert time.time() - t0 < 30                                       # six one-token answers, not six essays
    r = llm.choose("Answer with one letter.", "Is water wet?\nA. yes\nB. no\nAnswer with the letter only.", 2)
    assert r["probs"][0] > 0.9 and r["mass"] > 0.9
