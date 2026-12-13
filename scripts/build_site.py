"""Build the project's website (GitHub Pages) from site/ and the documentation, then check it.

    python scripts/build_site.py [--out _site] [--base /tharavu-labs/]

What it writes, all static, readable without JavaScript:

  google….html, BingSiteAuth.xml   search engines' ownership files from site/, copied as they are
  index.html                 the home page (site/home.html), with its questions and answers as FAQPage data
  docs/<page>/index.html     each document of docs/, SECURITY.md and CHANGELOG.md as a web page
  docs/<page>.md             the same document as Markdown with absolute links, for AI assistants and agents
  llms.txt, llms-full.txt    the llmstxt.org summary with links, and every document in one file
  sitemap.xml, robots.txt    for search engines; 404.html, site.webmanifest, assets/

The pages carry a title, a description, a canonical address, Open Graph and Twitter cards and schema.org JSON-LD
(SoftwareApplication, WebSite, Organization, FAQPage, TechArticle, BreadcrumbList). After building, every page is
checked: one <h1>, a title and a description, JSON-LD that parses, and every link and picture inside the site
pointing at a file that exists. A failed check exits non-zero, so the Pages workflow publishes nothing broken.

Needs `markdown` (pip install markdown). The version comes from da_server/__init__.py and each page's date from git.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import html
import json
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import markdown

ROOT = Path(__file__).resolve().parent.parent
SITE_SRC = ROOT / "site"
HOST = "https://speak2jerome.github.io"
REPO = "https://github.com/speak2jerome/tharavu-labs"
NAME = "Tharavu Labs"
TAGLINE = "A private AI data analyst that runs on your computer"
DESCRIPTION = ("Free, open-source AI data analyst for sensitive data. It runs on your computer on a local model, "
               "queries your databases and files, and keeps data, credentials and answers on your machine.")
KEYWORDS = ("private AI data analyst, local LLM data analysis, offline AI analyst, AI for sensitive data, "
            "text to SQL, semantic layer, llama.cpp, Power BI, DuckDB, open source")

# slug, source, short label, meta description (shown by search engines: about 150 characters, plain facts)
DOCS: list[tuple[str, str, str, str]] = [
    ("guide", "docs/guide.md", "User guide",
     "Install Tharavu Labs, start and stop it, add data sources, define metrics, use the knowledge base, make reports "
     "and decks, schedule them, and reach it from a phone."),
    ("models", "docs/models.md", "Models",
     "Local models through LLMDyno and llama.cpp, sized to your graphics card before download; Ollama; cloud providers "
     "on your own keys, with spending limits."),
    ("security", "SECURITY.md", "Security",
     "What Tharavu Labs protects and how: the offline Docker sandbox, read-only queries from the host, the encrypted "
     "credential vault, and the limits of each."),
    ("platforms", "docs/platforms.md", "Windows, macOS and Linux",
     "What differs between Windows, macOS and Linux for Tharavu Labs, and what has been tested on each system."),
    ("troubleshooting", "docs/troubleshooting.md", "Troubleshooting",
     "Common problems with Tharavu Labs and what to do about them, starting with tharavu doctor."),
    ("limitations", "docs/limitations.md", "Known gaps",
     "The known gaps of Tharavu Labs worth knowing before relying on it for analysis of sensitive data."),
    ("api", "docs/api.md", "API",
     "The Tharavu Labs Studio API: endpoints, events and the Python and TypeScript clients for driving the local "
     "AI data analyst from code."),
    ("plugins", "docs/plugins.md", "Plugins",
     "Extend Tharavu Labs with plugins: new data source types through the connector SDK, commands and themes."),
    ("development", "docs/development.md", "Development",
     "Work on Tharavu Labs: a checkout of the repository, the demo data, the tests and the release process."),
    ("changelog", "CHANGELOG.md", "Changelog",
     "What changed in each release of Tharavu Labs, the private AI data analyst, newest first."),
]

# Questions people ask, answered from the README's own facts. Shown on the home page and given as FAQPage data, which
# must match what the page shows.
FAQ: list[tuple[str, str]] = [
    ("What is Tharavu Labs?",
     "Tharavu Labs is a free, open-source AI data analyst for data that should not leave your hands: customer and "
     "patient records, finance, payroll, anything under contract or regulation. You ask in plain language; it connects "
     "to your databases and files, works the answer out in SQL and Python, and delivers it as an answer, a report, a "
     "deck, a workbook or a Power BI report. Tharavu is Tamil for data."),
    ("Does my data leave my computer?",
     "Not on a local model. The model runs on your machine through llama.cpp, and your data, questions and answers stay "
     "there. The one thing that goes out is a web lookup for documentation, through a guarded and logged gateway that "
     "you can switch off. If you choose a cloud model for a conversation, the Studio says plainly what is then sent to "
     "that provider, on your own key."),
    ("Can the AI agent see my database passwords or API keys?",
     "No. The agent works in an offline Docker sandbox with no internet, no route to your databases and no "
     "credentials. It knows each source by name only; the gateway on the host runs the queries, read-only. Credentials "
     "and API keys are encrypted with AES-256-GCM under a key your operating system keeps, and cloud keys are added to "
     "requests by a proxy outside the sandbox."),
    ("What hardware do I need?",
     "A computer with a graphics card is best. LLMDyno installs llama.cpp for your hardware (CUDA, Metal, Vulkan or CPU) "
     "and, before anything is downloaded, tells you whether a model fits your graphics card at the context size you "
     "want. Without a GPU a local model runs on the CPU, but slowly: a small one writes a few words a second on four "
     "cores."),
    ("Which databases and files can it use?",
     "PostgreSQL, MySQL, SQL Server, Oracle, MongoDB, Cassandra, REST APIs, SQLite, and files: CSV, Excel, JSON, "
     "Parquet, PDF and Word. Plugins add more source types through the connector SDK."),
    ("Which AI models does it work with?",
     "Local models in GGUF format through LLMDyno and llama.cpp, and models from Ollama. When a task calls for a cloud "
     "model: Anthropic, OpenAI, Google Gemini, Amazon Bedrock, Microsoft Foundry, Vertex AI, DeepSeek, Kimi, Mistral, "
     "OpenRouter and any OpenAI-compatible endpoint, with spending limits per provider, per day and per request."),
    ("How fast is a local model?",
     "With LLMDyno 0.9 or later, on a 16 GB RTX 5080: Qwen3.8-27B writes about 135 tokens a second and Qwen4-35B-A3B "
     "about 150 to 160. LLMDyno uses the model's built-in draft head, which llama.cpp checks token by token so answers "
     "are unchanged, and keeps a cache of a mixture of experts' busiest experts on the graphics card. A computer without "
     "a GPU runs models far slower."),
    ("How do I install it?",
     "You need Python 3.12 or newer, Docker and LLMDyno 0.7 or later (0.9 or later runs local models about twice as "
     "fast). Run: uv tool install llmdyno && llmdyno setup, then uv tool "
     "install tharavu-labs (or pip install tharavu-labs), then tharavu doctor to see what the computer still needs, and "
     "tharavu start to open the Studio at http://127.0.0.1:8790."),
    ("Which operating systems does it run on?",
     "Windows, macOS and Linux. It is built and used daily on Windows with a local GPU model; macOS and Linux are tested "
     "by continuous integration on every change, including a real model answering a checked question end to end on "
     "Linux."),
    ("Is it free?",
     "Yes. Tharavu Labs is open source under the MIT licence. Local models cost nothing to run; a cloud model is paid "
     "to its provider on your own key, within the spending limits you set."),
    ("How is it different from uploading files to ChatGPT or Claude?",
     "On a local model nothing is uploaded. Tharavu Labs queries live databases rather than uploaded copies, and the "
     "data, the credentials and the answers stay on your machine. It computes numbers from your own definitions in a "
     "semantic layer and shows every step it takes."),
    ("Is it ready for production use?",
     "It is alpha software. A loosely worded question can still get a confident wrong number, so the definitions that "
     "matter should be written down once in the semantic layer. All known gaps are listed in the documentation."),
]


# Files Google Search Console and Bing Webmaster Tools ask for at the site's root to prove ownership; kept in site/
VERIFY = re.compile(r"google[0-9a-f]{16}\.html|BingSiteAuth\.xml")


# Bing Webmaster Tools' ownership check, a meta tag on the home page (a public code, not a secret)
BING_VERIFY = "23B6980AF58C7E62CF313AF133172A1C"


def verification_files() -> list[Path]:
    return sorted(f for f in SITE_SRC.iterdir() if VERIFY.fullmatch(f.name))


def git_date(path: str) -> str:
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cs", "--", path], cwd=ROOT, capture_output=True,
                             text=True, check=False).stdout.strip()
    except OSError:
        out = ""
    return out or _dt.date.today().isoformat()


def version() -> str:
    m = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "da_server" / "__init__.py").read_text(encoding="utf-8"))
    if not m:
        sys.exit("no __version__ in da_server/__init__.py")
    return m.group(1)


def gh_slug(value: str, separator: str = "-") -> str:
    """Heading ids as GitHub makes them, so links written for GitHub (guide.md#keeping-it-running) still work."""
    v = re.sub(r"<[^>]+>", "", value).strip().lower()
    v = re.sub(r"[^\w\- ]", "", v)
    return v.replace(" ", separator)


class Site:
    def __init__(self, out: Path, base: str):
        self.out = out
        self.base = base if base.endswith("/") else base + "/"
        self.url = HOST + self.base
        self.ver = version()
        self.by_source = {src: slug for slug, src, _, _ in DOCS}
        self.pages: list[tuple[str, str]] = []          # (path inside the site, lastmod) for the sitemap

    # --- links ---------------------------------------------------------------------------------------------------
    def resolve(self, href: str, source: str, absolute: bool) -> str:
        """A link written in a repository file, as the site should have it."""
        if not href or href.startswith(("#", "http://", "https://", "mailto:", "data:")):
            return href
        path, _, frag = href.partition("#")
        frag = "#" + frag if frag else ""
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), path))
        prefix = self.url if absolute else self.base
        if target == "README.md":
            return prefix + frag
        if target in self.by_source:
            return f"{prefix}docs/{self.by_source[target]}/{frag}"
        kind = "tree" if path.endswith("/") or (ROOT / target).is_dir() else "blob"
        return f"{REPO}/{kind}/main/{target.rstrip('/')}{'/' if kind == 'tree' and path.endswith('/') else ''}{frag}"

    def rewrite_md(self, text: str, source: str) -> str:
        """Markdown with absolute links, leaving code spans and code blocks alone."""
        out, fence = [], False
        for line in text.splitlines():
            if line.lstrip().startswith("```"):
                fence = not fence
                out.append(line)
                continue
            if fence:
                out.append(line)
                continue
            parts = line.split("`")
            for i in range(0, len(parts), 2):
                parts[i] = re.sub(r"\]\(([^)\s]+)\)",
                                  lambda m: "](" + self.resolve(m.group(1), source, absolute=True) + ")", parts[i])
            out.append("`".join(parts))
        return "\n".join(out) + "\n"

    def rewrite_html(self, body: str, source: str) -> str:
        return re.sub(r'(href|src)="([^"]*)"',
                      lambda m: f'{m.group(1)}="{html.escape(self.resolve(html.unescape(m.group(2)), source, False))}"',
                      body)

    # --- page shell -----------------------------------------------------------------------------------------------
    def head(self, *, title: str, description: str, path: str, jsonld: list[dict], kind: str = "website",
             md_alt: str | None = None) -> str:
        canonical = self.url + path
        e = html.escape
        alt = f'\n<link rel="alternate" type="text/markdown" href="{e(md_alt)}" title="This page as Markdown">' if md_alt else ""
        data = json.dumps({"@context": "https://schema.org", "@graph": jsonld}, ensure_ascii=False, indent=1)
        data = data.replace("</", "<\\/")
        b = self.base
        return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<meta name="keywords" content="{e(KEYWORDS)}">
