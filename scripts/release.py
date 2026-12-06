"""Versions and releases. One version number, written in five places, kept the same by this script.

    python scripts/release.py show                    the version, and where it is written
    python scripts/release.py check [--tag v1.2.3]    do all places agree, is it a valid version, has the changelog its section
    python scripts/release.py sync                    one place has drifted: write the version into all of them again
    python scripts/release.py bump patch|minor|major|rc|release|<version>     write the next version everywhere
    python scripts/release.py notes [<version>]       that version's section of CHANGELOG.md (the text of the GitHub release)
    python scripts/release.py tag [--push]            date the changelog section, point the READMEs' version badges at the
                                                      version, commit, tag v<version> (and push: that publishes)

The rules (docs/releasing.md says them at length):

* Semantic versioning: MAJOR.MINOR.PATCH. While MAJOR is 0, a MINOR may break things and says so in the changelog.
* A release candidate is MAJOR.MINOR.PATCH-rc.N. Python writes it MAJOR.MINOR.PATCHrcN (PEP 440); this script writes
  each place in its own spelling.
* The Python package and the npm package always carry the same version and are released together.
* A release is a git tag v<version> on main. Pushing the tag is what publishes (.github/workflows/release.yml).
* CHANGELOG.md has one section per version, newest first; the one being worked on is "<version> — unreleased".

It only reads and writes files of this repository and runs git; nothing here talks to PyPI or npm.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "da_server" / "__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"
README = ROOT / "README.md"
PACKAGES = [ROOT / "js" / "package.json", ROOT / "ui" / "package.json"]
LOCKS = [ROOT / "js" / "package-lock.json", ROOT / "ui" / "package-lock.json"]

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-rc\.([1-9]\d*))?$")
SECTION = re.compile(r"^## (\d+\.\d+\.\d+(?:-rc\.\d+)?) — (unreleased|\d{4}-\d{2}-\d{2})\s*$", re.M)
# The READMEs' version badges (release, PyPI, npm) name the released version in their address. A badge that looks the
# version up is kept by shields.io's and GitHub's caches for up to six hours: after 0.5.0 was out it still said
# v0.4.0, and purging GitHub's copy only fetched the stale one again (npm's said 0.6.1 for a while after 0.6.3). An
# address per version has nothing stale to serve. `tag` writes them, in README.md and in js/README.md (npm's page).
BADGE = re.compile(r"(img\.shields\.io/badge/(?:PyPI|npm|release)-)v\d+\.\d+\.\d+(?:--rc\.\d+)?(-[0-9a-f]{6})")


class Problem(Exception):
    pass


# ---------------------------------------------------------------------------------------------- one version, two spellings
def parse(v: str) -> tuple[int, int, int, int | None]:
    m = SEMVER.match(v.strip().removeprefix("v"))
    if not m:
        raise Problem(f"'{v}' is not a version this project uses: MAJOR.MINOR.PATCH, or MAJOR.MINOR.PATCH-rc.N for a release candidate")
    return int(m[1]), int(m[2]), int(m[3]), int(m[4]) if m[4] else None


def semver(t: tuple) -> str:
    """As npm, git tags and the changelog write it: 1.2.3 or 1.2.3-rc.1"""
    return f"{t[0]}.{t[1]}.{t[2]}" + (f"-rc.{t[3]}" if t[3] else "")


def pep440(t: tuple) -> str:
    """As Python writes it: 1.2.3 or 1.2.3rc1"""
    return f"{t[0]}.{t[1]}.{t[2]}" + (f"rc{t[3]}" if t[3] else "")


def from_pep440(v: str) -> tuple:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:rc(\d+))?$", v.strip())
    if not m:
        raise Problem(f"da_server/__init__.py has __version__ = \"{v}\", which is not MAJOR.MINOR.PATCH or MAJOR.MINOR.PATCHrcN")
    return int(m[1]), int(m[2]), int(m[3]), int(m[4]) if m[4] else None


def next_version(cur: tuple, how: str) -> tuple:
    major, minor, patch, rc = cur
    if how == "major":
        return major + 1, 0, 0, None
    if how == "minor":
        return major, minor + 1, 0, None
    if how == "patch":
        return (major, minor, patch, None) if rc else (major, minor, patch + 1, None)        # 1.2.3-rc.2 → 1.2.3
    if how == "rc":
        return (major, minor, patch, rc + 1) if rc else (major, minor, patch + 1, 1)          # 1.2.3 → 1.2.4-rc.1 → 1.2.4-rc.2
    if how == "release":
        if not rc:
            raise Problem(f"{semver(cur)} is not a release candidate: there is nothing to make final")
        return major, minor, patch, None
    new = parse(how)
    if order(new) <= order(cur):
        raise Problem(f"{semver(new)} is not after {semver(cur)}")
    return new


def order(t: tuple) -> tuple:
    return t[0], t[1], t[2], t[3] if t[3] else 10 ** 6                                        # a candidate comes before its release


# ---------------------------------------------------------------------------------------------- where it is written
def read_all() -> dict[str, str]:
    """Each place and the version it carries, in the spelling of that place."""
    m = re.search(r'^__version__ = "([^"]+)"', INIT.read_text(encoding="utf-8"), re.M)
    if not m:
        raise Problem("da_server/__init__.py has no __version__")
    out = {"da_server/__init__.py": m[1]}
    for p in PACKAGES:
        out[str(p.relative_to(ROOT)).replace("\\", "/")] = json.loads(p.read_text(encoding="utf-8"))["version"]
    for p in LOCKS:
        if p.exists():
            lock = json.loads(p.read_text(encoding="utf-8"))
            out[str(p.relative_to(ROOT)).replace("\\", "/")] = lock.get("version", "")
            root = (lock.get("packages") or {}).get("") or {}
            if root.get("version") not in (None, lock.get("version")):
                out[str(p.relative_to(ROOT)).replace("\\", "/") + " (packages)"] = root["version"]
    return out


def current() -> tuple:
    return from_pep440(read_all()["da_server/__init__.py"])


def sections() -> list[tuple[str, str, str]]:
    """(version, 'unreleased' or the date, the section's text) for every version in the changelog, newest first."""
    text = CHANGELOG.read_text(encoding="utf-8")
    hits = list(SECTION.finditer(text))
    out = []
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else (text.find("\n## ", m.end()) if text.find("\n## ", m.end()) != -1 else len(text))
        out.append((m[1], m[2], text[m.end():end].strip()))
    return out


def says_something(section: str) -> bool:
    """Is there anything in a changelog section besides headings and the template's empty bullets?"""
    return any(ln.strip() and not ln.lstrip().startswith("#") and ln.strip() not in ("-", "*") for ln in section.splitlines())


def check(tag: str | None = None, quiet: bool = False) -> tuple:
    places = read_all()
    cur = from_pep440(places["da_server/__init__.py"])
    want = {k: (pep440(cur) if k.startswith("da_server") else semver(cur)) for k in places}
    wrong = [f"{k} says {v}, expected {want[k]}" for k, v in places.items() if v != want[k]]
    if wrong:
        raise Problem("the version is not the same everywhere:\n  " + "\n  ".join(wrong) + "\n  (python scripts/release.py bump <version> writes them all)")
    secs = sections()
    mine = next((s for s in secs if s[0] == semver(cur)), None)
    if mine is None:
        raise Problem(f"CHANGELOG.md has no section '## {semver(cur)} — unreleased'")
    if secs and secs[0][0] != semver(cur):
        raise Problem(f"CHANGELOG.md: the newest section is {secs[0][0]}, but the version is {semver(cur)}")
    if tag is not None:
        if parse(tag) != cur:
            raise Problem(f"the tag {tag} is not the version in the files ({semver(cur)})")
        if mine[1] == "unreleased":
            raise Problem(f"CHANGELOG.md still says '{semver(cur)} — unreleased': python scripts/release.py tag dates it")
        if not says_something(mine[2]):
            raise Problem(f"CHANGELOG.md: the section for {semver(cur)} has nothing in it yet")
        for where, said in badges_say():
            if said != badge(cur):
                raise Problem(f"{where}'s version badge says {said}, expected {badge(cur)}: python scripts/release.py tag writes it")
    if not quiet:
        print(f"{semver(cur)}" + (f" (Python: {pep440(cur)})" if cur[3] else "") + f": the same in {len(places)} places; changelog section "
              + ("not yet released" if mine[1] == "unreleased" else f"dated {mine[1]}"))
    return cur


# ---------------------------------------------------------------------------------------------- writing
def write_all(new: tuple) -> None:
    t = INIT.read_text(encoding="utf-8")
    INIT.write_text(re.sub(r'^__version__ = "[^"]+"', f'__version__ = "{pep440(new)}"', t, count=1, flags=re.M), encoding="utf-8")
    for p in PACKAGES + [p for p in LOCKS if p.exists()]:
        raw = p.read_text(encoding="utf-8")
        data = json.loads(raw)
        old = data["version"]
        # the first "version" of the file, and in a lock file the root package's: replaced in the text, so the rest of
        # the file (its order, its indentation) stays as npm wrote it
        n = 2 if p in LOCKS and ((data.get("packages") or {}).get("") or {}).get("version") == old else 1
        p.write_text(raw.replace(f'"version": "{old}"', f'"version": "{semver(new)}"', n), encoding="utf-8", newline="\n")


def badge(t: tuple) -> str:
    """The version as the README's static badge writes it: v1.2.3, v1.2.3--rc.1 (shields.io reads "--" as one "-")."""
    return "v" + semver(t).replace("-", "--")


def readmes() -> list[Path]:
    """The READMEs with version badges: the repository's (GitHub, PyPI) and the npm package's."""
    return [p for p in (README, ROOT / "js" / "README.md") if p.exists()]


def badges_say() -> list[tuple[str, str]]:
    """(file, version) for every version badge in the READMEs."""
    return [(p.relative_to(ROOT).as_posix(), m[0][len(m[1]):-len(m[2])])
            for p in readmes() for m in BADGE.finditer(p.read_text(encoding="utf-8"))]


def write_badge(t: tuple) -> list[str]:
    """Point every version badge at version t. The files that changed, relative to the repository."""
    changed = []
    for p in readmes():
        raw = p.read_bytes()
        text = raw.decode("utf-8")
        new = BADGE.sub(lambda m: m[1] + badge(t) + m[2], text)
        if new != text:
            p.write_bytes(new.encode("utf-8"))           # bytes: the file's own line endings stay
            changed.append(p.relative_to(ROOT).as_posix())
    return changed


def bump(how: str) -> tuple:
    cur = current()
    new = next_version(cur, how)
    text = CHANGELOG.read_text(encoding="utf-8")
    secs = sections()
    mine = next((s for s in secs if s[0] == semver(cur)), None)
    if mine and mine[1] == "unreleased":
        # still the same piece of work under a new number (0.5.0-rc.1 → 0.5.0, or the number was wrong): rename the section
        text = text.replace(f"## {semver(cur)} — unreleased", f"## {semver(new)} — unreleased", 1)
    else:
        first = SECTION.search(text)
        at = first.start() if first else len(text)
        text = text[:at] + f"## {semver(new)} — unreleased\n\n### New\n- \n\n### Changed\n- \n\n### Fixed\n- \n\n" + text[at:]
    write_all(new)
    CHANGELOG.write_text(text, encoding="utf-8")
    print(f"{semver(cur)} → {semver(new)}" + (f" (Python: {pep440(new)})" if new[3] else ""))
    print("Written to: " + ", ".join(read_all()) + ", CHANGELOG.md")
    print("Next: fill in the changelog section, commit, then: python scripts/release.py tag --push")
    return new


def notes(version: str | None) -> str:
    want = semver(parse(version)) if version else semver(current())
    hit = next((s for s in sections() if s[0] == want), None)
    if hit is None:
        raise Problem(f"CHANGELOG.md has no section for {want}")
    return hit[2]


def git(*args: str, check_: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8")
    if check_ and r.returncode != 0:
        raise Problem(f"git {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def tag(push: bool, allow_branch: str | None = None) -> None:
    cur = check(quiet=True)
    name = f"v{semver(cur)}"
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != (allow_branch or "main"):
        raise Problem(f"releases are tagged on main; this is {branch}")
    if git("status", "--porcelain"):
        raise Problem("there are changes that are not committed: commit or put them away first")
    if git("tag", "--list", name):
        raise Problem(f"the tag {name} exists already: a released version is never changed; bump to the next one")
    if not says_something(notes(None)):
        raise Problem(f"CHANGELOG.md: the section for {semver(cur)} has nothing in it yet: say what changed before releasing it")
    text = CHANGELOG.read_text(encoding="utf-8")
    today = dt.date.today().isoformat()
    changed = []
    if f"## {semver(cur)} — unreleased" in text:
        CHANGELOG.write_text(text.replace(f"## {semver(cur)} — unreleased", f"## {semver(cur)} — {today}", 1), encoding="utf-8")
        changed.append("CHANGELOG.md")
    changed += write_badge(cur)
    if changed:
        git("add", *changed)
        git("commit", "-m", f"Release {semver(cur)}")
    git("tag", "-a", name, "-m", f"Tharavu Labs {semver(cur)}\n\n{notes(None)}")
    print(f"Tagged {name}.")
    if push:
        git("push", "origin", branch)
        git("push", "origin", name)
        print(f"Pushed {branch} and {name}: the Release workflow now builds, tests and publishes it.")
    else:
        print(f"Nothing is published yet. To publish: git push origin {branch} && git push origin {name}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):    # a Windows console's code page has no "→" (bump wrote, then crashed)
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Versions and releases of Tharavu Labs.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("show", help="the version, and where it is written")
    sub.add_parser("sync", help="write the version of da_server/__init__.py into every other place (when one has drifted)")
    c = sub.add_parser("check", help="do all places agree; has the changelog its section")
    c.add_argument("--tag", help="also: this tag must be this version, and the changelog section must be dated")
    b = sub.add_parser("bump", help="write the next version everywhere")
    b.add_argument("how", help="patch, minor, major, rc (the next release candidate), release (a candidate made final), or a version")
    n = sub.add_parser("notes", help="a version's section of the changelog")
    n.add_argument("version", nargs="?")
    t = sub.add_parser("tag", help="date the changelog, commit, tag v<version>")
    t.add_argument("--push", action="store_true", help="push the branch and the tag (this is what publishes)")
    t.add_argument("--branch", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            check(a.tag)
        elif a.cmd == "bump":
            bump(a.how)
        elif a.cmd == "sync":
            write_all(current())
            check()
        elif a.cmd == "notes":
            print(notes(a.version))
        elif a.cmd == "tag":
            tag(a.push, a.branch)
        else:
            cur = current()
            print(semver(cur) + (f"  (Python: {pep440(cur)})" if cur[3] else ""))
            for place, v in read_all().items():
                print(f"  {v:<12} {place}")
    except Problem as e:
        print(f"release: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
