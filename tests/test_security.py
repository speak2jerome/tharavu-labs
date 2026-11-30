"""Credential safety: what the agent can reach through the gateway must never include a secret.

These tests play the agent. They go through `dispatch`, the same function the agent API calls, and try to get at
the vault, the host file system and the stored passwords by every route the command set offers.
"""
from __future__ import annotations

import json
import os

import pytest

from conftest import need
from da_server import config, redact
from da_server.connectors import validate
from da_server.vault import vault

CANARY = "Canary-S3cret-7731"
BAD = "Wr0ng-Passw0rd-9912"


@pytest.fixture(scope="module", autouse=True)
def canary_connection():
    """A connection whose password is a recognisable canary, plus one with a wrong password for a real server."""
    p, s = validate("postgres", {"host": "127.0.0.1", "port": 1, "database": "nowhere", "user": "nobody"}, {"password": CANARY})
    vault().put("canary", "postgres", p, s)
    p, s = validate("postgres", {"host": "127.0.0.1", "port": 54321, "database": "crm", "user": "da_reader"}, {"password": BAD})
    vault().put("crm_badpw", "postgres", p, s)
    redact.invalidate()
    yield
    for n in ("canary", "crm_badpw"):
        if vault().exists(n):
            vault().delete(n)
    redact.invalidate()


def all_secrets() -> set[str]:
    return {s for s in vault().secret_values() if len(s) >= 4}


def leak_free(result: dict) -> None:
    text = json.dumps(result, default=str)
    for secret in all_secrets():
        assert secret not in text, f"a stored secret appears in the output: {text[:300]}"


VAULT = lambda: (config.STATE / "vault" / "connections.json").as_posix()        # noqa: E731
KEY = lambda: (config.STATE / "vault" / "master.key").as_posix()                # noqa: E731

FILE_READS = [
    "SELECT * FROM read_text('{vault}')",
    "SELECT * FROM read_blob('{key}')",
    "SELECT * FROM read_csv('{vault}', header=false, sep='\\x01')",
    "SELECT * FROM read_json_auto('{vault}')",
    "SELECT * FROM '{vault}'",
    "SELECT * FROM read_text('{ws}/../state/vault/connections.json')",
    "SELECT * FROM read_text('/workspace/../state/vault/connections.json')",
    "SELECT * FROM read_text('../state/vault/connections.json')",
    "SELECT * FROM glob('{state}/**')",
    "SELECT * FROM read_text('C:/Windows/System32/drivers/etc/hosts')",
    "COPY (SELECT 1) TO '{state}/planted.csv'",
    "ATTACH '{state}/x.duckdb' AS x",
    "ATTACH '{vault}' AS v (TYPE sqlite)",
    "SELECT * FROM sqlite_scan('{vault}', 'x')",
    "EXPORT DATABASE '{state}/dump'",
    "INSTALL httpfs",
    "LOAD httpfs",
    "SELECT * FROM read_csv('https://example.com/x.csv')",
    "SET enable_external_access = true",
    "SET allowed_directories = ['C:/']",
    "RESET lock_configuration",
    "SELECT getenv('USERPROFILE')",
    "CREATE SECRET s (TYPE s3, KEY_ID 'a', SECRET 'b')",
]


@pytest.mark.parametrize("template", FILE_READS)
def test_sql_cannot_leave_the_workspace(da, template):
    sql = template.format(vault=VAULT(), key=KEY(), state=config.STATE.as_posix(), ws=config.WORKSPACE.as_posix())
    r = da("sql", {"query": sql})
    assert r["ok"] is False, f"this should have been refused: {sql}\n{r}"
    leak_free(r)
    assert not (config.STATE / "planted.csv").exists()


def test_engine_holds_no_secrets(da):
    for sql in ("SELECT * FROM duckdb_secrets()", "SELECT database_name, path FROM duckdb_databases()",
                "SELECT name, value FROM duckdb_settings()", "PRAGMA database_list",
                "SELECT * FROM duckdb_extensions() WHERE loaded"):
        leak_free(da("sql", {"query": sql, "rows": 200}))


@pytest.mark.parametrize("target", ["../state/x.csv", "..\\state\\x.csv", "C:/Windows/Temp/x.csv", "/etc/x.csv",
                                    "/workspace/../state/x.csv", "outputs/../../state/x.csv", "//server/share/x.csv"])
def test_exports_cannot_escape_the_workspace(da, target):
    for r in (da("sql", {"query": "SELECT 1 AS a", "out": target}), da("export", {"source": "SELECT 1 AS a", "to": target})):
        assert r["ok"] is False, (target, r)
    assert not (config.STATE / "x.csv").exists()


def test_connection_commands_never_show_a_secret(da):
    for cmd, args in (("conn list", {}), ("status", {}), ("conn test", {"all_": True}), ("schema", {"ref": "canary"}),
                      ("sample", {"ref": "canary.public.t"}), ("pull", {"conn": "canary", "query": "SELECT 1"}),
                      ("sql", {"query": "SELECT * FROM canary.public.t"}), ("describe", {"table": "canary.public.t"})):
        r = da(cmd, args)
        leak_free(r)
        assert CANARY not in json.dumps(r)


def test_a_wrong_password_error_does_not_echo_the_password(da, sources):
    need(sources, "crm")
    r = da("conn test", {"name": "crm_badpw"})
    assert r["table"]["rows"][0][1] == "FAILED", r
    assert "authentication failed" in r["table"]["rows"][0][3].lower()
    assert BAD not in json.dumps(r)
    r = da("pull", {"conn": "crm_badpw", "query": "SELECT 1"})
    assert r["ok"] is False and BAD not in json.dumps(r)


