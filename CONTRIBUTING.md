# Contributing

Thank you for looking. The quickest ways to help: report what broke with the steps to see it, write a connector for
a source you use, or add an analysis recipe as a plugin.

## A plugin or a connector does not need a fork

Most additions belong in a plugin, which lives in its own folder or its own package and is written against
`tharavu_labs.sdk`: a source type, a `da` command, a sandbox recipe, a guide, a deck theme. Start one with
`tharavu plugins new <id>` and read [docs/plugins.md](docs/plugins.md). `tharavu_labs.testing.check_connector`
checks a connector against the contract before the analyst ever uses it.

## Working on the core

```sh
git clone https://github.com/speak2jerome/tharavu-labs && cd tharavu-labs
uv venv --python 3.12 && uv pip install -e ".[all,test]"
npm --prefix ui install && npm --prefix ui run build      # the Studio's pages, into da_server/_assets/studio
uv tool install llmdyno && llmdyno setup                  # models, the sandbox and harness images
python -m tharavu_labs.cli doctor                         # what is still missing on this computer
python run.py --open
```

The layout:

| Folder | What it is |
|---|---|
| `da_server/` | the gateway on the host: the Studio's API, the agent's API, the vault, the engine, connectors, deliverables |
| `da_client/` | the `da` command inside the sandbox (one standard-library file) and the analysis recipes |
| `tharavu_labs/` | the public Python surface: `sdk`, `testing`, `client`, and the `tharavu` command |
| `ui/` | the Studio (React, TypeScript, Tailwind) |
| `js/` | the npm package: a typed client and the `npx tharavu-labs` launcher |
| `ledger/` | requests, plans, decisions, tests, changes: the project's record |

## Tests

```sh
pytest -m "not sandbox and not sources and not model and not powerbi and not office and not web"   # anywhere, minutes
pytest -m sandbox          # needs Docker and LLMDyno's images: a real harness against a scripted model
pytest -m sources          # needs the test databases: docker compose -f docker/testdbs/compose.yml up -d
npm --prefix ui test && npm --prefix js test
```

A change to what the analyst can do comes with a test that would have failed without it. A change to how a secret
travels comes with a test that looks for the secret where it must not be.

## Rules of the house

- The agent never sees a credential, a host name or a key. If a change makes that harder to guarantee, it needs a
  different design.
- The agent's sources are read-only. Results go to the cache or to files in the workspace.
- Text the analyst reads (guides, command help, errors) is part of the product: plain, specific, and tested with a
  real model before it is called done.
- Record a decision that someone might want to revisit in `ledger/DECISIONS.md`, with what was rejected and why.
- Keep commits focused; say what changed and why in the message.

By contributing you agree that your contribution is licensed under the MIT licence of this project.

## Versions and releases

The version is written by `python scripts/release.py` and by nothing else; CI fails when the places it is written
disagree. A change a user would notice gets a line in `CHANGELOG.md` under the unreleased section, in the same pull
request. How a release is made, and what CI runs: [docs/releasing.md](docs/releasing.md).
