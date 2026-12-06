# Model and harness selection (LLMDyno)

R-001: "Use LLMdyno for choosing the right agent and harness for my system specs."
Everything here comes from LLMDyno 0.6.3 on this machine. Status: **chosen** (section 5), from 24 benchmark
runs on this PC (section 4).

## 1. What LLMDyno detected

RTX 5080 16 GB (CUDA 13.4, driver 616.64), Ryzen 9 9900X3D 12c/24t with AVX-512, 62 GB RAM, Docker 29.6.1.
Its notes: models up to about 13 GB of weights fit fully on the GPU with a 64k context; on Windows the NVIDIA
driver spills into shared memory instead of failing when VRAM runs out (5–20× slower, silently).

About 2.3–2.6 GB of VRAM is already used by the desktop, leaving **~13.3 GB**.

## 2. What LLMDyno's RTX 5080 reference data says

Bundled sample (`plan_sample_round1`): 15 configurations × 5 agentic tasks, Pi harness, one iteration.

| Rank | Configuration | Score | Correct | tok/s | Peak VRAM | Data task (`t4_data_ml`) |
|---|---|---|---|---|---|---|
| 1 | GPT-6 Luna (cloud reference) | 94.3 | 100% | 181 | — | 93.7 |
| 2 | Qwen3.8-27B UD-Q3_K_XL | 90.9 | 100% | 53 | 15.3 GB | 88.5 (100% correct) |
| 3 | Qwen3.8-27B UD-IQ3_XXS | 90.7 | 96.8% | 60 | 14.9 GB | 83.4 |
| 4 | Qwen3.8-27B UD-Q2_K_XL | 90.1 | 99.1% | 63 | 13.6 GB | 85.0 |
| 5 | Qwen3.6-35B-A3B MXFP4 (experts on CPU) | 89.0 | 97.1% | 75 | 15.1 GB | 86.2 |
| 6 | Gemma 4 26B-A4B UD-Q3_K_XL | 87.2 | 94.8% | 143 | 15.2 GB | 80.8 |
| 7 | Qwen3.6-35B-A3B UD-IQ3_XXS | 86.6 | 88.9% | 163 | 14.9 GB | 84.9 |
| 9 | Gemma 4 12B Q8_0 | 80.6 | 94.7% | 55 | 15.5 GB | 72.3 |
| 10 | Qwen3.5-9B Q8_0 | 72.0 | 77.1% | 81 | 13.1 GB | 54.5 |
| 12 | gpt-oss-20b MXFP4 | 48.5 | 33.1% | 178 | 14.8 GB | 26.8 (0% correct) |
| 13–15 | Gemma 4 E4B / E2B | 40–43 | 23–29% | 110–187 | 5–9 GB | ~20 (0% correct) |

Reading: the Qwen3.8-27B family is the strongest local option and the quant barely matters (0.8 points across
three quants). Models of 12B and under, and gpt-oss-20b, are not usable for agentic data work. The sample was
measured with a free GPU and context sizes up to 128k; this desktop has less free VRAM, so the profiles need
re-fitting (next step). The sample covers only the Pi harness, so it says nothing about harness choice.

## 3. Fit on this machine

See D-004 for the full table (`llmdyno estimate`). Shortlist — all three fit without spilling:

| Profile | Context | GPU need | Headroom | Download |
|---|---|---|---|---|
| Qwen3.8-27B UD-IQ3_XXS | 64k | 12.8 GB | 0.8 GB | 10.2 GB |
| Qwen3.8-27B UD-Q2_K_XL | 64k | 11.9 GB | 1.7 GB | 9.3 GB |
| Qwen3.6-35B-A3B UD-IQ3_XXS | 48k | ~13.2 GB | ~0.1–0.4 GB | 12.3 GB |

## 4. Benchmark on this machine

LLMDyno plan `plan_10d9761e45` "Local DA selection 2026-11-29": 3 profiles × 4 harnesses × 2 benchmarks, one
iteration each = 24 runs, all finished (19:03 to about 21:40, some 2½ hours). The benchmarks:

