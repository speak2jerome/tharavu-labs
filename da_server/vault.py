"""The connection vault.

What is protected, and how
--------------------------
* Each secret field of a connection (password, token, key) is encrypted with AES-256-GCM under a random master
  key. The additional authenticated data binds a ciphertext to its connection and field, so a ciphertext copied to
  another slot does not decrypt.
* The master key is kept by the operating system, for the signed-in user, so the vault files are useless on another
  machine or under another account:

  | System | The key is |
  |---|---|
  | Windows | wrapped with DPAPI (CryptProtectData) in vault/master.key |
  | macOS | in the login Keychain |
  | Linux with a desktop keyring (GNOME Keyring, KWallet) | in the Secret Service keyring |
  | Linux without one (a server, a container) | in vault/master.key, readable by this user only (mode 0600) |

  The last row is weaker and is said so wherever the vault describes itself (`tharavu doctor`, the Studio): the key
  lies next to what it protects, so it guards against a copied database file or backup of the sources, not against
  someone who can read this user's files.
* Non-secret parameters (host, port, database, user) are stored in plain text: the Studio shows them to the user.

What encryption does not do
---------------------------
What the operating system keeps for a user, any process running as that user can ask for. Encryption protects the
vault at rest; it is the sandbox that keeps the agent away from it: the agent runs in an offline container that
cannot see this folder, the keyring or DPAPI, and the only API it can reach has no call that returns a secret.
See ledger/DECISIONS.md D-006.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config, hostos

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
RESERVED = {"cache", "files", "store", "main", "memory", "temp", "system", "information_schema", "pg_catalog"}
# Part of every DPAPI-protected vault key: changing it would make existing vaults unreadable, so it keeps the
# spelling of the name the platform had when the first vault was written.
_ENTROPY = b"localda-vault-v1"


class VaultError(Exception):
    pass


def _dpapi_protect(data: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptProtectData(data, "Tharavu Labs vault key", _ENTROPY, None, None, 0)


def _dpapi_unprotect(blob: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptUnprotectData(blob, _ENTROPY, None, None, 0)[1]


KEYRING_SERVICE = "Tharavu Labs"


def _keyring():
    """The system's keyring, when there is one that really keeps secrets (not a plain-text or a failing backend)."""
    if os.environ.get("THARAVU_VAULT_KEY") == "file":
        return None
    try:
        import keyring
        kr = keyring.get_keyring()
        name = f"{type(kr).__module__}.{type(kr).__name__}".lower()
        if float(getattr(kr, "priority", 0) or 0) <= 0 or any(w in name for w in ("fail", "null", "plaintext")):
            return None
        return keyring
    except Exception:  # noqa: BLE001  (not installed, no session bus)
        return None


def _wrap(key: bytes, folder: Path) -> tuple[bytes, str]:
    """(what to write into master.key, how the key is protected)."""
    if hostos.IS_WIN:
        return _dpapi_protect(key), "dpapi"
    account = "vault-" + hashlib.sha256(str(folder.resolve()).encode("utf-8")).hexdigest()[:16]
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(KEYRING_SERVICE, account, base64.b64encode(key).decode("ascii"))
            if kr.get_password(KEYRING_SERVICE, account):
                return json.dumps({"v": 1, "wrap": "keyring", "service": KEYRING_SERVICE, "account": account}).encode("utf-8"), "keyring"
        except Exception:  # noqa: BLE001  (locked, denied): fall back to the file
            pass
    return json.dumps({"v": 1, "wrap": "file", "key": base64.b64encode(key).decode("ascii")}).encode("utf-8"), "file"


def _unwrap(blob: bytes) -> tuple[bytes, str]:
    if blob[:1] == b"{":
        rec = json.loads(blob.decode("utf-8"))
        if rec.get("wrap") == "file":
            return base64.b64decode(rec["key"]), "file"
        if rec.get("wrap") == "keyring":
            kr = _keyring()
            if kr is None:
                raise VaultError("the vault key is kept in this user's system keyring, which is not available now "
                                 "(is the keyring unlocked, and is this the session of the user who created the vault?)")
            value = kr.get_password(rec["service"], rec["account"])
            if not value:
                raise VaultError("the vault key is not in this user's keyring: the vault was created by another user or on another machine")
            return base64.b64decode(value), "keyring"
        raise VaultError("the vault key file is of a kind this version does not know")
    if not hostos.IS_WIN:
        raise VaultError("this vault was created on Windows (its key is wrapped with DPAPI) and cannot be opened on another system: "
                         "add the connections again here")
    return _dpapi_unprotect(blob), "dpapi"


