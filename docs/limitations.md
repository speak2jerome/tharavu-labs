# Known gaps

Back to the [README](../README.md).

See [ledger/OPEN_QUESTIONS.md](../ledger/OPEN_QUESTIONS.md). The ones worth knowing before relying on it:

- **A loosely worded question can get a confident wrong number.** In testing, "How are we doing?" took three
  attempts and two changes to the platform before its figures were right. When a measure matters, write its
  definition down once (a note on the table under **Data**, or "remember that …"); the analyst then uses it in
  every chat. Read the *Read as* line and the note under an answer.
- **macOS and Linux are tested by machines, not yet by a person.** Every push runs the tests on both and the
  installed package's start, vault and start-at-sign-in on both; on Linux also the whole suite in the real sandbox
  on Docker Engine, and a real model on the CPU answering a checked question end to end; on an Intel Mac with
  Colima the whole suite in the real sandbox. The first runs found ten defects in the product, all fixed. What
  no hosted machine has: a GPU, so no large model has run on either and Metal is untried; a Mac with Apple
  silicon and Docker (those runners cannot run a virtual machine), Docker Desktop on a Mac, a desktop session,
  LibreOffice, or a keyring that asks for a password. Expect rough edges; `tharavu doctor` is the place to start.
- **Two cloud providers were tested with real accounts**, end to end (an analysis with a chart, a picture, a
  workbook, a long report, a deck, the limit of one request, the provider's budget, and back to the local model):
  **OpenAI** (GPT-6 Luna) and **Anthropic** (Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5). The others (Gemini,
  Bedrock, Foundry, Vertex, DeepSeek, Kimi …) were tested against a stand-in: the key handling, pricing and limits
  are the same code, but whether each provider's endpoint accepts exactly what is sent is not proven; the two real
  ones each refused something no stand-in had. Give a new provider a small budget and run one chat before relying
  on it. What a chat cost is worked out here from the tokens the provider reports and the prices you entered; the
  provider's own usage page is the authority. The effort setting is not passed to Claude's current models.
- **A table that lists the same thing twice can double a total.** The data map now warns when a key repeats ("keep
  one row per key before anything joins to it"), and both models tested then chose the latest row. Which row is
  the right one is still a judgement: write it down once as a dataset under **Metrics**.
- One chat works at a time; others wait. The waiting list is lost if the runtime is stopped.
- Connections are read-only; there is no approval flow for write access.
- Schedules run only while Tharavu Labs is running. E-mail delivery is tested against a local test server, not
  a real mail provider.
- Web pages are untrusted text. Lookups can be switched off or limited to sites you list.
- The Studio is designed for a desktop window. On a phone (through Tailscale) it becomes one column: the chat,
  with the conversations list and the panels opening over it. That layout was checked in a browser's phone
  emulation, not on many phones. With remote access on, any device signed in to your Tailscale account is
  treated as you.