- `t4_data_ml` (LLMDyno's own): a messy data pipeline, analysis and a churn model; 22 hidden tests.
- `da_branch_analytics` (written for this project, `bench/`): branch analytics across three systems with a messy
  reference file, anomalies and a findings note; 15 hidden tests. Validated before use (T-004).

Hidden tests passed, `da_branch_analytics` + `t4_data_ml` (wall time for the two tasks together):

| Profile | Pi | Qwen Code | OpenCode | Crush | Tests passed, all harnesses |
|---|---|---|---|---|---|
| Qwen3.8-27B UD-IQ3_XXS, 64k | **15/15 + 22/22** (15.4 min) | 15/15 + 21/22 (17.0 min) | 15/15 + 20/22 (11.8 min) | 15/15 + 22/22 (17.9 min) | 145 of 148 (98%) |
| Qwen3.8-27B UD-Q2_K_XL, 64k | 15/15 + 20/22 (19.0 min) | 15/15 + 21/22 (23.8 min) | 15/15 + 21/22 (7.7 min) | 7/15 + 19/22 (14.4 min) | 133 of 148 (90%) |
| Qwen3.6-35B-A3B UD-IQ3_XXS, 48k, 3 expert layers on CPU | 14/15 + 19/22 (4.8 min) | 13/15 + 0/22 (4.1 min) | 6/15 + 6/22 (5.1 min) | 11/15 + 21/22 (6.9 min) | 90 of 148 (61%) |

LLMDyno's final score (correctness, instruction following, code quality, efficiency), same grid:

| Profile | Pi | Qwen Code | OpenCode | Crush | Speed | Peak VRAM |
|---|---|---|---|---|---|---|
| 27B IQ3_XXS | **89.8** | 87.1 | 84.9 | 85.9 | 51–59 tok/s | 14.3–15.3 GB |
| 27B Q2_K_XL | 84.4 | 86.1 | 86.0 | 71.0 | 53–62 tok/s | 13.6–13.8 GB |
| 35B-A3B IQ3_XXS | 89.7 | 54.6 | 53.1 | 83.0 | 131–155 tok/s | 14.0–14.5 GB |

Peak VRAM is for the whole card, including the 2.3–2.6 GB the desktop uses.

What the numbers say:

- **Model.** The 27B at IQ3_XXS is the only configuration that is right almost everywhere: 98% of hidden tests
  across four different harnesses, and every one of them with Pi. The smaller quant (Q2_K_XL) is a little
  weaker and no faster. The 35B mixture-of-experts model is 2.6× faster and does well with Pi, but falls apart
  with two of the four harnesses (0/22 and 6/22 on the pipeline task): it is fast and brittle.
- **Harness.** Pi is the best or within two points of the best for every model, and the only harness with no
  bad result (mean 88.0, against 80.0 for Crush, 75.9 for Qwen Code, 74.7 for OpenCode). Qwen Code filled the
  64k context on two runs; Pi's peak was 47k.
- **Agreement with LLMDyno's reference data** (section 2): same order of the three models.

Limits of this evidence, stated plainly:

- One iteration per cell. A difference of one hidden test (14/15 against 15/15) is within noise; the pattern
  across harnesses is not.
- The PC was in use while the plan ran: this project's test suites, the six test databases and Power BI Desktop
  were running at times. That affects wall times (the efficiency part of the score) and explains the two runs
  LLMDyno flagged as spilling out of VRAM (27B IQ3_XXS + Crush on `t4_data_ml`; 27B Q2_K_XL + Qwen Code on
  `da_branch_analytics`). Their speed barely dropped (53 tok/s), so the spill was brief. It does show that a
  27B model with a 64k context has little VRAM to spare on this card when other programs use the GPU.
- The benchmarks measure agentic data work with files and Python. They do not measure this product's own tools
  (`da`, Power BI, decks); that is what the end-to-end use cases in [TESTS.md](TESTS.md) are for.

## 5. Choice

**Qwen3.8-27B UD-IQ3_XXS with a 64k context (LLMDyno profile `prof_38ed5ac4e8`), driven by the Pi harness.**

Rule applied (`scripts/select_runtime.py`): a pair qualifies if all its runs finished and it passed at least 90%
of the data-analyst benchmark's hidden tests; qualifying pairs are ranked by LLMDyno's final score; pairs within
one point are a tie, broken first by hidden tests passed and then by speed. The 27B + Pi (89.8, 37 of 37 tests)
and the 35B-A3B + Pi (89.7, 33 of 37 tests) tie on score; correctness decides. For an analyst a wrong number
delivered quickly is worth less than a right one that takes a few minutes longer.

Alternative kept available: **35B-A3B IQ3_XXS + Pi** (`prof_e4b5483f57`), when speed matters more than the last
few points of reliability: about 145 tok/s against 56. Switch with
`.venv\Scripts\python.exe scripts\select_runtime.py --profile prof_e4b5483f57 --harness pi` and restart the
runtime. Do not use it with another harness.

Still to confirm in use: VRAM headroom with Power BI Desktop open next to the model (see the end-to-end runs).

## 6. Qwen 4 against the chosen model (2026-12-06, R-021)

**Fit** (`llmdyno estimate`, 64k context). Qwen 4 comes in one size, `Qwen4-35B-A3B`: a mixture of experts with
56B parameters in all (256 experts, 41 layers) and a very small cache (10 MB per 1,000 tokens). No quantisation
fits the RTX 5080 whole; with some experts' weights on the CPU (64 GB of RAM):

| Quantisation | Download | Expert layers on the CPU | GPU need | Verdict |
|---|---|---|---|---|
| UD-IQ2_M | 26.6 GB | 9 | 12.5 GB | fits |
| UD-IQ3_XXS | 28.7 GB | 14 | 12.7 GB | fits (9: tight) |
| UD-Q3_K_XL | 30.9 GB | 20 | 11.7 GB | fits (14: tight) |
| UD-IQ4_XS | 32.0 GB | 20 | 11.6 GB | fits (14: tight) |
| UD-Q4_K_XL | 36.2 GB | 26 | 11.5 GB | fits only with most experts on the CPU |

Benchmarked: IQ3_XXS with 14 expert layers on the CPU (`prof_2f3480578e`) and IQ4_XS with 20 (`prof_0cd58bbe2c`).
llama.cpp b12844 could not load Qwen 4 ("unknown pre-tokenizer type: 'qwen4'"); LLMDyno installed b13019, and
all three models ran on it.

**Benchmark.** Plan `plan_d63bc0fc39`: 3 models × Pi, OpenCode, Qwen Code × `da_branch_analytics`, `t4_data_ml`,
one iteration each, 18 runs, the six test databases stopped while it ran.

| | Qwen 4 IQ4_XS | Qwen 4 IQ3_XXS | Qwen3.8-27B IQ3_XXS (chosen) |
|---|---|---|---|
| Hidden tests passed | **110 of 111** | 108 of 111 | 109 of 111 |
| Churn model on the hidden labels (AUC; reference 0.871) | **0.867** (0.866–0.868) | 0.858 (0.840–0.870) | 0.848 (0.838–0.857) |
| Output quality, branch note and chart (of 25, mean of 3 harnesses) | 18.3 | 19.7 | 19.7 |
| Output quality, churn analysis and report (of 20, mean of 3) | **16.7** | 13.7 | 12.0 |
| Wall time, six runs | **43 min** | 48 min | 72 min |
| Generation speed | 66–76 tok/s | 73–81 tok/s | 49–60 tok/s |
| Peak VRAM (whole card) | **13.4–13.7 GB** | 14.5–14.9 GB | 14.3–15.1 GB |
| LLMDyno final score with Pi | **93.3** | 93.3 | 87.3 |

Output quality was graded by reading every run's deliverables against the raw data, not by the tests: insight,
accuracy, action, communication and chart for the branch note; method, data, drivers and report for the churn
work. Every run, with the reasons: `docs/evidence/model_selection/2026-12-06_qwen4_output_quality.md`.

What the reading showed:

- **The hidden tests do not separate the models** (108–110 of 111); the work does. The best churn analysis of the
  18 came from Qwen 4 IQ3_XXS + Qwen Code (the only run to compare model families, out-of-fold importances, a
  leakage caveat, hidden AUC 0.870); the best branch notes from 27B + Qwen Code and Qwen 4 IQ3_XXS + Qwen Code (both
  found that East's June target had been cut). The weakest churn reports were both 27B (a bare list of
  importances; untuned forests, 0.838–0.849).
- **Qwen 4 IQ4_XS is the steadiest**: every one of its churn models within 0.005 of the reference, no failed task
  requirement, the strongest mean on the modelling task, and the least VRAM.
- **The harness matters as much as the model.** Qwen Code wrote the deepest analyses for every model and was the
  slowest; Pi was the fastest and the thinnest. With Pi, the harness this product uses, the 27B wrote a better
  branch note (19 of 25 against 14–15) but took 6× as long on the churn task (25½ min against under 2).
- **Not seen in any run:** the root cause of East's decline (fee transactions fell 110 → 67 while the average fee
  held), and, in most, an explanation of June's revenue collapse (active customers 2,639 → 856).

