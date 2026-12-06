# Versions and releases

One version number covers everything that ships: the Python package `tharavu-labs` (PyPI), the npm package
`tharavu-labs`, and the Studio inside the Python package. They are always released together.

## The number

**Semantic versioning: MAJOR.MINOR.PATCH.**

| Part | Goes up when | Example |
|---|---|---|
| PATCH | something is fixed and nothing that worked stops working | 0.4.0 → 0.4.1 |
| MINOR | something is added; while MAJOR is 0, also when something changes in a way that can break a set-up, and the changelog says so | 0.4.1 → 0.5.0 |
| MAJOR | a promise is broken: the HTTP API in [api.md](api.md), the `tharavu` command, `tharavu_labs.sdk` and `tharavu_labs.client`, the npm client, the plugin interface, or where an installation keeps its files | 0.9.2 → 1.0.0 |

A **release candidate** is `MAJOR.MINOR.PATCH-rc.N` (npm, git tags, the changelog). Python writes the same version as
`MAJOR.MINOR.PATCHrcN`; the script below writes each place in its own spelling. A candidate is published to npm under
the tag `next` and to PyPI as a pre-release, so `pip install tharavu-labs` and `npm install tharavu-labs` keep giving
the last full release.

The number is written in five places, and `scripts/release.py` is the only thing that writes it:

| Where | Read by |
|---|---|
| `da_server/__init__.py` (`__version__`) | the wheel's metadata (hatchling), `tharavu version`, `/api/status` |
| `js/package.json`, `js/package-lock.json` | npm |
| `ui/package.json`, `ui/package-lock.json` | the Studio's build |
| `CHANGELOG.md` | people; the text of the GitHub release |

## Day to day

```sh
python scripts/release.py show          # the version, and each place it is written
python scripts/release.py check         # do they agree, and has the changelog a section for it (CI runs this on every push)
python scripts/release.py sync          # one place has drifted: write the version everywhere again
```

Every change that a user would notice gets a line in `CHANGELOG.md`, under the section `## <version> — unreleased`,
in the pull request that makes the change.

## Making a release

```sh
python scripts/release.py bump minor    # or: patch, major, rc, release, or a version such as 0.5.0-rc.1
#   … fill in the new section of CHANGELOG.md, update the documents the release changes, commit, push …
#   … wait until CI on main is green for that commit, then rehearse (below) and wait until that is green too …
gh workflow run release.yml --ref main  # the rehearsal: builds and verifies on three systems, publishes nothing
python scripts/release.py tag --push    # dates the section, commits "Release x.y.z", tags vx.y.z, pushes both
```

`tag` refuses when anything is uncommitted, when the branch is not `main`, when the section is empty, or when the tag
exists already (a released version is never changed: fix it in the next one).

