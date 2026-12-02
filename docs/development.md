# Working on Tharavu Labs

A checkout, the demo data, the tests, releases. Back to the [README](../README.md).

## A checkout of this repository

To work on it rather than use it:

```sh
git clone https://github.com/speak2jerome/tharavu-labs
cd tharavu-labs
uv venv --python 3.12 .venv
uv pip install -e ".[all,test]"           # uv finds .venv in this folder
npm --prefix ui install
npm --prefix ui run build
```

Activate the environment in each new terminal and the `python …` commands in these pages run in it:
`.venv\Scripts\activate` in PowerShell, `source .venv/bin/activate` on macOS and Linux. `tharavu serve` (or
`python run.py`) then runs the Studio from the checkout, and everything it owns stays in the checkout.

The Studio's pages are built into `da_server/_assets/studio`, inside the Python package. `uv build` then makes the
wheel and the source archive; `npm --prefix js run build` the npm package.

Also needed on the machine: Docker, and LLMDyno (`uv tool install llmdyno`, then `llmdyno setup`). Optional:
Power BI Desktop with the Power BI Modeling MCP extension for VS Code (Windows), and Microsoft Office or
LibreOffice for PDFs. `tharavu doctor` says what is there.

## Demo data

Six throwaway databases in Docker hold a synthetic bank ("Meridian Bank") spread across systems, with a known
ground truth that the tests check against: `erp` (SQL Server), `crm` (PostgreSQL), `lending` (MySQL), `fin`
(Oracle), `telemetry` (Cassandra), `digital` (MongoDB), plus files in `workspace/data`. In a checkout:

```sh
docker compose -f docker/testdbs/docker-compose.yml up -d
python testdata/load_sources.py           # fills them (a few minutes, once)
python scripts/add_test_connections.py    # adds the six connections to the Studio
```

`add_test_connections.py --remove` takes the six connections out again, and
`docker compose -f docker/testdbs/docker-compose.yml down -v` deletes the databases.

## Tests

In a checkout:

```sh
python -m pytest tests -q
```

The suite uses its own state folder, workspace, ports and containers (prefix `tharavu-test`), so it can run while
the Studio is in use. Tests that need something that is not available (the test databases, Docker, Power BI
Desktop, PowerPoint) skip themselves. The Power BI tests open and close Power BI Desktop windows. Results of every
run are in [ledger/TESTS.md](../ledger/TESTS.md).

`tests/test_models_runtime.py` runs a real harness in the real sandbox against a stand-in for a cloud provider,
and looks for the provider's key everywhere it must not be. `tests/test_fresh_start.py` starts a new installation
from nothing. `python scripts/smoke.py` does the same with the installed `tharavu` command on whatever computer
it is run on (version, doctor, start, the Studio's pages and API, stop; `--autostart` and `--keyring` for the
system's own start-at-sign-in and key store). The suite also runs from the installed wheel in a
Linux container (ledger T-046). The npm package has its own tests: `npm --prefix js test`.

That suite uses a scripted stand-in for the model. What the real model does is tested by end-to-end
cases (UC-1 … UC-17, and UC-18 onward for the newer parts): chats written the way a person would ask, each judged against the known truth of the demo
data. They need the Studio running with the runtime started, and take from one to twenty-five minutes each:

```sh
python scripts/run_usecases.py UC-11 UC-14
```

`run_usecases.py all` runs every case (several hours); `--rejudge UC-2` judges a saved run again without the model.
The judged records are in `docs/evidence/usecases/`. Some cases open Power BI Desktop, and the ones about
permissions answer the analyst's requests with Allow, standing in for you, for reports and schedules the case
itself created.

Two cases call a real cloud model and cost money (about a cent together on an inexpensive model): UC-26 (an
analysis, a chart, a picture, and back to the local model) and UC-27 (the limits). They use a model you have set
up yourself and never touch a key; name it with `THARAVU_CLOUD_MODEL` (default "GPT-6 Luna"):

```sh
THARAVU_CLOUD_MODEL="GPT-6 Luna" python scripts/run_usecases.py UC-26 UC-27
```

(In PowerShell, set it first: `$env:THARAVU_CLOUD_MODEL = "GPT-6 Luna"`.)

## Versions, releases and CI

One version number covers the Python package, the npm package and the Studio; `python scripts/release.py` keeps
it the same everywhere (`show`, `check`, `bump patch|minor|major|rc`, `tag --push`). A release is a tag
`v<version>` on `main`: pushing it builds everything, installs the wheel on Linux, Windows and macOS, runs the
tests from the installed package, and only then publishes to PyPI (and to npm, once that is switched on) and makes a
GitHub release.
Every push runs the tests on the three systems and, on Linux, the whole suite with Docker Engine and LLMDyno
(`ci.yml`). Every push to `main` also runs a real model on the CPU through the whole chain on Linux, and the whole
suite in the real sandbox on a Mac (`real.yml`, kept apart so that a slow run there never colours the CI badge).
The rules and the one-time set-up: [docs/releasing.md](releasing.md).

## Evidence

Every decision, change and test run is in [ledger/](../ledger/): what was asked ([REQUESTS](../ledger/REQUESTS.md)),
why things are the way they are ([DECISIONS](../ledger/DECISIONS.md)), every test with its real outcome including
the failures ([TESTS](../ledger/TESTS.md)), and how the model performs here ([PERFORMANCE](../ledger/PERFORMANCE.md)).