Limits: one iteration per cell, so a single run can be luck (IQ3_XXS ranges from the best churn run to one that
left out the drivers section). The benchmarks measure agentic analysis with files and Python, not this product's
own tools (`da`, Power BI, decks); those need the end-to-end use cases before a switch.

**Not switched.** The runtime stays on Qwen3.8-27B until the user decides. Candidate: Qwen 4 IQ4_XS + Pi
(`prof_0cd58bbe2c`).

### 6.1 The product's own use cases on Qwen 4 IQ4_XS (2026-12-06, T-066) — did not pass; not switched (D-070)

The user: "yes, run the use cases and switch if they pass". UC-1 … UC-23 (every case that runs on the local model;
UC-24 … UC-27 test switching models and cloud limits) were run on Qwen 4 IQ4_XS + Pi through the Studio,
`scripts/run_usecases.py … --model Qwen4-35B-A3B-UD-IQ4_XS`, records `docs/evidence/usecases/UC-n@qwen4-35b-a3b-ud-iq4-xs.json`
(first runs of the six cases run twice: `docs/evidence/usecases/first-runs-2026-12-06-qwen4/`).

| | Qwen 4 IQ4_XS | Qwen3.8-27B (T-055, T-050) |
|---|---|---|
| Checks, first run of every case | 251 of 266 | 266 of 266 in the final records (its own first runs also failed some, mostly for platform faults since fixed) |
| Checks, after the six cases with failures were run again | 263 of 266 (UC-21 10/13, UC-8 16/17) | 266 of 266 |
| Wall time, 23 cases | **43 min** | 129 min |
| Tool calls | 370 | 669 |

