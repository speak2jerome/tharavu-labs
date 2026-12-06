"""The website (scripts/build_site.py): it builds, every page passes its checks, and what search engines and AI
assistants read says what the README says."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("markdown")

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "scripts" / "build_site.py").exists():      # the tests copied beside an installed wheel: the site is the repository's
    pytest.skip("the website is built from the repository, not from the installed package", allow_module_level=True)


def _load():
    spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_site"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    mod = _load()
    s = mod.Site(tmp_path_factory.mktemp("site") / "tharavu-labs", "/tharavu-labs/")
    s.build()
    return mod, s


def test_the_site_builds_and_every_check_passes(site):
    mod, s = site
    assert s.check() == []
    for slug, *_ in mod.DOCS:
        assert (s.out / "docs" / slug / "index.html").is_file()
        assert (s.out / "docs" / f"{slug}.md").is_file()


def test_the_home_page_carries_the_version_and_its_answers_as_structured_data(site):
    mod, s = site
    page = (s.out / "index.html").read_text(encoding="utf-8")
    assert f"Version {s.ver}" in page
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S).group(1))
    kinds = {n["@type"] for n in data["@graph"]}
    assert {"SoftwareApplication", "WebSite", "Organization", "FAQPage"} <= kinds
    app = next(n for n in data["@graph"] if n["@type"] == "SoftwareApplication")
    assert app["softwareVersion"] == s.ver and app["offers"]["price"] == "0"
    faq = next(n for n in data["@graph"] if n["@type"] == "FAQPage")
    assert len(faq["mainEntity"]) == len(mod.FAQ)
    for q in faq["mainEntity"]:                       # FAQ data must be what the page shows
        assert q["name"].replace("&", "&amp;") in page


def test_links_written_for_github_work_on_the_site(site):
    _, s = site
    guide = (s.out / "docs" / "guide" / "index.html").read_text(encoding="utf-8")
    assert 'href="/tharavu-labs/"' in guide                          # ../README.md is the home page
    assert 'href="/tharavu-labs/docs/models/"' in guide or "docs/models/" in guide
    assert "../ledger" not in guide and 'href="../' not in guide
    api_md = (s.out / "docs" / "api.md").read_text(encoding="utf-8")
    assert "`![caption](outputs/name.png)`" in api_md                 # code is left as written
    md = (s.out / "docs" / "limitations.md").read_text(encoding="utf-8")
    assert "](https://github.com/speak2jerome/tharavu-labs/blob/main/ledger/OPEN_QUESTIONS.md)" in md


def test_llms_txt_and_the_sitemap_list_every_document(site):
    mod, s = site
    llms = (s.out / "llms.txt").read_text(encoding="utf-8")
    assert llms.startswith("# Tharavu Labs\n\n> ")
    sitemap = (s.out / "sitemap.xml").read_text(encoding="utf-8")
    full = (s.out / "llms-full.txt").read_text(encoding="utf-8")
    for slug, *_ in mod.DOCS:
        assert f"{s.url}docs/{slug}.md" in llms
        assert f"<loc>{s.url}docs/{slug}/</loc>" in sitemap
    assert "404" not in sitemap
    assert "## Install" in full and "# Security" in full
    assert f"Sitemap: {s.url}sitemap.xml" in (s.out / "robots.txt").read_text(encoding="utf-8")
