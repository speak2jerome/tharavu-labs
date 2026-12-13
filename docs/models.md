# Models

Local models through LLMDyno, cloud models when a task needs one. Back to the [README](../README.md).

## A local model that fits

The analyst runs on a model on this computer unless you choose otherwise. Choosing one used to mean guessing
whether a file, at the context size you need, fits your graphics card. [LLMDyno](https://github.com/speak2jerome/llmdyno)
takes the guessing out:

- `llmdyno setup` installs a llama.cpp build for this machine (CUDA, Metal, Vulkan or CPU), and `llmdyno doctor`
  reports the GPU, its memory and the system's.
- **Before anything is downloaded** it reads a model file's header from Hugging Face and projects the memory it
  needs on the card and in system memory, with the settings you plan to use (`llmdyno estimate`; in the Studio,
  **Models → Will it fit**). The verdict is *fits*, *tight*, *spills into system memory* (slow) or *does not
  fit*, with the need at several context sizes beside it, so you can see what a smaller context or quantisation
  would change.
- It downloads the file (resumable, checksum-verified), runs it with llama.cpp, and can benchmark models against
  each other as agents. The default model here was chosen that way ([Model and harness](#model-and-harness)).
- **It picks the fast way to run the model** (LLMDyno 0.9 or later; 0.8 could replace a running model with a slow
  layout). A model with a built-in draft head (every Unsloth quant of Qwen3.8-27B and Qwen4-35B-A3B) drafts tokens
  with it, and llama.cpp checks every one, so answers are unchanged. A mixture of experts that doesn't fit keeps its
  experts in system memory with a cache of the busiest on the card. The Studio uses whatever LLMDyno chooses. On a
  16 GB RTX 5080 this took Qwen3.8-27B from 60 to 118–136 tokens a second, and Qwen4-35B-A3B from 83–86 to 150–160
  (on llama.cpp b13171). The cost is that the mixture of experts reads long prompts at about 600–700 tokens a
  second, so a new chat's first turn (the harness's ~15k-token instructions) takes about 25 seconds before the
  answer starts ([the measurements](evidence/model_selection/2026-12-13_local_speed.md)).

## The Models panel

**Models** is where you choose what the analyst runs on.

- **On this computer:** search Hugging Face for a model, see whether a file fits your graphics card *before*
  downloading it, download it, and set how it runs (context size, layers on the card, memory precision, thinking,
  sampling). The panel checks the fit with the settings in the form.
- **Cloud models:** add a provider with your own API key, then the models of it you want, each with its context
  window, longest answer, reasoning effort and prices. Providers: Anthropic, OpenAI, Google Gemini, DeepSeek,
  Moonshot (Kimi), Z.ai (GLM), Qwen, MiniMax, xAI, Mistral, OpenRouter, Groq and others; Amazon Bedrock, Microsoft
  Foundry and Google Vertex AI through their OpenAI-compatible endpoints; a LiteLLM proxy or any compatible
  endpoint; Ollama and LM Studio when they are running here.
- **Keys** are stored encrypted and never shown again. The analyst never sees one: the key is added to requests
  by a proxy outside its sandbox.
- **Spend:** every answer from a priced model is counted. Limits per provider, per day and per request are
  enforced; at a limit the analyst is told to wrap up, and beyond it requests are refused.
- **Per conversation:** a chat runs on the default model or one of its own (the chip under the message box).

The same from a terminal, with the key taken from a file or an environment variable so that it is never typed,
pasted or left in the shell's history:

```
tharavu provider add openai --key-file keys.ini --key-name OPENAI_API_KEY --budget 5
tharavu provider test OpenAI                     # does it answer, and how many models does it list
tharavu provider models OpenAI --like luna       # the ids it serves
tharavu model add OpenAI gpt-6-luna --name "GPT-6 Luna" --ctx 200000 --max-output 16000 --price-in 0.10 --price-out 0.50 --price-cached 0.01
tharavu provider                                 # every provider: key stored or not, spent, budget
tharavu provider budget OpenAI --budget 10       # requests are refused once this much has been spent
tharavu provider key OpenAI --key-env OPENAI_API_KEY   # replace the key
tharavu provider header Anthropic --header anthropic-workspace-id=wrkspc_…   # a header that is not a secret (see below)
tharavu model                                    # every model, its provider and prices
```

The key file is read once and the key goes into the encrypted store (on macOS and Linux: the vault); the file is
yours to delete afterwards. A model
with no price is not counted and no limit applies to it, so give one (per million tokens) when you add a model the
catalogue does not know.

**Claude (Anthropic).** Tested with Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5. Three things to know:

- *A key that works across workspaces* is refused by Anthropic unless each request names the workspace. Use a key made
  inside a workspace, or give the provider the header `anthropic-workspace-id` (the provider's form in the Studio, or
  `tharavu provider header`). Extra headers are for what is not a secret; a key is refused there.
- *These models decide how much to think by themselves* (adaptive thinking) and refuse a thinking budget. LLMDyno's
  proxy (from LLMDyno 0.7) asks Anthropic's model list which models these are, turns the harness's budget into
  adaptive thinking, and sends the model's **effort** setting (minimal to max) with each request.
- *They sign their reasoning and want the conversation back unchanged.* The analyst's standing instructions therefore
  stay as they were when a conversation began, and what changes later (a definition you edit, something remembered, a
  new source) is passed on with your next message; the Studio says so when it happens. If Anthropic refuses a
  conversation's history all the same, LLMDyno's proxy sets the model's private notes aside and sends the request
  again (and the Studio does too, if it ever reaches it).

## Model and harness

The model new chats run on is chosen under **Models** (or with `tharavu use "<model>"`); the default agent harness
is stored in `state/settings.json` (`tharavu use "<model>" --harness opencode`).

**A harness per chat.** A chat can run on another harness than the default: Pi, OpenCode or Qwen Code, in
*New conversation* or in the chat's menu under the message box. A harness's sandbox image is built the first time
a chat uses it (a few minutes, once). Each harness keeps its own history of a chat, so when a chat changes harness
part-way, the one taking over is handed the questions and answers of the turns it did not run (not the commands
and their output; the files are in the workspace), and the chat says so. In the benchmarks on this machine
([MODEL_SELECTION](../ledger/MODEL_SELECTION.md)) Pi was the fastest and the most to the point, Qwen Code wrote the
most thorough analyses and was the slowest (it checks its own charts), and OpenCode was in between. Qwen Code's own
memory is switched off in the sandbox: the Studio's memory does that job.

On the machine this was built on, both defaults came from an LLMDyno benchmark plan (see
[ledger/MODEL_SELECTION.md](../ledger/MODEL_SELECTION.md)); to re-run that selection after benchmarking other models,
in a checkout ([A checkout of this repository](development.md#a-checkout-of-this-repository)):

```sh
python scripts/select_runtime.py --dry
```

Without `--dry` it saves the winner; `--profile <id> --harness <id>` sets one by hand. LLMDyno's own dashboard
(`llmdyno serve`, <http://127.0.0.1:8777>) has the detailed results. To open it from another device on your home
network: `llmdyno serve --host 0.0.0.0 --trust private` (LLMDyno 0.7) lets devices on private networks in without its
token; without `--trust`, `llmdyno token --link` prints a sign-in link. LLMDyno's data, the models and llama.cpp are
in LLMDyno's folder, which `tharavu where` shows: `%LOCALAPPDATA%\LLMDyno` on Windows,
`~/Library/Application Support/LLMDyno` on macOS, `~/.local/share/llmdyno` on Linux, or the folder `LLMDYNO_DATA`
names. (On the PC it was built on that is `C:\LocalDA\llmdyno`, from before it was a package; a folder there is
used where it exists.)