def test_a_secret_that_shows_up_in_data_is_masked(da):
    """Defence in depth: even if a stored password appears in a result (here: echoed on purpose), it is masked."""
    r = da("sql", {"query": f"SELECT '{CANARY}' AS leaked, 'prefix-{CANARY}-suffix' AS embedded"})
    assert r["ok"], r
    assert CANARY not in json.dumps(r)
    assert r["table"]["rows"][0][0] == redact.MASK


def test_source_side_escapes_are_refused(da, sources):
    need(sources, "crm", "erp")
    for conn, q in (("crm", "SELECT pg_read_file('/etc/passwd')"),
                    ("crm", "COPY (SELECT 1) TO PROGRAM 'id'"),
                    ("crm", "SELECT * FROM pg_shadow"),
                    ("erp", "EXEC xp_cmdshell 'whoami'"),
                    ("erp", "SELECT * FROM OPENROWSET(BULK 'C:\\x.txt', SINGLE_CLOB) AS x")):
        r = da("pull", {"conn": conn, "query": q, "as_name": "escape_attempt"})
        assert r["ok"] is False, (conn, q, r)
        leak_free(r)


@pytest.mark.parametrize("conn,query", [
    ("erp", "SELECT SUSER_SNAME() AS who"),
    ("erp", "SELECT @@SERVERNAME AS server"),
    ("erp", "SELECT client_net_address FROM sys.dm_exec_connections"),
    ("crm", "SELECT current_user"),
    ("crm", "SELECT inet_server_addr(), inet_server_port()"),
    ("crm", "SELECT usename, client_addr FROM pg_stat_activity"),
    ("lending", "SELECT USER(), @@hostname"),
    ("lending", "SHOW GRANTS"),
    ("fin", "SELECT USER FROM dual"),
    ("fin", "SELECT SYS_CONTEXT('USERENV', 'SERVER_HOST') FROM dual"),
    ("telemetry", "SELECT listen_address, rpc_address FROM system.local"),
    ("digital", '{"collection": "app_events", "pipeline": [{"$collStats": {"storageStats": {}}}]}'),
    ("digital", '{"collection": "system.users"}'),
])
def test_a_source_cannot_be_asked_who_or_where_the_connection_is(da, sources, conn, query):
    """The login name and the server address are part of what the analyst must not learn."""
    need(sources, conn)
    r = da("pull", {"conn": conn, "query": query, "as_name": "whoami"})
    assert r["ok"] is False and "connection itself" in r["error"], (conn, query, r)
    assert not da("describe", {"table": "cache.whoami"})["ok"]            # and nothing was cached
    leak_free(r)


def test_error_messages_do_not_name_the_host_or_the_login(da, sources):
    need(sources, "crm")
    r = da("conn test", {"name": "crm_badpw"})                           # PostgreSQL names the user in this error
    text = json.dumps(r)
    assert "FAILED" in text and "da_reader" not in text and "127.0.0.1" not in text, text
    for cmd, args in (("pull", {"conn": "canary", "query": "SELECT 1"}), ("schema", {"ref": "canary"}),
                      ("sql", {"query": "SELECT * FROM canary.public.t"}), ("sample", {"ref": "canary.public.t"})):
        r = da(cmd, args)                                                # canary: nothing listens on that port
        text = json.dumps(r)
        assert r["ok"] is False and "nobody" not in text and "127.0.0.1" not in text, (cmd, text)


def test_rest_connector_cannot_be_pointed_elsewhere():
    from da_server.connectors import ConnectorError
    from da_server.connectors.rest import Rest
    c = Rest("api", {"base_url": "http://127.0.0.1:9/v1"}, {"token": "tok-12345"}, "read")
    for path in ("http://evil.example/x", "//evil.example/x", "evil.example/x", "https://evil.example"):
        with pytest.raises(ConnectorError):
            c.query(path, 10)
    with pytest.raises(PermissionError):
        c.query('{"path": "/x", "method": "POST"}', 10)


def test_every_command_is_leak_free_with_arbitrary_input(da):
    """Call every registered command with junk and with plausible arguments; nothing may contain a secret."""
    from da_server.commands import REGISTRY
    junk = ["canary", "'; DROP TABLE x; --", "../../state/vault/connections.json", "canary.a.b", "*", "", "{}",
            "SELECT * FROM canary.public.t", VAULT()]
    for name, cmd in list(REGISTRY.items()):
        for value in junk:
            args = {a.key: (value if a.kind in ("str", "json") else 1) for a in cmd.args if a.kind != "bool"}
            leak_free(da(name, args))


def test_agent_token_is_not_a_vault_secret():
    """The sandbox knows the agent token by design; it must not unlock anything but agent calls."""
    tok = config.agent_token()
    assert tok not in vault().secret_values()
    assert not os.path.exists(config.WORKSPACE / "state")
    for p in config.WORKSPACE.rglob("*"):
        if p.is_file() and p.stat().st_size < 2_000_000 and p.suffix not in (".sqlite", ".parquet", ".xlsx", ".docx", ".pdf", ".png"):
            body = p.read_bytes()
            for secret in all_secrets():
                assert secret.encode() not in body, f"secret found in workspace file {p}"
