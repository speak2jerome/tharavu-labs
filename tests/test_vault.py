"""The vault: secrets are encrypted at rest, never returned by the public API, and scrubbed from output."""
from __future__ import annotations

import json

import pytest

from da_server import redact
from da_server.vault import Vault, VaultError

SECRET = "S3cret-p@ss/word+1"


@pytest.fixture()
def v(tmp_path):
    return Vault(tmp_path / "vault")


def test_secret_is_not_stored_in_plain_text(v):
    v.put("erp", "sqlserver", {"host": "db1", "user": "reader"}, {"password": SECRET})
    for f in v.folder.iterdir():
        assert SECRET.encode() not in f.read_bytes(), f"plain-text secret found in {f.name}"
    raw = json.loads((v.folder / "connections.json").read_text())
    assert set(raw["erp"]["secrets"]["password"]) == {"n", "c"}
    assert raw["erp"]["params"] == {"host": "db1", "user": "reader"}


def test_master_key_is_wrapped_not_raw(v):
    v.put("erp", "sqlserver", {}, {"password": SECRET})
    wrapped = (v.folder / "master.key").read_bytes()
    assert v._master_key() not in wrapped              # DPAPI blob, not the 32 raw key bytes
    assert len(wrapped) > 64


def test_public_api_never_returns_secrets(v):
    v.put("erp", "sqlserver", {"host": "db1"}, {"password": SECRET})
    for view in (v.list(), v.get("erp")):
        assert SECRET not in json.dumps(view)
    assert v.get("erp")["secrets_set"] == ["password"]


def test_resolve_round_trips(v):
    v.put("erp", "sqlserver", {"host": "db1"}, {"password": SECRET, "token": "ünï-côde-✓"})
    r = v.resolve("erp")
    assert r["secrets"] == {"password": SECRET, "token": "ünï-côde-✓"}
    assert SECRET in v.secret_values()


def test_new_vault_object_reads_existing_files(v):
    v.put("erp", "sqlserver", {}, {"password": SECRET})
    assert Vault(v.folder).resolve("erp")["secrets"]["password"] == SECRET


def test_ciphertext_is_bound_to_its_slot(v):
    v.put("erp", "sqlserver", {}, {"password": SECRET})
    v.put("crm", "postgres", {}, {"password": "other-secret-value"})
    path = v.folder / "connections.json"
    raw = json.loads(path.read_text())
    raw["crm"]["secrets"]["password"] = raw["erp"]["secrets"]["password"]      # move a ciphertext to another slot
    path.write_text(json.dumps(raw))
    with pytest.raises(VaultError):
        v.resolve("crm")


def test_tampered_ciphertext_is_rejected(v):
    v.put("erp", "sqlserver", {}, {"password": SECRET})
    path = v.folder / "connections.json"
    raw = json.loads(path.read_text())
    c = raw["erp"]["secrets"]["password"]["c"]
    raw["erp"]["secrets"]["password"]["c"] = ("A" if c[0] != "A" else "B") + c[1:]
    path.write_text(json.dumps(raw))
    with pytest.raises(VaultError):
        v.resolve("erp")


def test_update_keeps_secrets_that_are_not_resubmitted(v):
    v.put("erp", "sqlserver", {"host": "a"}, {"password": SECRET})
    v.put("erp", "sqlserver", {"host": "b"}, {"password": ""}, create=False)
    assert v.resolve("erp")["secrets"]["password"] == SECRET
    assert v.get("erp")["params"]["host"] == "b"


def test_changing_type_drops_old_secrets(v):
    v.put("erp", "sqlserver", {}, {"password": SECRET})
    v.put("erp", "postgres", {}, {}, create=False)
    assert v.resolve("erp")["secrets"] == {}


@pytest.mark.parametrize("name", ["", "A", "1abc", "has space", "x" * 50, "cache", "files", "store", "drop;table"])
def test_bad_names_are_rejected(v, name):
    with pytest.raises(VaultError):
        v.put(name, "postgres", {}, {})


def test_duplicate_and_missing(v):
    v.put("erp", "sqlserver", {}, {})
    with pytest.raises(VaultError):
        v.put("erp", "sqlserver", {}, {})
    with pytest.raises(KeyError):
        v.get("nope")
    v.delete("erp")
    assert v.list() == []


def test_scrub_removes_secret_in_all_encodings(monkeypatch, v):
    v.put("erp", "sqlserver", {}, {"password": SECRET})
    monkeypatch.setattr(redact, "vault", lambda: v)
    redact.invalidate()
    text = f"login failed: postgres://reader:{SECRET}@db1 | url=%s | json=%s" % (
        "S3cret-p%40ss%2Fword%2B1", json.dumps(SECRET))
    out = redact.scrub({"error": text, "nested": [{"k": SECRET}], SECRET: 1})
    assert SECRET not in json.dumps(out)
    assert "S3cret-p%40ss" not in json.dumps(out)
    assert redact.MASK in out["error"]
    redact.invalidate()
