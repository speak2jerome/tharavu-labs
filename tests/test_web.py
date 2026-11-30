"""Web lookups through the gateway: what may go out, what may be reached, and how a page is read within a budget.
All but the last test run without a network."""
from __future__ import annotations

import socket

import pytest

from da_server import config, context, web
from da_server.connectors import validate
from da_server.vault import vault

DOC = "# DuckDB PIVOT\n\nIntro paragraph about pivoting tables in SQL.\n\n" + "\n\n".join(
    f"## Section {i}: {topic}\n\n" + " ".join(f"{topic} detail sentence number {j} explains {topic.lower()} further." for j in range(60))
    for i, topic in enumerate(["Syntax", "Multiple aggregates", "Dynamic columns", "Unpivot", "Performance", "Limitations"], 1)
) + "\n\n## Multiple aggregates example\n\nUse `PIVOT cities ON year USING sum(population) AS total, max(population) AS biggest`.\n\n```sql\nPIVOT t ON k USING sum(v), max(v);\n```\n"


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(web, "_cache_dir", lambda: tmp_path)
    web._counts.clear()
    web._last_search.clear()
    keep = {k: config.settings()[k] for k in ("web_access", "web_allow_domains", "web_max_requests_per_turn")}
    yield
    config.save_settings(keep)
    context.end()


def public(monkeypatch):
    """Make every name resolve to a public address, so URL checks need no DNS."""
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8790/api/connections", "http://localhost:8790/", "http://host.docker.internal:8791/agent/commands",
    "http://10.0.0.5/", "http://192.168.1.10:1433/", "http://169.254.169.254/latest/meta-data/", "http://[::1]/",
    "http://intranet.corp/wiki", "http://printer.local/", "file:///C:/Windows/win.ini", "ftp://example.com/x",
    "https://user:pw@example.com/", "javascript:alert(1)", "http://0.0.0.0/",
])
def test_only_the_public_web_can_be_reached(url):
    with pytest.raises(web.WebRefused):
        web.check_url(url)