<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1">
<link rel="canonical" href="{e(canonical)}">{alt}
<link rel="icon" href="{b}favicon.ico" sizes="any">
<link rel="icon" type="image/png" href="{b}assets/logo-32.png" sizes="32x32">
<link rel="apple-touch-icon" href="{b}assets/logo-192.png">
<link rel="manifest" href="{b}site.webmanifest">
<link rel="sitemap" type="application/xml" href="{b}sitemap.xml">
<link rel="stylesheet" href="{b}style.css">
<meta name="theme-color" content="#f4f1ec" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#121212" media="(prefers-color-scheme: dark)">
<meta property="og:type" content="{kind}">
<meta property="og:site_name" content="{NAME}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:image" content="{self.url}assets/social-card.png">
<meta property="og:image:width" content="1280">
<meta property="og:image:height" content="640">
<meta property="og:image:alt" content="Tharavu Labs: a private AI data analyst">
<meta property="og:locale" content="en">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(description)}">
<meta name="twitter:image" content="{self.url}assets/social-card.png">
<script type="application/ld+json">
{data}
</script>
</head>
<body>
<a class="skip" href="#main">Skip to the content</a>
<header class="top"><div class="in">
  <a class="brand" href="{b}"><img src="{b}assets/logo-64.png" width="30" height="30" alt="">Tharavu <span>Labs</span></a>
  <nav aria-label="Site">
    <a href="{b}docs/guide/">Guide</a>
    <a href="{b}docs/models/" class="wide">Models</a>
    <a href="{b}docs/security/">Security</a>
    <a href="{b}docs/changelog/" class="wide">Changelog</a>
    <a href="{REPO}">GitHub</a>
  </nav>
