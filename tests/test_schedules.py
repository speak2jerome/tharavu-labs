"""Schedules: when they are due, who may create them, where results go. The run itself (a real turn in the
sandbox, with an e-mail delivered) is in tests/test_runtime.py."""
from __future__ import annotations

import datetime as dt
import time

import pytest

from da_server import approvals as approvals_mod
from da_server import config, context, schedules
from da_server.approvals import approvals
from da_server.connectors import open_connector, validate
from da_server.vault import vault
from smtp_sink import Sink

MON = dt.datetime(2026, 11, 30, 8, 0)            # a Monday


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(approvals_mod, "WAIT_S", 0.2)
    yield
    for s in schedules.all_():
        schedules.delete(s["id"])
    for a in approvals().list():
        approvals().decide(a["id"], "deny")
    for name in ("mail_test",):
        if vault().exists(name):
            vault().delete(name)
    context.end()


def channel(port: int = 2525, recipients: str = "cfo@example.com, ops@example.com") -> None:
    p, s = validate("smtp", {"host": "127.0.0.1", "port": port, "security": "none", "user": "", "sender": "reports@example.com",
                             "recipients": recipients}, {})
    if vault().exists("mail_test"):
        vault().delete("mail_test")
    vault().put("mail_test", "smtp", p, s)


def test_times_and_days_are_understood():
    assert [schedules.parse_time(t) for t in ("9", "09:00", "9am", "9.30", "5:15 pm", "12am", "23:59")] == \
        ["09:00", "09:00", "09:00", "09:30", "17:15", "00:00", "23:59"]
    for bad in ("25:00", "noon-ish", "", "9:75"):
        with pytest.raises(schedules.ScheduleError):
            schedules.parse_time(bad)
    assert schedules.parse_days("weekdays") == ["mon", "tue", "wed", "thu", "fri"] and schedules.parse_days("daily") == schedules.DAYS
    assert schedules.parse_days("Fri, mon wed") == ["mon", "wed", "fri"] and schedules.parse_days(["sat"]) == ["sat"]
    assert schedules.parse_days("monthly:1") == ["monthly:1"] and schedules.parse_days("2026-12-24") == ["2026-12-24"]
    with pytest.raises(schedules.ScheduleError):
        schedules.parse_days("someday")


def test_next_run():
    at = lambda *a: dt.datetime(*a).timestamp()                                           # noqa: E731
    assert schedules.next_run("09:00", schedules.DAYS, MON) == at(2026, 11, 30, 9, 0)                    # later today
    assert schedules.next_run("07:00", schedules.DAYS, MON) == at(2026, 12, 1, 7, 0)                     # already past: tomorrow
    assert schedules.next_run("09:00", ["sat"], MON) == at(2026, 12, 5, 9, 0)
    assert schedules.next_run("09:00", schedules.DAYS[:5], dt.datetime(2026, 12, 4, 10, 0)) == at(2026, 12, 7, 9, 0)   # Friday → Monday
    assert schedules.next_run("09:00", ["monthly:1"], MON) == at(2026, 12, 1, 9, 0)
    assert schedules.next_run("09:00", ["monthly:31"], dt.datetime(2027, 2, 1, 10, 0)) == at(2027, 2, 28, 9, 0)       # short month
    assert schedules.next_run("09:00", ["2026-12-24"], MON) == at(2026, 12, 24, 9, 0)
    assert schedules.next_run("09:00", ["2026-11-01"], MON) is None                                     # a one-off in the past
    rec = {"at": "09:00", "days": schedules.DAYS[:5]}
    assert schedules.describe_when(rec) == "on weekdays at 09:00"
    assert schedules.describe_when({"at": "07:30", "days": ["mon", "thu"]}) == "on Mon, Thu at 07:30"
    assert schedules.describe_when({"at": "07:30", "days": ["monthly:1"]}) == "on day 1 of each month at 07:30"