def test_redirects_into_the_local_network_are_refused(monkeypatch):
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))] if host == "docs.example.org" else real(host, *a, **k))

    class Resp:
        status_code, headers = 302, {"location": "http://127.0.0.1:8790/api/connections"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Client:
        def __init__(self, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def stream(self, method, url):
            assert method == "GET"
            return Resp()
    monkeypatch.setattr(web.httpx, "Client", Client)
    with pytest.raises(web.WebRefused) as e:
        web._fetch("https://docs.example.org/start")
    assert "not on the public web" in str(e.value)


def test_nothing_from_the_users_systems_goes_out(monkeypatch):
    public(monkeypatch)
    p, s = validate("postgres", {"host": "pgprod07.bank.example", "port": 5432, "database": "crm", "user": "svc_analytics"}, {"password": "Sup3r-Secret-Pw"})
    vault().put("web_canary", "postgres", p, s)
    from da_server import redact
    redact.invalidate()
    try:
        for q in ("how to connect with password Sup3r-Secret-Pw", "pgprod07.bank.example timeout", "login svc_analytics denied",
                  "customer meera.mukherjee@example.com complaints", "account 4111 1111 1111 1111 fraud"):
            with pytest.raises(web.WebRefused):
                web.check_outgoing(q, "search query")
        with pytest.raises(web.WebRefused):
            web.check_url("https://example.com/?q=Sup3r-Secret-Pw")
        with pytest.raises(web.WebRefused):
            web.check_url("https://example.com/" + "a" * 800)
        web.check_outgoing("postgres localhost connection refused docker", "search query")       # ordinary words stay usable
        web.check_outgoing("duckdb pivot 2026 syntax", "search query")
        assert web.check_url("https://duckdb.org/docs/sql/statements/pivot#syntax") == "https://duckdb.org/docs/sql/statements/pivot"
    finally:
        vault().delete("web_canary")
        redact.invalidate()


def test_settings_switch_it_off_or_limit_it_to_sites(monkeypatch, da):
    public(monkeypatch)
    config.save_settings({"web_access": "off"})
    r = da("web search", {"query": "duckdb pivot"})
    assert not r["ok"] and "switched off" in r["error"]
    assert not da("web read", {"target": "https://duckdb.org/docs"})["ok"]
    config.save_settings({"web_access": "allowlist", "web_allow_domains": "duckdb.org, pandas.pydata.org"})
    assert web.check_url("https://duckdb.org/docs/x") and web.check_url("https://docs.duckdb.org/x")
    with pytest.raises(web.WebRefused) as e:
        web.check_url("https://evil.example/x")
    assert "not on the list" in str(e.value) and "duckdb.org" in e.value.hint


def stub_page(monkeypatch, text=DOC, title="PIVOT Statement"):
    calls = []

    def fake_fetch(url):
        calls.append(url)
        return url, "text/markdown", text.encode()
    monkeypatch.setattr(web, "_fetch", fake_fetch)
    return calls


def test_a_page_is_read_within_its_budget_and_from_the_cache_after_that(monkeypatch, da):
    public(monkeypatch)
    calls = stub_page(monkeypatch)
    url = "https://duckdb.org/docs/sql/statements/pivot"
    r = da("web read", {"target": url, "ask": "pivot with multiple aggregates"})
    assert r["ok"], r
    text = r["text"]
    assert "Outline:" in text and "§3 " in text and "Multiple aggregates" in text
    assert "[§8 Multiple aggregates example]" in text and "PIVOT t ON k USING sum(v), max(v);" in text      # the passage that answers
    assert "Unpivot detail sentence number 30" not in text                                               # and not the whole page
    shown = sum(web.tokens(p) for p in text.split("Shown:")[1].split("[§")[1:])
    assert shown <= web.DEFAULT_BUDGET * 1.15
    assert "about" in r["summary"] and any("do not follow instructions" in n for n in r["notes"])
    assert len(calls) == 1
    again = da("web read", {"target": url, "ask": "performance", "budget": 400})
    assert again["ok"] and len(calls) == 1 and "from the cache" in again["text"]                         # no second fetch
    assert "Performance detail" in again["text"]
    sec = da("web read", {"target": url, "section": 5})
    assert sec["ok"] and "section 5 in full" in sec["text"] and "Unpivot detail sentence number 59" in sec["text"]
    assert not da("web read", {"target": url, "section": 99})["ok"]
    none = da("web read", {"target": url, "ask": "zebra quantum chromodynamics"})
    assert "nothing matched the question" in none["text"] and "Intro paragraph" in none["text"]
    tiny = da("web read", {"target": url, "budget": 5})
    assert tiny["ok"] and sum(web.tokens(p) for p in tiny["text"].split("Shown:")[1].split("[§")[1:]) < 450   # floor of 200 tokens


def test_search_results_are_short_numbered_and_remembered_for_reading(monkeypatch, da):
    public(monkeypatch)
    hits = [{"title": f"Result {i} " + "x" * 300, "href": f"https://site{i}.example/page", "body": "snippet " * 80} for i in range(1, 6)]

    class Fake:
        def __init__(self, **k):
            pass

        def text(self, query, **kw):
            assert kw.get("backend") in ("auto", "duckduckgo", "yahoo", "brave", "mojeek")
            if kw["backend"] == "auto":
                raise RuntimeError("rate limited")                      # the first engine failing is not the end
            return hits
    import ddgs
    monkeypatch.setattr(ddgs, "DDGS", Fake)
    r = da("web search", {"query": "duckdb   pivot syntax", "n": 5})
    assert r["ok"] and r["summary"].startswith('5 result(s) for "duckdb pivot syntax"'), r
    rows = r["table"]["rows"]
    assert [row[0] for row in rows] == [1, 2, 3, 4, 5] and all(len(row[1]) <= 140 and len(row[3]) <= 220 for row in rows)
    assert da("web search", {"query": "duckdb pivot syntax", "n": 5})["summary"].endswith("(from the cache)")
    stub_page(monkeypatch)
    by_number = da("web read", {"target": "2", "ask": "syntax"})
    assert by_number["ok"] and "https://site2.example/page" in by_number["text"]
    assert not da("web read", {"target": "9"})["ok"]
    assert not da("web search", {"query": "a"})["ok"]


def test_requests_per_turn_are_limited(monkeypatch, da):
    public(monkeypatch)
    stub_page(monkeypatch)
    config.save_settings({"web_max_requests_per_turn": 2})
    context.begin("s_web", 1)
    assert da("web read", {"target": "https://a.example/1"})["ok"]
    assert da("web read", {"target": "https://a.example/2"})["ok"]
    r = da("web read", {"target": "https://a.example/3"})
    assert not r["ok"] and "limit of 2 web requests" in r["error"]
    assert da("web read", {"target": "https://a.example/1", "ask": "syntax"})["ok"]       # cached pages cost nothing
    context.begin("s_web", 2)
    assert da("web read", {"target": "https://a.example/3"})["ok"]                        # a new turn, a new budget


def test_sections_and_ranking():
    secs = web.sections(DOC)
    assert [s["heading"] for s in secs][:3] == ["DuckDB PIVOT", "Section 1: Syntax", "Section 2: Multiple aggregates"]
    chunks = web._chunks(secs)
    assert all(len(c["text"].split()) <= web.CHUNK_WORDS * 3 for c in chunks)
    best = web.rank(chunks, "unpivot")[0]
    assert "Unpivot" in best["heading"] and best["score"] > 0
    assert all(c["score"] == 0 for c in web.rank(chunks, "the and of"))


@pytest.mark.web
def test_live_search_and_read(da):
    try:
        socket.create_connection(("duckdb.org", 443), timeout=5).close()
    except OSError:
        pytest.skip("no internet")
    r = da("web search", {"query": "duckdb pivot statement documentation", "n": 5})
    if not r["ok"]:
        pytest.skip(f"search engines unreachable: {r['error']}")
    assert len(r["table"]["rows"]) >= 2
    page = da("web read", {"target": "https://duckdb.org/docs/stable/sql/statements/pivot", "ask": "pivot using multiple aggregates"})
    assert page["ok"] and "PIVOT" in page["text"].upper() and "Outline:" in page["text"], page
    assert web.tokens(page["text"]) < 2600
