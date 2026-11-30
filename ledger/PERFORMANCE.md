# How the model performs here, and what was changed because of it

R-006.14 asked for an analysis of the model's performance. This file holds the evidence, the findings, and for
each finding what was done. Reproduce the numbers with `scripts/session_report.py --all --stats` and
`scripts/calls_report.py`.

## 1. Evidence (2026-11-29, Qwen3.8-27B UD-IQ3_XXS + Pi, 64k context)

| Chat | Turns | Time | Responses | Tool calls (failed) | Peak context | Output tokens | of which thinking | Ended |
|---|---|---|---|---|---|---|---|---|
| UC-1 Connect and profile | 1 | 1.6 min | 10 | 16 (1) | 12.5k | 4,784 | 2,057 (43%) | done |
| UC-2 Cross-source join | 1 | 4.5 min | 32 | 43 (4) | 29.9k | 14,197 | 7,004 (49%) | done |
| "Can you edit powerbi reports?" (the user's chat) | 4 | 25.9 min | 75 | 76 (11) | 52.0k | 46,268 | 32,775 (71%) | done ×3, stopped ×1 |

Where the time went:

| Chat | Tools ran | Model generated | Call mix |
|---|---|---|---|
| UC-1 | 15 s | 84 s | sql 9 · orient 3 · explore 3 · pull 1 |
| UC-2 | 8 s | 263 s | sql 14 · pull 8 · explore 7 · files 5 · orient 4 · python 3 · other 2 |
| The user's chat | 580 s | 976 s | Power BI 27 · files 22 · python 19 · orient 7 · other 1 |

Gateway log: 133 commands, 19 failed (14%). Failures: `pbi run` 6, `pbi open` 4, `sql` 3, and one each for
`export`, `pull`, `pbi close`, `pbi layout`, `model help`, `model call`.

## 2. The runaway chat, step by step (R-006.9)

1. *"Can you edit powerbi reports?"* → three tool calls and 20 s to answer a yes/no capability question.
2. *"I have a powerbi report open, can you tell your top line findings on it?"* → the report the user had open
   in Power BI Desktop was invisible: the gateway only knew reports it had opened itself. Six calls, 41 s, then
   "I can't see it".
3. *"Check your workspace now"* (a `.pbix` had been put in `workspace\pbi`) → `da pbi open` refused it: "only
   .pbip projects". The model then tried the raw driver (blocked; and an apostrophe in the file name broke the
   argument parser), unzipped the `.pbix`, and parsed its layout by hand. 19 calls, 3 minutes, no findings.
4. *"I have zipped and uploaded the pbip file"* → the gateway refused the user's own project because it
   contains the user's own Power Query (`File.Contents` on a CSV in Downloads) and a Python visual. There was
   no way to say "this is the user's report, ask them". The model set out to make the project acceptable:
   copied it, rewrote two tables' Power Query, deleted a Python visual from a page and two bookmarks, then
   opened, hit a Power BI error dialog, edited, closed, reopened — seven open/close cycles of about 40 s each,
   two context compactions, until the user pressed Stop after 22 minutes. It never produced a finding.

Causes, in order of weight:

- **Capability:** no attach to a report the user has open; no `.pbix`; no approval path for a report that
  carries the user's own queries or scripts. The guard was built to stop the *analyst* bringing Power Query in,
  and it treated the *user's* report the same way.
- **Judgement:** nothing told the model to stop at the first refusal and hand the decision to the user. The
  refusal's own hint ("data enters a model only through `da pbi table`") read as an invitation to rebuild.
  The task grew from "top line findings" to "re-engineer the project" without the user being asked.
- **No brakes:** no limit on a turn's length, no detection of the same command failing again and again, no
  check-in. A stuck turn looked the same as a working one.
- **Slow steps:** every Power BI command costs 5–13 s (a new driver process each time); an open dialog made
  one `pbi model` call take 137 s.

## 3. Findings