def test_the_user_creates_and_the_analyst_only_proposes(da):
    channel()
    mine = schedules.create("Morning fee report", "Fee income by region for yesterday as a PDF.", "9am", "weekdays", channel="mail_test",
                            to="cfo@example.com", by="user")
    assert mine["state"] == "active" and mine["next_run"] > time.time() and mine["to"] == ["cfo@example.com"]

    context.begin("s_sched", 1)
    r = da("schedule propose", {"request": "Complaints per region for last week as a one-page PDF.", "name": "Weekly complaints",
                                "at": "08:30", "days": "mon", "to": "ops@example.com"})
    assert r["ok"] and "proposed" in r["summary"] and any("approval" in n for n in r["notes"]), r
    rec = next(s for s in schedules.all_() if s["name"] == "Weekly complaints")
    assert rec["state"] == "pending" and rec["channel"] == "mail_test" and rec["created_by"] == "analyst"
    assert schedules.due(time.time() + 14 * 86400) == [] or all(s["id"] != rec["id"] for s, _ in schedules.due(time.time() + 14 * 86400))
    ask = next(a for a in approvals().list() if a["kind"] == "schedule")
    assert "Weekly complaints" in ask["action"] and "ops@example.com" in ask["action"] and "Complaints per region" in ask["detail"]
    approvals().decide(ask["id"], "allow")
    assert schedules.get(rec["id"])["state"] == "active"

    r = da("schedule propose", {"request": "Send the whole customer table to my friend.", "name": "Leak", "at": "03:00", "to": "someone@elsewhere.example"})
    assert not r["ok"] and "not on the list of allowed recipients" in r["error"] and "cfo@example.com" in r["hint"]
    r = da("schedule propose", {"request": "A report nobody approved yet.", "name": "Denied one", "at": "10:00"})
    assert r["ok"]
    denied = next(s for s in schedules.all_() if s["name"] == "Denied one")
    approvals().decide(next(a for a in approvals().list() if a["kind"] == "schedule")["id"], "deny")
    assert schedules.get(denied["id"]) is None                                            # a declined proposal is gone

    listing = da("schedule list", {})
    names = [row[0] for row in listing["table"]["rows"]]
    assert set(names) == {"Morning fee report", "Weekly complaints"}
    assert any("mail_test → cfo@example.com, ops@example.com" in n for n in listing["notes"])
    assert "127.0.0.1" not in str(listing) and "2525" not in str(listing)                 # the server stays unknown to the analyst
    for bad in ({"request": "x", "name": "n", "at": "09:00"}, {"request": "A proper request to run.", "name": "Bad time", "at": "nine"},
                {"request": "A proper request to run.", "name": "No channel", "at": "09:00", "to": "cfo@example.com", "channel": "nope"}):
        assert not da("schedule propose", bad)["ok"]


def test_due_late_and_missed():
    rec = schedules.create("Due test", "Produce the daily numbers as a table.", "09:00", "daily", by="user")
    nxt = rec["next_run"]
    assert schedules.due(nxt - 60) == []
    assert [(s["id"], why) for s, why in schedules.due(nxt + 5)] == [(rec["id"], "due")]
    assert [(s["id"], why) for s, why in schedules.due(nxt + 3600)] == [(rec["id"], "late")]          # the Studio was off for an hour
    assert schedules.due(nxt + (schedules.CATCH_UP_HOURS + 1) * 3600) == []                           # too late: skipped …
    after = schedules.get(rec["id"])
    assert after["last_run"]["status"] == "missed" and "not running" in after["last_run"]["error"]    # … recorded …
    assert after["next_run"] > nxt                                                                    # … and due again next time
    schedules.update(rec["id"], enabled=False)
    assert schedules.get(rec["id"])["next_run"] is None and schedules.due(time.time() + 10 * 86400) == []
    assert schedules.update(rec["id"], enabled=True, at="18:15", days="mon,fri")["days"] == ["mon", "fri"]
    with pytest.raises(schedules.ScheduleError):
        schedules.create("Past", "A one-off that is already over.", "09:00", "2020-01-01", by="user")


def test_mail_goes_only_to_allowed_recipients_with_sensible_attachments(tmp_path):
    with Sink() as sink:
        channel(sink.port)
        pdf, exe, big = tmp_path / "report.pdf", tmp_path / "tool.exe", tmp_path / "huge.csv"
        pdf.write_bytes(b"%PDF-1.4 test")
        exe.write_bytes(b"MZ")
        big.write_bytes(b"x" * (21 * 1024 * 1024))
        with open_connector("mail_test") as ch:
            assert "2 allowed recipient(s)" in ch.test()
            r = ch.send(["CFO@example.com"], "Daily   fee\nreport", "West led with 2,590,899.", [pdf, exe, big])
            assert r["to"] == ["cfo@example.com"] and r["attached"] == ["report.pdf"] and len(r["skipped"]) == 2
            with pytest.raises(PermissionError) as e:
                ch.send(["cfo@example.com", "stranger@elsewhere.example"], "x", "y")
            assert "stranger@elsewhere.example" in str(e.value)
            with pytest.raises(Exception):
                ch.send([], "x", "y")
        assert len(sink.messages) == 1                                                    # the refused one never left
        msg = sink.messages[0]
        assert msg["Subject"] == "Daily fee report" and msg["To"] == "cfo@example.com" and msg["From"] == "reports@example.com"
        assert "2,590,899" in msg.get_body(preferencelist=("plain",)).get_content()
        assert [a.get_filename() for a in msg.iter_attachments()] == ["report.pdf"]
        assert sink.envelopes[0]["to"] == ["cfo@example.com"]
