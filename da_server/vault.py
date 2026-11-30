"""The connection vault.

What is protected, and how
--------------------------
* Each secret field of a connection (password, token, key) is encrypted with AES-256-GCM under a random master
  key. The additional authenticated data binds a ciphertext to its connection and field, so a ciphertext copied to
  another slot does not decrypt.
* The master key is wrapped with Windows DPAPI for the current user (CryptProtectData), so the vault files are
  useless on another machine or under another Windows account.
* Non-secret parameters (host, port, database, user) are stored in plain text: the Studio shows them to the user.

What encryption does not do
---------------------------
DPAPI data can be decrypted by any process running as this Windows user. Encryption protects the vault at rest;
it is the sandbox that keeps the agent away from it: the agent runs in an offline container that cannot see this
folder or call DPAPI, and the only API it can reach has no call that returns a secret. See ledger/DECISIONS.md D-006.
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
RESERVED = {"cache", "files", "store", "main", "memory", "temp", "system", "information_schema", "pg_catalog"}
_ENTROPY = b"localda-vault-v1"


class VaultError(Exception):
    pass


def _dpapi_protect(data: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptProtectData(data, "Local DA vault key", _ENTROPY, None, None, 0)


def _dpapi_unprotect(blob: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptUnprotectData(blob, _ENTROPY, None, None, 0)[1]


class Vault:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder or config.STATE / "vault")
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._key: bytes | None = None

    # ------------------------------------------------------------------ key
    def _master_key(self) -> bytes:
        with self._lock:
            if self._key is None:
                path = self.folder / "master.key"
                if path.exists():
                    try:
                        self._key = _dpapi_unprotect(path.read_bytes())
                    except Exception as e:  # pywintypes.error: wrong user or machine
                        raise VaultError("the vault key cannot be unwrapped: it was created by another Windows "
                                         "user or on another machine") from e
                else:
                    self._key = AESGCM.generate_key(256)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_bytes(_dpapi_protect(self._key))
                    tmp.replace(path)
            return self._key

    def _encrypt(self, name: str, field: str, value: str) -> dict:
        nonce = os.urandom(12)
        ct = AESGCM(self._master_key()).encrypt(nonce, value.encode("utf-8"), f"{name}:{field}".encode())
        return {"n": base64.b64encode(nonce).decode(), "c": base64.b64encode(ct).decode()}

    def _decrypt(self, name: str, field: str, blob: dict) -> str:
        try:
            return AESGCM(self._master_key()).decrypt(
                base64.b64decode(blob["n"]), base64.b64decode(blob["c"]), f"{name}:{field}".encode()).decode("utf-8")
        except Exception as e:
            raise VaultError(f"secret '{field}' of connection '{name}' cannot be decrypted") from e

    # ------------------------------------------------------------------ storage
    def _load(self) -> dict:
        path = self.folder / "connections.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, data: dict) -> None:
        tmp = self.folder / "connections.json.tmp"
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.folder / "connections.json")

    @staticmethod
    def _public(name: str, rec: dict) -> dict:
        return {"name": name, "type": rec["type"], "mode": rec.get("mode", "read"), "params": rec.get("params", {}),
                "secrets_set": sorted(rec.get("secrets", {})), "created_at": rec.get("created_at"),
                "updated_at": rec.get("updated_at"), "last_test": rec.get("last_test")}

    # ------------------------------------------------------------------ public API (no secrets leave here)
    def list(self) -> list[dict]:
        with self._lock:
            return [self._public(n, r) for n, r in sorted(self._load().items())]

    def get(self, name: str) -> dict:
        with self._lock:
            data = self._load()
            if name not in data:
                raise KeyError(name)
            return self._public(name, data[name])

    def exists(self, name: str) -> bool:
        with self._lock:
            return name in self._load()

    def put(self, name: str, type_: str, params: dict, secrets: dict | None = None, mode: str = "read",
            create: bool = True) -> dict:
        """Create or update. On update, secrets that are not supplied (or supplied empty) keep their stored value."""
        if not NAME_RE.match(name or ""):
            raise VaultError("name must be 2-41 characters: lowercase letters, digits and underscores, starting "
                             "with a letter (it becomes the schema name in SQL)")
        if name in RESERVED:
            raise VaultError(f"'{name}' is a reserved name")
        if mode not in ("read", "write"):
            raise VaultError("mode must be 'read' or 'write'")
        with self._lock:
            data = self._load()
            if name in data and create:
                raise VaultError(f"a connection named '{name}' already exists")
            if name not in data and not create:
                raise KeyError(name)
            now = time.time()
            old = data.get(name, {})
            enc = dict(old.get("secrets", {})) if old.get("type") == type_ else {}
            for field, value in (secrets or {}).items():
                if value is None or value == "":
                    continue
                enc[field] = self._encrypt(name, field, str(value))
            data[name] = {"type": type_, "mode": mode, "params": dict(params or {}), "secrets": enc,
                          "created_at": old.get("created_at", now), "updated_at": now,
                          "last_test": None if old.get("type") != type_ else old.get("last_test")}
            self._save(data)
            return self._public(name, data[name])

    def delete(self, name: str) -> None:
        with self._lock:
            data = self._load()
            if name not in data:
                raise KeyError(name)
            del data[name]
            self._save(data)

    def record_test(self, name: str, result: dict) -> None:
        with self._lock:
            data = self._load()
            if name in data:
                data[name]["last_test"] = result
                self._save(data)

    # ------------------------------------------------------------------ trusted, in-process use only
    def resolve(self, name: str) -> dict:
        """The full connection with decrypted secrets. For connectors only: the result must never be serialised,
        logged or returned through an API."""
        with self._lock:
            data = self._load()
            if name not in data:
                raise KeyError(name)
            rec = data[name]
            return {"name": name, "type": rec["type"], "mode": rec.get("mode", "read"),
                    "params": dict(rec.get("params", {})),
                    "secrets": {f: self._decrypt(name, f, b) for f, b in rec.get("secrets", {}).items()}}

    def secret_values(self) -> set[str]:
        """Every stored secret value, for scrubbing output. Trusted, in-process use only."""
        out: set[str] = set()
        with self._lock:
            for name, rec in self._load().items():
                for f, b in rec.get("secrets", {}).items():
                    try:
                        out.add(self._decrypt(name, f, b))
                    except VaultError:
                        continue
        return out


_vault: Vault | None = None


def vault() -> Vault:
    global _vault
    if _vault is None:
        _vault = Vault()
    return _vault