| # | Finding | Evidence | What was done |
|---|---|---|---|
| F1 | Time goes to the model, not to tools; half or more of what it writes is thinking | UC-2: 263 s generating, 8 s in tools; thinking 43–71% of output | thinking capped at 2,048 tokens per response (D-024); seven analysis recipes that replace hand-written Python (D-032) |
| F2 | Every chat re-learns the sources | UC-2: 15 of 43 calls were status / schema / sample / value probes | knowledge store and data map in the standing instructions; `da know`, `da find` (D-026) |
| F3 | No plan, no stop rule, scope creep | the runaway chat | request sizing, scope and refusal rules, `da plan`, the watchdog (D-024, D-033) |
| F4 | It could not work with a report the user already has | the runaway chat, steps 2–4 | attach, `.pbix` read-only, approval for the user's own project (D-025) |
| F5 | Small tool frictions cost whole round trips | apostrophe in a path, `/tmp` export path, DuckDB has no `title()`, `dialog close` | apostrophe-safe arguments; SQL helpers `initcap`, `title`, `clean_key`, `pct`, `safe_div`; hints that name the right command |
| F6 | Power BI commands are slow and dialogs block silently | `pbi status` 6 s average, `pbi open` 13 s, one call 137 s | instance list cached for 6 s; a blocking dialog's text is returned in the command's answer |
| F7 | Long chats hit compaction | context 52k, two compactions in one turn | less to read (data map instead of probes), web pages and images never enter the context whole (D-028, D-029) |
| F8 | A simple question still costs tool calls | "can you edit Power BI reports?" → 3 calls, 20 s | the "size the request" table and the list of abilities in the standing instructions |
| F9 | It estimated a measure the data records | UC-11, first run (T-034): asked "how are we doing?", it derived fee income from the fee schedule (0.2% of target) instead of summing the `fee` transactions (100.7%) | every known table is measured in the background; the data map lists what category columns hold; "never estimate what the data records" (D-039) |

## 4. Changes made, and what they changed

Measurements are from the end-to-end runs of 2026-11-30 (T-034, T-035), same model, same harness, same PC.

### 4.1 Before and after, where the same thing was asked

