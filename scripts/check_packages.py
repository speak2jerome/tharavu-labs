"""What is in the built packages (dist/*.whl, dist/*.tar.gz), and what must never be. Run by CI after `uv build`, and by
hand before a release:

    python scripts/check_packages.py

It fails when something the program needs at run time is missing from the wheel, when the wheel or the source archive
carries what belongs to one installation (state, a workspace, the ledger, evidence of test runs), or when a file looks
like it holds a secret (a key file, an .env, a private key, or text shaped like a provider's key).
"""
from __future__ import annotations

import re
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NEEDED = ("da_server/_assets/studio/index.html", "da_server/_assets/studio/favicon.png", "da_server/_assets/docker/agent/Dockerfile", "da_client/da.py",
          "da_server/llmdyno_helper.py", "da_server/thinking.py", "tharavu_labs/cli.py", "tharavu_labs/sdk.py", "tharavu_labs/client.py")
NOT_IN_WHEEL = ("state/", "workspace/", "ledger/", "tests/", "docs/", "Keys/", "keys/", "sandbox_home/", "scripts/", "ui/", "js/")
NOT_ANYWHERE = ("/ledger/", "/state/", "/workspace/", "/sandbox_home/", "/Keys/", "/keys/", "/docs/evidence/", "/node_modules/", "/.venv/")
SECRET_NAMES = re.compile(r"(\.env(\..*)?|\.pem|\.pfx|\.p12|\.key|id_rsa|credentials\.json|.*key\.ini)$", re.I)
# text shaped like a real key. Test fixtures use obviously made-up ones (sk-test-…, sk-ant-test…), which are allowed.
SECRET_TEXT = re.compile(rb"(sk-ant-(?!api03-abcdef|test)[A-Za-z0-9_\-]{40,}|sk-(?!test|ant-|proj-test)[A-Za-z0-9]{40,}|sk-proj-(?!test)[A-Za-z0-9_\-]{40,}"
                         rb"|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----)")


def members(path: Path) -> dict[str, bytes]:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as z:
            return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    with tarfile.open(path) as t:
        return {m.name: (t.extractfile(m).read() if m.isfile() else b"") for m in t.getmembers() if m.isfile()}


def main() -> int:
    dist = ROOT / "dist"
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    problems: list[str] = []
    if len(wheels) != 1 or len(sdists) != 1:
        print(f"expected one wheel and one source archive in dist/, found {len(wheels)} and {len(sdists)}: run `uv build` in a clean dist/")
        return 1
    for path in (wheels[0], sdists[0]):
        files = members(path)
        names = list(files)
        inner = [n.split("/", 1)[1] if path.suffix != ".whl" and "/" in n else n for n in names]        # the archive has one top folder
        print(f"{path.name}: {len(names)} files, {path.stat().st_size / 1e6:.2f} MB")
        if path.suffix == ".whl":
            problems += [f"{path.name}: missing {n}" for n in NEEDED if n not in names]
            problems += [f"{path.name}: carries {n}" for n in names if n.startswith(NOT_IN_WHEEL)]
            meta = next((files[n].decode("utf-8", "replace") for n in names if n.endswith(".dist-info/METADATA")), "")
            body = meta.split("\n\n", 1)[1] if "\n\n" in meta else ""
            left = re.findall(r"\]\((?!https?://|#|mailto:)[^)]+\)", body)
            if left:
                problems.append(f"{path.name}: the text shown on PyPI has links that lead nowhere there: {left[:4]}")
            if not re.search(r"^License-Expression: MIT$", meta, re.M):
                problems.append(f"{path.name}: the licence is not declared as MIT")
        for n, i in zip(names, inner):
            slashed = "/" + i
            if any(bad in slashed for bad in NOT_ANYWHERE):
                problems.append(f"{path.name}: carries {i} (it belongs to one installation, not to the package)")
            if SECRET_NAMES.search(i.rsplit("/", 1)[-1]):
                problems.append(f"{path.name}: {i} is named like a file that holds a secret")
            hit = SECRET_TEXT.search(files[n])
            if hit:
                problems.append(f"{path.name}: {i} holds text shaped like a key ({hit.group(0)[:10].decode('ascii', 'replace')}…)")
    for p in problems:
        print("  PROBLEM:", p)
    print("packages: " + ("ok" if not problems else f"{len(problems)} problem(s)"))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
