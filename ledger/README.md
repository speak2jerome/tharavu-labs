# Ledger

The paper trail for the Local DA project. Every request, plan, decision, change and test goes here.

| File | What it holds | Updated when |
|---|---|---|
| [REQUESTS.md](REQUESTS.md) | Every user request, verbatim, dated, with an id (`R-nnn`) and its status | a request arrives |
| [PLAN.md](PLAN.md) | The build plan by phase, with live status | a phase starts, finishes or changes |
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the system is put together and why; component contracts | the design changes |
| [DECISIONS.md](DECISIONS.md) | Decision records (`D-nnn`): context, options, choice, reason | a non-trivial choice is made |
| [CHANGELOG.md](CHANGELOG.md) | What changed on disk and on the machine, newest first | files or machine state change |
| [TESTS.md](TESTS.md) | Test runs and their real outcomes, including failures | a test is run |
| [SYSTEM.md](SYSTEM.md) | The machine: hardware, installed software, paths, ports | the environment changes |
| [MODEL_SELECTION.md](MODEL_SELECTION.md) | LLMDyno evidence for the model and harness choice | benchmarks finish |
| [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) | Assumptions made without asking, and questions waiting on the user | an assumption is made or resolved |

Conventions

- Ids are permanent: `R-001` (request), `D-001` (decision), `T-001` (test run). Cross-reference them.
- Dates are absolute (`2026-11-29`), times are local (IST).
- Failures are recorded as failures. An entry is never rewritten to look better; a fix gets a new entry that points back.