**Tag only after CI and the rehearsal are green for the commit.** CI on `main` runs the tests from the checkout; the
release's *verify* runs them beside the installed wheel, with only `tests/`, `testdata/` and `examples/` copied, so a
test that needs `scripts/` or `docs/` has to skip there. Twice a tag was pushed too early and the version was lost:
0.6.0 (CI was red on macOS) and 0.6.2 (the website's tests looked for `scripts/build_site.py`). Nothing was published
either time; the next patch version carried the release.

**The version badges.** The READMEs' release, PyPI and npm badges name the version in their address
(`img.shields.io/badge/PyPI-v0.5.0-…`, `…/badge/npm-v…`, `…/badge/release-v…`), in `README.md` (GitHub and PyPI)
and in `js/README.md` (npm's page). `tag` writes the new version into all of them in the release commit, and
`check --tag` refuses a README whose badge names another. A badge that looks the version up was kept for hours by
shields.io's and GitHub's caches: it showed the previous release after 0.5.0 was out, and npm's showed 0.6.1 for a
while after 0.6.3. The other badges (CI, docs, licence, Python, platform, arch) do not change with a release; the
arch badge names what CI runs on: x86-64 (Linux, Windows, an Intel Mac) and Apple Silicon (macOS).

Pushing the tag starts [`.github/workflows/release.yml`](../.github/workflows/release.yml):

1. **check**: the tag is the version in the files; the changelog section is dated and says something; every version
   badge in the READMEs names this version.
2. **build**: the Studio, the wheel, the source archive, the npm tarball; `scripts/check_packages.py` looks through
   them for what must be there and for what must never be (anything of one installation, anything shaped like a key).
3. **verify**: on Linux, Windows and macOS the wheel is installed by itself, the test suite runs from the installed
   package, and the Studio is started and stopped.
4. **pypi** and **npm**: published, each in its own environment. npm only when the repository variable
   `NPM_PUBLISH` is `true` (Settings → Secrets and variables → Actions → Variables); it is, since 0.6.3, the first
   version npm took from this workflow, with provenance. npm then takes a few minutes before the version is served
   (a new package showed a placeholder `0.0.0-stage` meanwhile).
5. **github**: a release with that version's changelog section and the three files, once PyPI (and npm, when it
   runs) succeeded.

Nothing is published unless every earlier step passed. To rehearse without publishing, run the workflow by hand
(Actions → Release → Run workflow): it builds and verifies, runs npm's publish command as a dry run, and stops there.

**If one of the two publish jobs fails** (PyPI is out, npm is not, or the other way round): fix the cause and
re-run only the failed job from the run's page (*Re-run failed jobs*). The files are the ones already built and
verified. A version that is out on either index is never used again for different contents; if the files themselves
are wrong, release the next patch version.

## Set up once (the repository's owner)

**PyPI, no token.** On pypi.org → *Your account → Publishing → Add a new pending publisher*:
project `tharavu-labs`, owner `speak2jerome`, repository `tharavu-labs`, workflow `release.yml`, environment `pypi`.
The first release creates the project.

**npm, no token.** Done for `tharavu-labs` on 2026-12-07: 0.6.1 was published by hand from a computer (`npm login
--auth-type=web`, then `npm publish <the release's .tgz> --access public --auth-type=web`, the security key for
each), then the trusted publisher below was added (*Allow npm publish* only, the owner's choice over staged
approval of each version) and `NPM_PUBLISH` set. The placeholder `0.0.0-stage` npm made while it reviewed the new
package is deprecated, never unpublished. For a new package, npm links a workflow only to a package that exists, so
the package is made first, either by publishing its first version by hand as above, or without releasing anything:

1. On a computer with npm 11.15 or later (`npx npm@latest`): `npm login` (npm asks for the security key), then stage a
   copy that is never approved, under a version and a tag no release uses: pack `js/` with the version set to
   `0.4.0-bootstrap.0` and run `npm stage publish <that .tgz> --access public --tag bootstrap --ignore-scripts`. npm
   creates the package, with a public placeholder version `0.0.0-stage`; the staged copy stays private.
2. npmjs.com → the package → *Settings → Trusted Publisher → GitHub Actions*: `speak2jerome` / `tharavu-labs`,
   workflow `release.yml`, environment `npm`, and tick *Allow npm publish* (without it npm allows only staged
   publishes). The connection has to be used by a publish within two days, or it expires.
3. Set the repository variable `NPM_PUBLISH` to `true`, then release (the tag). Once the first version is out,
   reject the staged copy under *Staged Packages*.

**Never reject the only staged version of a package that has no other version.** npm then removes the package, its
trusted publisher with it, and refuses the name to everyone for 24 hours (`cannot be republished until 24 hours have
passed`). This happened on 2026-12-01 and delayed npm by a day.

A token in the repository secret `NPM_TOKEN` (npmjs.com → *Access Tokens → Generate → Granular*, publish rights) also
works, and the workflow uses it when it is set. npm is withdrawing tokens that bypass 2FA from direct publishing
(announced for January 2027), so the trusted publisher is the way that lasts.

**Approval before publishing (recommended).** Settings → Environments → `pypi` and `npm` → *Required reviewers*: the
publish jobs then wait until a person approves them. A package version cannot be taken back once it is out.

## Continuous integration

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs on every push to `main` and every pull request. A push
that changes only `ledger/` starts no run (nor does it start `real.yml`). On `main` every run goes to the end: a run
cancelled by the next push showed as "failing" on the CI badge. On a pull request a newer push replaces the run.

| Job | What it proves |
|---|---|
| version | the five places agree |
| studio | the Studio's tests, its types and its build; the npm package's tests |
| test | the suite on Linux, Windows and macOS (Python 3.12; 3.13 on Linux): what runs without Docker or a model |
| sandbox | the whole suite on Linux with Docker Engine and LLMDyno: a real harness in the real sandbox against a stand-in model |
| package | the wheel, the source archive and the npm tarball build, and hold what they should and nothing they should not |
| install | the wheel installed on each system: the Studio starts, serves its pages, keeps a vault with the system's own key, starts at sign-in, stops; the npm launcher starts the same program |

[`.github/workflows/real.yml`](../.github/workflows/real.yml) runs on every push to `main`, on `try/…` branches, by
hand and every Monday, apart from `ci.yml` so that a slow run never colours the CI badge:

| Job | What it proves |
|---|---|
| linux | a real model (Qwen3-4B on the CPU, 2.5 GB, cached) through the whole chain: LLMDyno sets up llama.cpp and the model, the Studio starts it, the harness runs in the sandbox on Docker Engine, and `scripts/real_model_check.py` checks the analyst's answer about a file against the figures (about seven minutes for the turn) |
| mac-sandbox | the whole suite with a real harness in the real sandbox on a Mac: an Intel runner with Colima as its Docker (Homebrew's docker and buildx; the home folder shared writable) |

What no hosted runner has is not run there: a model on a GPU, Metal, an Apple-silicon Mac with Docker, Power BI
Desktop, Microsoft Office, the test databases, real provider accounts. Those are run on a developer's machine and
recorded in `ledger/TESTS.md`.