The first run's 15 failures, read one by one:

- **Not the model (4):** UC-14's picture and the "image reading isn't loaded" notes in UC-8 — Qwen 4's vision projector
  had not been downloaded (`scripts/get_vision_projector.py` fetched `mmproj-F16.gguf`, 0.9 GB; UC-14 then 12/12); UC-6
  "0 visual commands" — a project of that name left by an earlier run was verified instead of built; on the run
  again it built five visuals, chained with `&&` in two commands, which the check counted as two (the check now
  counts the visuals; both models' UC-6 records judged again: 10/10).
- **Rounded, right (1):** UC-8 gave cost-to-income as whole numbers (West "50×" for 50.358); the check's tolerance is 0.6 %.
- **The model's (10), and on the run again:** UC-5 left out "in that period" (all-time Branch transactions, r 0.920
  against 0.911) — 10/10 again; UC-10 used a 16-minute-old cached copy of a source that was down and did not say so —
  10/10 again; UC-11 took "How are we doing?" as a question about the chat and did no work — 15/15 again; **UC-21
  failed both times the same way**: fee income without the `posted` filter (7,025,868, then 6,829,344 with `status <>
  'reversed'`, against 6,681,723), and the second time the answer called them "posted fee transactions".

**What no check caught, from reading the answers** (the 27B's answers to the same questions are exact and keep to
the data):

- UC-6 (run again): "North (1.57M vs 1.52M target) and West carry it, while Central is far below target all half
  (188k vs 233k)". North's target was 1,585,500 (it missed, 99.0 %), Central's 191,000 (98.5 %); neither 1.52M nor
  233k appears in any result the analyst saw.
- UC-8: South "was short in January and February — those two months account for the whole half-year shortfall; it
  ran above target from March onward". South missed March too (170,379 against 184,000); January and February are
  23.1k of its 29.5k shortfall.

**Verdict.** Qwen 4 is three times as fast and its work is mostly sound, but it checks less (UC-21's statuses, which
the 27B looked at first), and its commentary states figures and conclusions that are not in the data. For an analyst
whose numbers people act on, that is the wrong trade; the 27B stays.
