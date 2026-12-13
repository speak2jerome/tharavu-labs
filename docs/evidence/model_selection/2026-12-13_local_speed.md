# Why the local model was slow: measured on the RTX 5080 (2026-12-13, R-033)

**Machine:** RTX 5080 16 GB (960 GB/s), Ryzen 9 9900X3D, 64 GB DDR5, Windows 11. **llama.cpp** b13019 (cuda-13), the
build LLMDyno 0.7.1 installed. **Models** (Unsloth GGUF, downloaded 2026-12-06): Qwen3.8-27B UD-IQ3_XXS (dense, 65
layers, one MTP layer), Qwen4-35B-A3B UD-IQ3_XXS and UD-IQ4_XS (`qwen4exp`: 256 experts, 41 layers, one MTP layer,
a 20B n-gram table in the second shard).

**Method** (scratchpad `speedbench.py`): `llama-server` with the Studio's settings (`-c 65536 --parallel 1 -ngl all
--fit off -fa on -ctk q8_0 -ctv q8_0 --jinja`, no vision projector), then one request of a 600-token coding answer
from an empty context ("short") and the same after ~15k tokens of reference text ("deep"), each twice at the
profile's sampling (temperature 1.0, top-p 0.95, top-k 20) and once greedy. Generation and prompt speed from
llama.cpp's own timings; VRAM of the whole card from `nvidia-smi` (the desktop holds ~0.6 GB).

| Configuration | Short (tok/s) | Greedy | Deep | Prompt (tok/s) | Drafts accepted | Peak VRAM (MiB) |
|---|---|---|---|---|---|---|
| **27B as the Studio runs it** | 59.8 | 59.5 | 57.8 | 2,029 | – | 14,137 |
| 27B + MTP, 2 drafts | 120.3 | 121.8 | 101.2 | 2,033 | 83% | 14,953 |
| 27B + MTP, 3 drafts | 122.2 | 133.2 | 106.0 | 2,033 | 72% | 14,954 |
| **27B + MTP, 4 drafts** | **129.7** | 145.0 | **118.0** | 2,023 | 65% | 14,402 |
| Qwen 4 IQ3, 14 expert layers on the CPU (LLMDyno's fit) | 85.7 | 89.7 | 82.7 | 1,549 | – | 14,259 |
| Qwen 4 IQ3, 8 on the CPU | 101.8 | 106.8 | 97.1 | 2,201 | – | 15,789 |
| Qwen 4 IQ3, 8 on the CPU, `--load-mode none` | 106.7 | 107.9 | 98.0 | 2,786 | – | 15,567 |
| … and `-ot per_layer_token_embd=CPU` | 103.0 | 104.4 | 97.0 | 2,777 | – | 15,552 |
| Qwen 4 IQ3, 6 on the CPU | 103.0 | 104.2 | **58.5** (spill) | 2,582 | – | 15,838 |
| Qwen 4 IQ3, 4 on the CPU | **22.7** (spill) | 21.8 | 18.4 | 134 | – | 15,859 |
| Qwen 4 IQ3, 8 on the CPU + MTP 3 | 88.5 | 92.1 | 79.1 | 1,335 | 50% | 15,878 |
| Qwen 4 IQ3, 8 on the CPU + MTP 2 | 99.9 | 100.8 | 90.4 | 1,334 | 67% | 15,843 |
| Qwen 4 IQ3, all experts on the CPU, 8 GB expert cache | 105.6 | 107.8 | 100.3 | 724 | – | 12,653 |
| Qwen 4 IQ3, all on the CPU, 8 GB cache + MTP 2 | 135.2 | 141.8 | 126.7 | 662 | 65% | 13,221 |
| **Qwen 4 IQ3, all on the CPU, 10 GB cache + MTP 2** | **146.9** | 152.1 | **134.6** | 801 | 66% | 15,250 |
| Qwen 4 IQ4_XS, 14 on the CPU, `--load-mode none` | 94.5 | 94.8 | 88.4 | 1,848 | – | 15,079 |
| Qwen 4 IQ4_XS, 12 on the CPU, `--load-mode none` | 95.7 | 98.0 | 90.0 | 1,684 | – | 15,717 |
| **Qwen 4 IQ4_XS, all on the CPU, 8 GB cache + MTP 2** | **114.4** | 128.2 | **117.8** | 554 | 66% | 13,081 |

(In the 2026-12-06 benchmarks through LLMDyno's own profile, IQ4_XS with 20 expert layers on the CPU ran 66–76 tok/s.)

## What this shows

1. **The draft head was never used.** Both models carry a Multi-Token Prediction layer (GGUF `nextn_layers: 1`), and
   llama.cpp b13019 runs it with `--spec-type draft-mtp`. On the 27B it doubles generation (60 → 130 short, 58 → 118
   deep) for 0.8 GB of VRAM; the answers are the target model's own (speculative decoding is lossless).
2. **Placing whole expert layers on the GPU tops out near 100 tok/s on 16 GB**, and past that Windows spills to shared
   memory (4 layers on the CPU: 22 tok/s; 6: fine until a long prompt, then 58). LLMDyno's fit (14) was safe, not fast.
3. **The expert cache is what the 100+ tok/s reports on smaller cards use**: every expert on the CPU, a GPU cache of
   the busy ones (`--moe-cache-mib`), and MTP with 2 drafts. 147/135 tok/s on IQ3 at 15.25 GB, 135/127 at 13.2 GB;
   IQ4_XS 114/118 at 13.1 GB. The price is prompt reading: ~660–800 tok/s against ~2,000–2,800.
4. **MTP needs headroom.** With the card already full (8 layers on the CPU), MTP made Qwen 4 slower (102 → 89).
5. **The n-gram table was not on the GPU**: llama.cpp's lazy loading (`--lazy-mode auto`) kept it off; pinning it to
   the CPU changed nothing in this build. **`--load-mode none`** (llama.cpp's own advice when tensors are on the CPU)
   reads prompts faster (2,201 → 2,786).
6. **The Studio adds nothing that costs speed**: real turns on the 27B ran at a median 62 tok/s (173 replies in
   `state/logs/llama-server.log`), as here.

Sources read: the 12 GB RTX 3060 configuration at 80–85 tok/s in
[unsloth/Qwen4-35B-A3B-GGUF discussion 64](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/discussions/64);
Unsloth's [MTP guide](https://unsloth.ai/docs/models/mtp); the n-gram table and RTX 5090 figures in
[XenoSpectrum](https://xenospectrum.com/en/qwen4-35b-a3b-local-memory-speed/); 16 GB cards at 71–78 tok/s with
`--n-cpu-moe 17` in [Turiloop](https://turiloop.com/blog/qwen4-35b-a3b-local-vram-vs-api).

## After LLMDyno 0.8.0 (the same day, R-034)

LLMDyno 0.8.0 made the fixes above (its changelog: MTP drafting, the GPU expert cache, `--load-mode none`, a 1 GB
margin checked at full context, a new speed projection). Nothing changed in the Studio: the existing profiles now
come back from `Profile.launch_spec()` with the new arguments. Measured as before, but with the **exact arguments the
Studio starts** (LLMDyno's, plus the Studio's thinking budget and the vision projector on the CPU), llama.cpp still
b13019 (the desktop now holds ~1.15 GB):

| Profile (as saved, untouched) | Arguments LLMDyno now gives | Short | Greedy | Deep | Prompt (deep) | Drafts accepted | Peak VRAM (MiB) |
|---|---|---|---|---|---|---|---|
| Qwen3.8-27B IQ3_XXS 64k | `--spec-type draft-mtp --spec-draft-n-max 4` | **135.6** | 144.9 | **117.4** | 2,027 | 66% | 14,982 |
| Qwen4-35B-A3B IQ3_XXS 64k | `--n-cpu-moe 41 --moe-cache-mib 9216`, MTP 2, `--load-mode none`, `-ot per_layer_token_embd=CPU` | **141.4** | 151.2 | **132.9** | 704 | 67% | 14,795 |
| Qwen4-35B-A3B IQ4_XS 64k | the same with a 9,472 MiB cache | **124.8** | 137.4 | **124.2** | 590 | 66% | 14,936 |

Before (the top of this page): 59.8 / 57.8, 85.7 / 82.7, and 66–76 (LLMDyno's benchmarks). The vision projector and
MTP run together (the log shows both). Every run peaked below the card's 16,303 MiB less the 1 GB margin.

LLMDyno's own numbers for 0.8.0 are higher on Qwen 4 (181 / 166 and 172 / 161) on llama.cpp b13171; it now calls
b13019 outdated (152 builds behind) and lists six newer builds that change the expert cache or MoE offload
(`llama_cpp_status()["speed_changes"]`), b13146 among them ("look up and fill the cache within the graph").

### On llama.cpp b13171 (R-035)

`llmdyno update-llama-cpp` moved llama.cpp from b13019 to b13171 (the previous build is kept to go back to). The
profiles' arguments came back the same; measured again with the Studio's exact arguments (vision on):

| Profile | Short | Greedy | Deep | Prompt (deep) | Drafts accepted | Peak VRAM (MiB) | Against b13019 (short / deep) |
|---|---|---|---|---|---|---|---|
| Qwen3.8-27B IQ3_XXS 64k | **135.5** | 146.9 | **115.9** | 2,045 | 66% | 14,960 | the same (135.6 / 117.4) |
| Qwen4-35B-A3B IQ3_XXS 64k | **156.3** | 165.8 | **159.5** | 706 | 68% | 14,699 | +11% / +20% (141.4 / 132.9) |
| Qwen4-35B-A3B IQ4_XS 64k | **152.7** | 160.9 | **149.4** | 595 | 72% | 14,889 | +22% / +20% (124.8 / 124.2) |

The newer build speeds up the expert cache (b13146 "look up and fill the cache within the graph", among others), so
only the mixture of experts gained; the dense 27B did not. LLMDyno's own figures on the same build (181 / 166,
172 / 161) are 10–15% higher; its method thinks less and counts differently, and ours sends a 15k-token system prompt
with the vision projector loaded. Against R-033's start: 27B 60 → 136, Qwen 4 IQ3 86 → 156, IQ4_XS 66–76 → 153.