</div></header>
"""

    def foot(self) -> str:
        b = self.base
        return f"""<footer class="site"><div class="in">
  <span>{NAME} {self.ver} · MIT licence · by Zynxtech</span>
  <a href="{REPO}">GitHub</a>
  <a href="https://pypi.org/project/tharavu-labs/">PyPI</a>
  <a href="https://www.npmjs.com/package/tharavu-labs">npm</a>
  <a href="https://github.com/speak2jerome/llmdyno">LLMDyno</a>
  <a href="{b}llms.txt">llms.txt</a>
  <a href="{b}sitemap.xml">Sitemap</a>
</div></footer>
</body>
</html>
"""

    # --- structured data ------------------------------------------------------------------------------------------
    def org(self) -> dict:
        return {"@type": "Organization", "@id": self.url + "#org", "name": "Zynxtech", "url": self.url,
                "logo": self.url + "assets/logo-512.png", "sameAs": [REPO]}

    def website(self) -> dict:
        return {"@type": "WebSite", "@id": self.url + "#website", "name": NAME, "url": self.url,
                "description": DESCRIPTION, "inLanguage": "en", "publisher": {"@id": self.url + "#org"}}

    def software(self) -> dict:
        return {
            "@type": "SoftwareApplication", "@id": self.url + "#software", "name": NAME,
            "alternateName": ["tharavu-labs", "Tharavu"], "description": DESCRIPTION, "url": self.url,
            "applicationCategory": "BusinessApplication", "applicationSubCategory": "AI data analysis",
            "operatingSystem": "Windows, macOS, Linux", "softwareVersion": self.ver,
            "softwareRequirements": "Python 3.12 or newer, Docker, LLMDyno",
            "license": "https://opensource.org/licenses/MIT", "isAccessibleForFree": True,
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "downloadUrl": "https://pypi.org/project/tharavu-labs/",
            "installUrl": self.url + "docs/guide/#install",
            "releaseNotes": self.url + "docs/changelog/",
            "screenshot": [self.url + "assets/screenshots/answer_light.jpg",
                           self.url + "assets/screenshots/working_dark.jpg"],
            "image": self.url + "assets/logo-512.png",
            "featureList": [
                "Runs on a local model through llama.cpp; data stays on your computer",
                "Offline Docker sandbox with no internet and no credentials for the agent",
                "Encrypted credential vault (AES-256-GCM)",
                "Semantic layer of datasets, dimensions, metrics and rules; measures imported from Power BI",
                "Knowledge base over your own documents, with the document and page cited",
                "Deliverables: Power BI reports, PowerPoint decks, Word reports, Excel workbooks",
                "Sources: PostgreSQL, MySQL, SQL Server, Oracle, MongoDB, Cassandra, REST APIs, SQLite and files",
                "Optional cloud models on your own key with spending limits",
            ],
            "publisher": {"@id": self.url + "#org"}, "author": {"@id": self.url + "#org"},
            "sameAs": [REPO, "https://pypi.org/project/tharavu-labs/", "https://www.npmjs.com/package/tharavu-labs"],
        }

    def source_code(self) -> dict:
        return {"@type": "SoftwareSourceCode", "name": NAME, "codeRepository": REPO,
                "programmingLanguage": ["Python", "TypeScript"], "license": "https://opensource.org/licenses/MIT",
                "targetProduct": {"@id": self.url + "#software"}}

    # --- pages ----------------------------------------------------------------------------------------------------
    def write(self, path: str, text: str, *, sitemap: bool = True, lastmod: str | None = None) -> None:
        f = self.out / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8", newline="\n")
        if sitemap:
            self.pages.append((path.removesuffix("index.html"), lastmod or _dt.date.today().isoformat()))

    def home(self) -> None:
        faq_html = "\n".join(
            f"    <details><summary>{html.escape(q)}</summary><p>{html.escape(a)}</p></details>" for q, a in FAQ)
        grid = "\n".join(
            f'      <a href="{self.base}docs/{slug}/"><b>{html.escape(label)}</b><span>{html.escape(desc)}</span></a>'
            for slug, _, label, desc in DOCS)
        body = (SITE_SRC / "home.html").read_text(encoding="utf-8")
        body = (body.replace("{{FAQ}}", faq_html).replace("{{DOCS_GRID}}", grid)
                .replace("{{VERSION}}", html.escape(self.ver)).replace("{{BASE}}", self.base))
        faq = {"@type": "FAQPage", "@id": self.url + "#faq",
               "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                              for q, a in FAQ]}
        page = {"@type": "WebPage", "@id": self.url + "#page", "url": self.url, "name": f"{NAME}: {TAGLINE}",
                "isPartOf": {"@id": self.url + "#website"}, "about": {"@id": self.url + "#software"},
                "primaryImageOfPage": self.url + "assets/screenshots/answer_light.jpg", "inLanguage": "en"}
        head = self.head(title=f"{NAME}: {TAGLINE}", description=DESCRIPTION, path="",
                         jsonld=[self.org(), self.website(), page, self.software(), self.source_code(), faq],
                         md_alt=self.url + "llms.txt")
        head = head.replace('<link rel="canonical"', f'<meta name="msvalidate.01" content="{BING_VERIFY}">\n<link rel="canonical"', 1)
        self.write("index.html", head + body + self.foot(), lastmod=git_date("site/home.html"))

    def doc(self, slug: str, source: str, label: str, desc: str, md: markdown.Markdown) -> str:
        text = (ROOT / source).read_text(encoding="utf-8")
        md.reset()
        body = md.convert(text)
        body = self.rewrite_html(body, source)
        m = re.search(r"<h1[^>]*>(.*?)</h1>", re.sub(r'<a class="headerlink".*?</a>', "", body), re.S)
        h1 = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else label
        title = f"{h1} · {NAME}" if NAME not in h1 else h1
        lastmod = git_date(source)
        path = f"docs/{slug}/"
        md_url = f"{self.url}docs/{slug}.md"
        nav = "\n".join(
            f'      <li><a href="{self.base}docs/{s}/"{" aria-current=\"page\"" if s == slug else ""}>{html.escape(l)}</a></li>'
            for s, _, l, _ in DOCS)
        article = {"@type": "TechArticle", "@id": self.url + path + "#article", "headline": h1, "description": desc,
                   "url": self.url + path, "dateModified": lastmod, "inLanguage": "en",
                   "isPartOf": {"@id": self.url + "#website"}, "about": {"@id": self.url + "#software"},
                   "author": {"@id": self.url + "#org"}, "publisher": {"@id": self.url + "#org"},
                   "image": self.url + "assets/social-card.png"}
        crumbs = {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": NAME, "item": self.url},
            {"@type": "ListItem", "position": 2, "name": "Documentation", "item": self.url + "docs/"},
            {"@type": "ListItem", "position": 3, "name": label, "item": self.url + path}]}
        head = self.head(title=title, description=desc, path=path, kind="article", md_alt=md_url,
                         jsonld=[self.org(), self.website(), article, crumbs])
        page = f"""<div class="doc">
  <aside aria-label="Documentation">
    <h2>Documentation</h2>
    <ul>
{nav}
    </ul>
  </aside>
  <article id="main">
    <div class="crumbs"><a href="{self.base}">{NAME}</a> › <a href="{self.base}docs/">Documentation</a> › {html.escape(label)}</div>
{body}
    <div class="pagefoot">
      <span>Updated {lastmod}</span>
      <a href="{REPO}/blob/main/{source}">Edit on GitHub</a>
      <a href="{self.base}docs/{slug}.md">This page as Markdown</a>
    </div>
  </article>
