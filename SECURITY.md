# Security

Tharavu Labs runs an AI agent next to your data and your credentials. This page says what it protects, how, and
where the limits are. [ledger/ARCHITECTURE.md](ledger/ARCHITECTURE.md) has the full design.

## What is protected

| What | How |
|---|---|
| **Credentials of your data sources** | Encrypted (AES-256-GCM) in a vault outside the agent's reach. The key is kept by the operating system for your user: DPAPI on Windows, the login Keychain on macOS, the Secret Service keyring on Linux. On a Linux machine with no keyring the key is a file only your user can read, which is weaker; `tharavu doctor` says which applies. |
| **API keys of model providers** | Encrypted on every system: on Windows by LLMDyno's store (DPAPI, for your Windows user); on macOS and Linux in the same vault as the credentials above, and handed to LLMDyno in memory for the one call that needs it (`llmdyno.session_keys`): LLMDyno writes nothing. A key you add in LLMDyno's own dashboard stays with LLMDyno, which since 0.7 keeps keys in the Keychain or the Secret Service (a file only you can read where there is neither). While a chat runs on a cloud model the key exists in one more place: the environment of the logging proxy's container. It is never in the agent's sandbox, a file the agent can read, an event or a log. |
| **The agent** | Runs in a Docker container on an internal network: no internet, no route to your databases or your computer. It sees one workspace folder and its own home. It reaches data only through the gateway's commands, which have no call that returns a secret, and which refuse writes to your sources. |
| **Everything the gateway returns** | Scrubbed of every stored secret, and of host and login names in error messages. |
| **The Studio** | Answers on this computer only. Remote use is opt-in, through your own Tailscale network, for the owner of the machine's Tailscale account. A second opt-in, `lan_access`, lets devices on this computer's own network in **with no login**: for a home network you trust only. Requests that name another host or come from another site's page are refused either way. |
| **Plugins** | Nothing runs until you enable it; a plugin whose code changed is held back until you enable it again; nothing is loaded from a workspace, so the agent cannot install one. |

## What it does not protect against

- **Anyone who can run programs as your user.** What the operating system keeps for you, any of your programs can
  ask for. The vault protects files at rest; the sandbox is what keeps the agent away from them.
- **A plugin you enable.** It runs inside the gateway with the gateway's rights. Read it first.
- **A cloud model provider.** With a cloud model, your conversation and the data the analyst reads are sent to that
  provider. The Studio says so where the model is chosen. With a local model nothing leaves the computer.
- **Power BI files with their own queries or scripts.** The Studio asks before opening one; if you allow it, Power
  BI Desktop runs what the file contains.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting on this repository
(Security → Report a vulnerability). You should hear back within a week. Say what you found, how to reproduce it
and what an attacker gains. Fixes are released as a new version with a note in the changelog; you are credited
unless you prefer otherwise.

Things that are especially worth reporting: a way for the agent to read a credential or a key, to reach the network
or a path outside its workspace, to write to a data source, to enable or change a plugin, or a way for a web page
to make the Studio's API act.