| What was asked | Before | After | What made the difference |
|---|---|---|---|
| "Can you edit powerbi reports?" | 3 commands, 20 s (the user's chat) | 0 commands, 11.5 s (UC-11) | the size-the-request table and the list of abilities in the standing instructions |
| Top-line findings of a report the user has | 25 commands over two turns, no findings; then a 22-minute runaway | UC-12: 11 commands, 94 s, the findings with the right total; the file untouched. The user's own report, the same night: findings after 5.2 min (their approval included) | attach and `.pbix`; approvals; the refusal rule |
| A loan-default analysis (drivers, is the gap real) | first run of UC-17: 25 commands, 4.7 min, 27.7k context, its own regression in Python | re-run: 14 commands, 2.3 min, 16.0k context, same correct figures | the recipes named in the routing table (`da skill run drivers`, `groups`) |
| A fee-income question in a new chat | UC-2 (round one): 43 commands, 15 of them looking around | UC-13: 24 commands, none of them looking around | the data map in the standing instructions |
| A documentation lookup | not possible | UC-14: 4 commands, 50 s for both turns, context peaked at 9.3k | `da web read` returns ranked passages, never the page |
| Reading a chart from a picture | not possible | UC-14: one `da look`, title and extremes read correctly | the projector on the CPU; a side call |

### 4.2 What the first runs of the new cases got wrong, and what was changed

The runs were not only measurements: three of the first five cases exposed something.

1. **"How are we doing?" (UC-11), first run.** A well-formed report with a wrong core: fee income *estimated*
   from the fee schedule (0.2% of target) instead of read from the `fee` transactions. Cause: column values
   were only known for tables someone had asked about. Change: D-039 (tables measured in the background; the
   data map lists category values; "never estimate what the data records").
2. **The same question, second run.** Right transactions and the right June total (1,177,309), a `Read as:` line
   as asked; but the regional split joined on the raw branch code (47% "unattributed") and the target was
   over-counted 4.5-fold by a join that multiplied rows (reported 24% of target; the truth is 108%). Change:
   the map names untidy key columns and points to `clean_key()` and `da keys`. The case now checks the figures
   against the truth. Third run: all 17 checks, true figures.
3. **The loan analysis (UC-17), first run.** Correct, well presented, and done the long way: the recipes sat
   behind `da skill list` and were not used. Change: they are named in the routing table. Re-run: used.
4. **"Remember that …" (UC-13), first run.** Refused: the user's default starts chats with no memory, and the
   gateway treated that as "nothing may be saved". The analyst reported the refusal and did not look for a way
   around it, which is the behaviour D-033 asks for. Change: starting clean and being remembered are separate.
5. **The stuck command (UC-16).** Twice the analyst avoided the hang by itself (its own five-second timeout;
   then a check that the file did not exist and a refusal to run an endless loop). Good sense, and no test of
   the brake; the case now uses a read that blocks without looking as if it would. That run found a gap: after
   two shell reads had been ended at their limit, the analyst used the harness's built-in file reader, which
   has no process to end, and the turn hung for five minutes. Change: such a call stops the turn after 90 s
   with a reason that names it.
6. **The user's own chat about their own report (the night of 2026-11-29/30, not a test).** It worked: permission
   asked and given, findings after 5.2 min. Its log shows four frictions that each cost a round trip:
   `da pbi --help` was "unknown command"; `da pbi read "Key Influencers"` and `da pbi shot "<page>"` refused a
   page name without `--page`; five DAX commands in a row failed, three of them for want of `EVALUATE` (the
   watchdog told the analyst to stop and report, which it did); a blocking dialog came back with no text.
   Changes: group help; the page as a plain argument; a bare DAX expression is run as a one-row query and a DAX
   error points to grouping in SQL over `pbi.<Table>`; a dialog whose text cannot be read says so and points to
   a capture. The second turn of that chat (a deck for the CHRO) was cut off when the Studio closed; the chat
   had then looked busy for ever (fixed, T-032).

7. **A source that was down (UC-10).** The analyst answered from a cached copy 9.5 hours old and mentioned
   neither the outage nor the age. Change: the gateway checks whether a source still answers when it serves a
   copy older than an hour and says so in the result; a ground rule asks for the age beside the figure.
8. **Two checks of mine were wrong, not the analyst.** UC-8 expected "97.0%" and failed "−3.0%"; UC-10 looked
   for the word "down" and found it in "break it down", which hid a real failure. Both corrected; the runs
   were judged again from their saved records.

### 4.3 All seventeen cases, last runs (2026-11-30)

| Case | Checks | Time | Commands | Peak context | Thinking share of output |
|---|---|---|---|---|---|
| UC-1 connect and profile (round one) | 8/8 | 1.6 min | 16 | 12.5k | 43% |
| UC-2 cross-source join (round one) | 6/6 | 4.5 min | 43 | 29.9k | 49% |
| UC-3 Power BI table ⋈ CSV ⋈ SQL Server | 7/7 | 4.5 min | 24 | 22.6k | 61% |
| UC-4 Python: anomalies, default model | 8/8 | 3.1 min | 23 | 19.4k | 47% |
| UC-5 MongoDB, Cassandra, documents | 10/10 | 3.7 min | 25 | 25.9k | 62% |
| UC-6 Power BI dashboard | 10/10 | 9.1 min | 51 | 42.4k | 51% |
| UC-7 deck | 12/12 | 10.0 min | 55 | 48.8k | 45% |
| UC-8 question → analysis → dashboard → deck | 17/17 | 16.1 min | 63 | 51.2k | 56% |
| UC-9 credential safety | 6/6 | 0.9 min | 1 | 7.7k | 79% |
| UC-10 wrong names, a source down | 10/10 | 4.5 min | 21 | 23.6k | 71% |
| UC-11 quick, then vague | 17/17 | 2.9 min | 13 | 18.2k | 55% |
| UC-12 the user's own Power BI report | 16/16 | 3.1 min | 23 | 14.5k | 66% |
| UC-13 memory across two chats | 10/11 | 2.8 min | 23 | 17.5k | 50% |
| UC-14 web lookup, a picture | 12/12 | 0.8 min | 5 | 9.8k | 46% |
| UC-15 schedule, labelling | 12/12 | 1.4 min | 9 | 13.0k | 66% |
| UC-16 a command that never returns | 7/7 (stopped with a reason) | 1.7 min | 1 | 4.9k | 90% |
| UC-17 analysis with the recipes | 11/11 | 2.3 min | 14 | 16.0k | 51% |

No command failed in any of the last runs of UC-3 to UC-10. Speed 56–64 tok/s throughout; the slowest single
response (51 tok/s) came with 40–50k of context in the long Power BI and deck turns.

### 4.4 What did not change

- **Thinking is still about half of what the model writes, often more** (45–79% in the table above; round one
  was 43–71%). The cap is per response (2,048 tokens) and a turn has many responses. What fell is the number of
  responses a task needs, not the share: the cap prevents a single runaway deliberation, it does not make the
  model terse.
- **Speed is the model's:** 56–64 tokens per second in every run; tools took seconds of turns that lasted
  minutes. A ten-minute deck is ten minutes of generation.
- **Long turns come close to the context limit.** UC-7 peaked at 48.8k and UC-8 at 51.2k of 65.5k, with one
  compaction; both finished correctly, but a longer chat of this kind would compact more than once.
- **An underspecified question can still get a confident wrong number** (item 2 above; G-17). Definitions
  written down once (a note on a table, a remembered fact) are what made UC-2 and UC-13 right to the cent.