</div>
"""
        self.write(path + "index.html", head + page + self.foot(), lastmod=lastmod)
        markdown_copy = (f"<!-- {NAME} {self.ver}: {self.url}{path} (source: {REPO}/blob/main/{source}) -->\n\n"
                         + self.rewrite_md(text, source))
        self.write(f"docs/{slug}.md", markdown_copy, sitemap=False)
        return markdown_copy

    def docs_index(self) -> None:
        items = "\n".join(
            f'      <a href="{self.base}docs/{slug}/"><b>{html.escape(label)}</b><span>{html.escape(desc)}</span></a>'
            for slug, _, label, desc in DOCS)
        desc = "The documentation of Tharavu Labs, the private AI data analyst: user guide, models, security, " \
               "platforms, API, plugins and changelog."
        crumbs = {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": NAME, "item": self.url},
            {"@type": "ListItem", "position": 2, "name": "Documentation", "item": self.url + "docs/"}]}
        head = self.head(title=f"Documentation · {NAME}", description=desc, path="docs/",
                         jsonld=[self.org(), self.website(), crumbs])
        body = f"""<main class="home" id="main"><section>
  <h1>Documentation</h1>
  <p class="sub">{html.escape(desc)}</p>
  <div class="docs-grid">
{items}
  </div>