PROTECTION = {"dpapi": "Windows DPAPI, for this Windows user", "keyring": "the system keyring of this user "
              + ("(macOS Keychain)" if hostos.IS_MAC else "(Secret Service)"),
              "file": "a key file only this user can read (no system keyring was found: weaker, see vault.py)"}


class Vault:
    def __init__(self, folder: Path | None = None):
        self.folder = Path(folder or config.STATE / "vault")
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._key: bytes | None = None
        self.wrap: str | None = None                 # how the master key is protected: dpapi | keyring | file

    # ------------------------------------------------------------------ key
    def _master_key(self) -> bytes:
        with self._lock:
            if self._key is None:
                path = self.folder / "master.key"
                if path.exists():
                    try:
                        self._key, self.wrap = _unwrap(path.read_bytes())
                    except VaultError:
                        raise
                    except Exception as e:  # pywintypes.error: wrong user or machine
                        raise VaultError("the vault key cannot be unwrapped: it was created by another "
                                         "user or on another machine") from e
                else:
                    key = AESGCM.generate_key(256)
                    blob, self.wrap = _wrap(key, self.folder)
                    tmp = path.with_suffix(".tmp")
                    if hostos.IS_WIN:
                        tmp.write_bytes(blob)
                    else:                                   # never readable by anyone else, not even for a moment
                        try:
                            os.chmod(self.folder, 0o700)
                        except OSError:
                            pass
                        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                        with os.fdopen(fd, "wb") as f:
                            f.write(blob)
                    tmp.replace(path)
                    self._key = key
            return self._key

    def protection(self) -> dict:
        """How the vault's key is protected on this computer: {"wrap", "text", "weak"}."""
        self._master_key()
        return {"wrap": self.wrap, "text": PROTECTION.get(self.wrap or "", "unknown"), "weak": self.wrap == "file"}

    def _encrypt(self, name: str, field: str, value: str) -> dict:
        nonce = os.urandom(12)
        ct = AESGCM(self._master_key()).encrypt(nonce, value.encode("utf-8"), f"{name}:{field}".encode())
        return {"n": base64.b64encode(nonce).decode(), "c": base64.b64encode(ct).decode()}

    def _decrypt(self, name: str, field: str, blob: dict) -> str:
        key = self._master_key()                 # says itself why the key cannot be had (another user, a locked keyring)
        try:
            return AESGCM(key).decrypt(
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

    # ------------------------------------------------------------------ single secrets (a model provider's key)
    def _kept(self) -> dict:
        try:
            return json.loads((self.folder / "kept.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def keep(self, name: str, value: str | None) -> None:
        """Keep one named secret that is not a connection's (None or "": forget it), encrypted like the rest."""
        with self._lock:
            data = self._kept()
            if value:
                data[name] = self._encrypt("kept", name, str(value))
            else:
                data.pop(name, None)
            tmp = self.folder / "kept.json.tmp"
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            if not hostos.IS_WIN:
                os.chmod(tmp, 0o600)
            tmp.replace(self.folder / "kept.json")

    def keeps(self, name: str) -> bool:
        with self._lock:
            return name in self._kept()

    def kept(self, name: str) -> str | None:
        """The secret's value. Trusted, in-process use only: never serialised, logged or returned through an API."""
        with self._lock:
            blob = self._kept().get(name)
            return self._decrypt("kept", name, blob) if blob else None

    def kept_names(self, prefix: str = "") -> list[str]:
        with self._lock:
            return sorted(n for n in self._kept() if n.startswith(prefix))

    def secret_values(self) -> set[str]:
        """Every stored secret value, for scrubbing output. Trusted, in-process use only."""
        out: set[str] = set()
        with self._lock:
            for name, blob in self._kept().items():
                try:
                    out.add(self._decrypt("kept", name, blob))
                except VaultError:
                    continue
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
