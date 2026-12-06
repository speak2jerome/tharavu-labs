"""The versioning tool (scripts/release.py): one version, five places, two spellings."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "scripts" / "release.py").exists():        # the tests copied beside an installed wheel: the tool is the repository's
    pytest.skip("scripts/release.py is part of the repository, not of the installed package", allow_module_level=True)
spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
sys.modules["release"] = release
spec.loader.exec_module(release)


def test_the_repository_carries_one_version_everywhere():
    """What CI runs on every push: the Python package, the npm package, the Studio, both lock files and the changelog agree."""
    cur = release.check(quiet=True)
    assert release.pep440(cur) == __import__("da_server").__version__


def test_versions_are_semantic_with_release_candidates_in_two_spellings():
    p = release.parse
    assert p("1.2.3") == (1, 2, 3, None) and p("v1.2.3-rc.4") == (1, 2, 3, 4)
    assert release.semver(p("1.2.3-rc.4")) == "1.2.3-rc.4" and release.pep440(p("1.2.3-rc.4")) == "1.2.3rc4"       # npm and git; Python
    assert release.from_pep440("1.2.3rc4") == (1, 2, 3, 4) and release.from_pep440("0.4.0") == (0, 4, 0, None)
    for bad in ("1.2", "1.2.3.4", "01.2.3", "1.2.3-beta", "1.2.3-rc.0", "one", ""):
        with pytest.raises(release.Problem):
            p(bad)
    nxt = lambda v, how: release.semver(release.next_version(p(v), how))        # noqa: E731
    assert nxt("0.4.0", "patch") == "0.4.1" and nxt("0.4.0", "minor") == "0.5.0" and nxt("0.4.9", "major") == "1.0.0"
    assert nxt("0.4.0", "rc") == "0.4.1-rc.1" and nxt("0.4.1-rc.1", "rc") == "0.4.1-rc.2"
    assert nxt("0.4.1-rc.2", "release") == "0.4.1" and nxt("0.4.1-rc.2", "patch") == "0.4.1"
    assert nxt("0.4.0", "0.5.0-rc.1") == "0.5.0-rc.1"
    assert release.badge(p("0.5.0")) == "v0.5.0" and release.badge(p("0.6.0-rc.1")) == "v0.6.0--rc.1"   # shields.io: "--" is one "-"
    for v, how in (("0.4.0", "0.4.0"), ("0.4.0", "0.3.9"), ("0.4.0", "release"), ("0.4.1", "0.4.1-rc.1")):
        with pytest.raises(release.Problem):                                   # never backwards, never the same, a candidate comes before its release
            release.next_version(p(v), how)


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """A small repository with the five places, and the tool pointed at it."""
    (tmp_path / "da_server").mkdir()
    (tmp_path / "da_server" / "__init__.py").write_text('"""x"""\n__version__ = "0.4.0"\n', encoding="utf-8")
    for d in ("js", "ui"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "package.json").write_text(json.dumps({"name": d, "version": "0.4.0", "dependencies": {"left-pad": "1.0.0"}}, indent=2) + "\n", encoding="utf-8")
        (tmp_path / d / "package-lock.json").write_text(json.dumps({"name": d, "version": "0.4.0", "lockfileVersion": 3, "packages": {
            "": {"name": d, "version": "0.4.0"}, "node_modules/left-pad": {"version": "0.4.0"}}}, indent=2) + "\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\nNewest first.\n\n## 0.4.0 — unreleased\n\n### New\n- everything\n\n## 0.3.0 — 2026-11-01\n\n- before\n",
                                           encoding="utf-8")
    (tmp_path / "README.md").write_text('<p><a href="https://pypi.org/project/x/"><img src="https://img.shields.io/badge/PyPI-v0.3.0-e8a15c" alt="PyPI"></a>\n'
                                        '<img src="https://img.shields.io/badge/release-v0.3.0-e8a15c" alt="release">\n'
                                        '<img src="https://img.shields.io/badge/npm-v0.3.0-e8a15c" alt="npm">\n'
                                        '<img src="https://img.shields.io/badge/Python-3.12-b9571f" alt="Python"></p>\n', encoding="utf-8")
    (tmp_path / "js" / "README.md").write_text('<img src="https://img.shields.io/badge/npm-v0.3.0-e8a15c" alt="npm">\n', encoding="utf-8")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@example.com"), ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@example.com")):
        monkeypatch.setenv(k, v)                           # a machine with no git identity (CI) can still commit here
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "INIT", tmp_path / "da_server" / "__init__.py")
    monkeypatch.setattr(release, "CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(release, "README", tmp_path / "README.md")
    monkeypatch.setattr(release, "PACKAGES", [tmp_path / "js" / "package.json", tmp_path / "ui" / "package.json"])
    monkeypatch.setattr(release, "LOCKS", [tmp_path / "js" / "package-lock.json", tmp_path / "ui" / "package-lock.json"])
    return tmp_path


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], capture_output=True, text=True, check=True).stdout


def test_a_bump_writes_every_place_and_only_the_version(repo, capsys):
    assert release.main(["check"]) == 0
    assert release.main(["bump", "rc"]) == 0                                   # still the same piece of work: its section is renamed
    assert 'version__ = "0.4.1rc1"' in (repo / "da_server" / "__init__.py").read_text(encoding="utf-8")
    lock = json.loads((repo / "js" / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == "0.4.1-rc.1" and lock["packages"][""]["version"] == "0.4.1-rc.1"
    assert lock["packages"]["node_modules/left-pad"]["version"] == "0.4.0", "a dependency that happens to have the same number is left alone"
    assert json.loads((repo / "ui" / "package.json").read_text(encoding="utf-8"))["dependencies"] == {"left-pad": "1.0.0"}
    text = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## 0.4.1-rc.1 — unreleased" in text and "## 0.4.0 — unreleased" not in text and "## 0.3.0 — 2026-11-01" in text
    assert release.main(["check"]) == 0 and release.main(["bump", "release"]) == 0 and release.main(["check"]) == 0
    assert release.semver(release.current()) == "0.4.1"

    # one place drifts (the Studio's lock file did, for three versions): check says which, sync puts it right
    p = repo / "ui" / "package-lock.json"
    p.write_text(p.read_text(encoding="utf-8").replace('"version": "0.4.1"', '"version": "0.1.0"'), encoding="utf-8")
    capsys.readouterr()
    assert release.main(["check"]) == 1 and "ui/package-lock.json says 0.1.0, expected 0.4.1" in capsys.readouterr().err
    assert release.main(["sync"]) == 0 and release.main(["check"]) == 0


def test_a_release_is_a_dated_changelog_section_and_a_tag_on_main(repo, capsys):
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "start")
    assert release.main(["notes"]) == 0 and "- everything" in capsys.readouterr().out
    assert release.main(["check", "--tag", "v0.4.0"]) == 1 and "unreleased" in capsys.readouterr().err      # not dated yet: not releasable
    assert release.main(["check", "--tag", "v0.5.0"]) == 1 and "is not the version in the files" in capsys.readouterr().err

    (repo / "stray.txt").write_text("x", encoding="utf-8")
    assert release.main(["tag"]) == 1 and "not committed" in capsys.readouterr().err
    (repo / "stray.txt").unlink()
    git(repo, "checkout", "-q", "-b", "work")
    assert release.main(["tag"]) == 1 and "tagged on main" in capsys.readouterr().err
    git(repo, "checkout", "-q", "main")

    assert release.main(["tag"]) == 0
    said = capsys.readouterr().out
    assert "Tagged v0.4.0" in said and "Nothing is published yet" in said
    assert git(repo, "tag", "--list").strip() == "v0.4.0"
    assert "## 0.4.0 — 20" in (repo / "CHANGELOG.md").read_text(encoding="utf-8") and git(repo, "log", "-1", "--format=%s").strip() == "Release 0.4.0"
    assert "- everything" in git(repo, "tag", "-l", "--format=%(contents)", "v0.4.0")
    readme = (repo / "README.md").read_text(encoding="utf-8")
    assert all(f"badge/{b}-v0.4.0-e8a15c" in readme for b in ("PyPI", "release", "npm")) and "badge/Python-3.12-b9571f" in readme, \
        "the version badges name the release; the others are left alone"
    assert "badge/npm-v0.4.0-e8a15c" in (repo / "js" / "README.md").read_text(encoding="utf-8"), "npm's page too"
    in_commit = git(repo, "show", "--name-only", "--format=", "HEAD").split()
    assert "README.md" in in_commit and "js/README.md" in in_commit, "the badges are part of the release commit"
    assert release.main(["check", "--tag", "v0.4.0"]) == 0
    (repo / "README.md").write_text(readme.replace("PyPI-v0.4.0", "PyPI-v0.3.0"), encoding="utf-8")
    assert release.main(["check", "--tag", "v0.4.0"]) == 1 and "README.md's version badge says v0.3.0, expected v0.4.0" in capsys.readouterr().err
    (repo / "README.md").write_text(readme, encoding="utf-8")
    assert release.main(["tag"]) == 1 and "exists already" in capsys.readouterr().err                          # a released version is never changed

    # the next piece of work gets a section of its own above the released one
    assert release.main(["bump", "minor"]) == 0
    text = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text.index("## 0.5.0 — unreleased") < text.index("## 0.4.0 — 20")
    assert release.main(["check"]) == 0, "between releases the new section may still be the empty template"
    git(repo, "commit", "-q", "-am", "next")
    assert release.main(["tag"]) == 1 and "nothing in it yet" in capsys.readouterr().err                       # but nothing is released without a word about it
    assert git(repo, "tag", "--list").strip() == "v0.4.0"