</section></main>
"""
        self.write("docs/index.html", head + body + self.foot(), lastmod=git_date("docs"))

    def not_found(self) -> None:
        head = self.head(title=f"Page not found · {NAME}", description="There is no page at this address on the Tharavu Labs website. "
                         "Start from the home page or the documentation.", path="404.html",
                         jsonld=[self.org(), self.website()])
        head = head.replace('<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1">',
                            '<meta name="robots" content="noindex">')
        body = f"""<main class="home" id="main"><section class="hero">
  <h1>Page not found</h1>
  <p class="lede">There is no page at this address. The <a href="{self.base}">home page</a> and the
    <a href="{self.base}docs/">documentation</a> are good places to start.</p>
</section></main>
"""
        self.write("404.html", head + body + self.foot(), sitemap=False)

    def llms(self, copies: dict[str, str]) -> None:
        readme = self.rewrite_md((ROOT / "README.md").read_text(encoding="utf-8"), "README.md")
        lines = [f"# {NAME}", "", f"> {DESCRIPTION} Version {self.ver}, MIT licence.", "",
                 "Tharavu (Tamil for data) is a desktop application: a FastAPI gateway on the host, an agent in an "
                 "offline Docker sandbox, and a web Studio at http://127.0.0.1:8790. Install with "
                 "`uv tool install tharavu-labs` (or `pip install tharavu-labs`) after `uv tool install llmdyno && "
                 "llmdyno setup`; start with `tharavu start`. A TypeScript client and `npx tharavu-labs` are on npm.",
                 "", "## Documentation", ""]
        for slug, _, label, desc in DOCS:
            lines.append(f"- [{label}]({self.url}docs/{slug}.md): {desc}")
        lines += ["", "## Questions and answers", ""]
        for q, a in FAQ:
            lines += [f"### {q}", "", a, ""]
        lines += ["## Optional", "",
                  f"- [README]({REPO}/blob/main/README.md): the project page on GitHub",
                  "- [PyPI package](https://pypi.org/project/tharavu-labs/): the Python package and command `tharavu`",
                  "- [npm package](https://www.npmjs.com/package/tharavu-labs): the TypeScript client for the Studio API",
                  "- [LLMDyno](https://github.com/speak2jerome/llmdyno): runs the local models and sizes them to the hardware",
                  f"- [Everything in one file]({self.url}llms-full.txt)", ""]
        self.write("llms.txt", "\n".join(lines), sitemap=False)
        full = [f"# {NAME} {self.ver}: the full documentation", "",
                f"Source: {REPO} · Website: {self.url} · Licence: MIT", "", "---", "", readme]
        for slug, _, _, _ in DOCS:
            full += ["", "---", "", copies[slug]]
        self.write("llms-full.txt", "\n".join(full), sitemap=False)

    def extras(self) -> None:
        self.out.joinpath(".nojekyll").write_text("", encoding="utf-8")
        rows = "\n".join(f"  <url><loc>{self.url}{p}</loc><lastmod>{d}</lastmod></url>" for p, d in self.pages)
        self.write("sitemap.xml", f'<?xml version="1.0" encoding="UTF-8"?>\n'
                   f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{rows}\n</urlset>\n', sitemap=False)
        self.write("robots.txt", "# Search engines and AI assistants are welcome to read and cite every page.\n"
                   "User-agent: *\nAllow: /\n\n"
                   f"Sitemap: {self.url}sitemap.xml\n", sitemap=False)
        manifest = {"name": NAME, "short_name": "Tharavu", "description": DESCRIPTION, "start_url": self.base,
                    "scope": self.base, "display": "browser", "background_color": "#f4f1ec", "theme_color": "#a54a14",
                    "icons": [{"src": f"{self.base}assets/logo-192.png", "sizes": "192x192", "type": "image/png"},
                              {"src": f"{self.base}assets/logo-512.png", "sizes": "512x512", "type": "image/png"}]}
        self.write("site.webmanifest", json.dumps(manifest, indent=1), sitemap=False)

    def assets(self) -> None:
        a = self.out / "assets"
        (a / "screenshots").mkdir(parents=True, exist_ok=True)
        for f in ("logo-32.png", "logo-64.png", "logo-192.png", "logo-256.png", "logo-512.png", "social-card.png"):
            shutil.copy2(ROOT / "docs" / "brand" / f, a / f)
        shutil.copy2(ROOT / "docs" / "brand" / "favicon.ico", self.out / "favicon.ico")
        shutil.copytree(ROOT / "docs" / "screenshots", a / "screenshots", dirs_exist_ok=True)
        shutil.copy2(SITE_SRC / "style.css", self.out / "style.css")
        for f in verification_files():                  # search engines' proof of ownership, served as they are
            shutil.copy2(f, self.out / f.name)

    def build(self) -> None:
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        self.assets()
        md = markdown.Markdown(extensions=["extra", "sane_lists", "toc"], extension_configs={
            "toc": {"slugify": gh_slug, "permalink": "#", "permalink_title": "Link to this section"}})
        self.home()
        self.docs_index()
        copies = {slug: self.doc(slug, src, label, desc, md) for slug, src, label, desc in DOCS}
        self.not_found()
        self.llms(copies)
        self.extras()

    # --- checks ---------------------------------------------------------------------------------------------------
    def check(self) -> list[str]:
        problems: list[str] = []
        for f in sorted(self.out.rglob("*.html")):
            rel = f.relative_to(self.out).as_posix()
            if VERIFY.fullmatch(f.name):
                continue
            t = f.read_text(encoding="utf-8")
            if len(re.findall(r"<h1[\s>]", t)) != 1:
                problems.append(f"{rel}: {len(re.findall(r'<h1[\\s>]', t))} <h1> elements, not one")
            if not re.search(r"<title>[^<]{10,}</title>", t):
                problems.append(f"{rel}: no title")
            dm = re.search(r'<meta name="description" content="([^"]*)"', t)
            if not dm or not 50 <= len(html.unescape(dm.group(1))) <= 200:
                problems.append(f"{rel}: description missing or not 50 to 200 characters")
            for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S):
                try:
                    json.loads(block)
                except ValueError as exc:
                    problems.append(f"{rel}: JSON-LD does not parse ({exc})")
            ids = set(re.findall(r'\sid="([^"]+)"', t))
            for attr, link in re.findall(r'(href|src)="([^"]+)"', t):
                link = html.unescape(link)
                if link.startswith(self.url):
                    link = link[len(HOST):]
                if link.startswith("#"):
                    if link != "#" and link[1:] not in ids:
                        problems.append(f"{rel}: no anchor {link}")
                    continue
                if not link.startswith(self.base):
                    if not urlsplit(link).scheme and not link.startswith("//"):
                        problems.append(f"{rel}: a relative link {link} (links inside the site start with the base)")
                    continue
                path, _, frag = link[len(self.base):].partition("#")
                target = self.out / path
                if path == "" or path.endswith("/"):
                    target = target / "index.html"
                if not target.is_file():
                    problems.append(f"{rel}: {attr} {link} points at nothing")
                elif frag and target.suffix == ".html":
                    if f'id="{frag}"' not in target.read_text(encoding="utf-8"):
                        problems.append(f"{rel}: {link}: no such anchor")
        for f in ("index.html", "404.html", "sitemap.xml", "robots.txt", "llms.txt", "llms-full.txt",
                  "site.webmanifest", "favicon.ico", ".nojekyll"):
            if not (self.out / f).is_file():
                problems.append(f"{f} is missing")
        return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "_site"))
    ap.add_argument("--base", default="/tharavu-labs/", help="the path the site is served under")
    args = ap.parse_args()
    site = Site(Path(args.out).resolve(), args.base)
    site.build()
    problems = site.check()
    n = len(list(site.out.rglob("*.html")))
    if problems:
        print(f"{len(problems)} problem(s) in the site:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    print(f"built {n} pages, {len(site.pages)} in the sitemap, into {site.out}; every check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
