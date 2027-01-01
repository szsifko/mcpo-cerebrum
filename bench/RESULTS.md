# Benchmark Results – llama.cpp on AMD APU (Radeon 680M / gfx1033, RADV)

Host: Mini-PC (8C/16T Zen3+ APU, 32 GB LPDDR5 shared UMA, NVMe). Measured with `llama-bench`:
`-p 128 -n 128 --load-mode mmap`, single probes `-r 1` unless noted.
Comparisons only between runs made with the same binary and equal `-r`. Reproduce with `./run_bench.sh`.

> Port note (01.01.): production endpoints moved from :8011/:8012 to **:8050 (expert) / :8051 (voice)**
> to avoid naming collisions with the mcpo-stack ports on `.105`. Mentions of the old numbers below
> are historical log entries.

## Current ranking — new master build (`6ea86e8`), CPU-only backend, one binary for all models

| Model / Quant | File size | pp128 | tg128 | Note |
|---|---:|---:|---:|---|
| **gpt-oss-20B UD-Q4_K_XL** | 11.0 GiB | **66.40** | **15.72** | decode champion overall; NO vision support here *(file deleted from disk 01.01. for space; re-downloadable)* |
| gemma-4-26B-A4B UD-Q4_K_XL | 15.8 GiB | 66.79 | 10.52 | works end-to-end (see Vulkan note); vision OK via mtmd + `--jinja` *(full model deleted 01.01., mmproj kept)* |
| **qwen4-35B-A3B UD-Q3_K_XL** ⭐ LIVE on :8050 | 28.8 GiB | **68.29** | **11.02** | production expert (llama-server, KV q8_0, VISION enabled); best CPU numbers measured 01.01. under `performance` governor + GPU `auto` (old powersave baseline: 66.29/10.82) |
| qwen4-35B-A3B UD-Q4_K_XL | 34.1 GiB | 50.13* | 8.93* | tested 01.01. vs Q3 in production flags (*pp512 basis*): ~15 % slower on both axes → NOT promoted; deleted again |
| qwen4-35B-A3B UD-Q4_K_S | 31.8 GiB | 21.15 | 9.60 | superseded by Q3_K_XL for speed *(deleted 01.01.)* |
| Arete-27B Q4_K_S (dense) | 15.0 GiB | 14.70 | **2.30** | rejected for speed (dense re-reads ~15 GiB/token); deleted from disk |

## Production deployment & live latency (night of 2027-01-01, UTC)

Two systemd-pinned instances run side by side (thread pinning verified via /proc task status):

| Instance | Port | Model | Threads / CPU range | Role |
|---|---|---|---|---|
| cerebrum-gemma.service | 8051 | gemma-4-E4B UD-Q4_K_XL (4.8 GiB) | t6 / 0–5 strict | voice & everyday |
| cerebrum-qwen.service | 8050 | qwen4 Q3_K_XL + mmproj-F16 | t8 / 6–15 strict | expert (+ vision) |

Measured service behavior:

- Voice commands on :8051 (thinking disabled via `chat_template_kwargs`): cold prompt-eval ~0.4–0.5 s
  for short commands, **0.45 s total when the prompt cache hits**, decode 9.8–11.2 t/s even while
  the other instance runs at full load (pinning holds: cross-load cost ≈ −8 % worst case).
- Workspace-scale prompts (~6k tokens): :8051 prefills at 134 t/s (46 s); **:8050 only ~48 t/s
  (124 s cold)** → keep cold prompts under ~4k on the expert and lean on prefix caching.
- **Vision end-to-end on :8050 PASSES** (re-verified after reboot): dog collage → correct count ("9").
  A NEW image costs ~30–40 s on CPU; the SAME image again = **0.45 s** (cache hit).
- GPU-accelerated vision was tested and REJECTED physically: the Vulkan-enabled build loads Q3_K_XL
  with ~25 GiB anonymous allocations → OOM-killed repeatedly beside the voice instance. CPU-only
  stays final for the llama.cpp services.

### Speculative decoding verdicts (llama.cpp path, all negative on this hardware)

- Unsloth MTP head as separate draft: acceptance 28–31 %, decode 7.8–8.1 t/s vs ~10 without spec. Not used.
- `ngram-mod` variants: no gain. In-built MTP heads in main GGUFs: not recognized.

### Optimization sweep for the live config (clean runs, 01:46–01:54 UTC)

| Variant (-t/-b/-ub/KV) | pp128 | tg128 | Verdict |
|---|---:|---:|---|
| t8 / b256 / ub128 / f16 | 64.12 | 10.66 | reference |
| **t8 / b256 / ub128 / q8_0 KV** ✅ | **66.29** | **10.82** | WINNER → deployed on :8050 |
| t4 / b256 / ub128 / q8_0 | 41.11 | 10.26 | fewer threads hurt pp badly |
| t12 / b256 / ub128 / q8_0 | 55.75 | 10.29 | SMT contention again |
| (earlier) t16 | ~12.7 | ~5.6 | catastrophic, do not use |
| (earlier) b512/ub256 | 66.87 | 10.88 | no further gain over b256 |

Methodology note: an earlier sweep ran WHILE the model-resident server was alive and produced
garbage numbers (RAM pressure) — those rows were discarded; always stop resident instances before
benchmarking. KV-cache quantization to q8_0 is slightly FASTER than f16 here and saves RAM.

### GPU-side n-cpu-moe sweeps (real RADV device, old Vulkan build)

Q3_K_XL @ N=40/46/55 → pp128 8.70–11.54 / tg128 ~5.0–6.8; Q4_K_XL @ N=46 → 7.51 / 5.04.
→ Every GPU offload variant loses badly against CPU-only. **CPU-only is final for the llama.cpp services.**

### Vision tests (llama-mtmd-cli / llama-server, CPU mmproj)

- **qwen4-35B-A3B + mmproj-F16** (0.84 GiB): PASS — dog collage counted correctly (9), breeds named per cell; image encoding ~7.6 s per image on CPU. Re-verified after the 01.01. reboot.
- **gemma-4-26B-A4B + mmproj-F16**: PASS via mtmd + `--jinja`.

### Important: the Vulkan backend bug (why two builds exist here)

Gemma-4 crashes every compute round **whenever the Vulkan backend is compiled in — even with `-ngl 0`**.
Fixed by building master with `GGML_VULKAN=OFF` (`build-novk`). Rule: **for CPU-only service builds,
compile without Vulkan.** Do not mix numbers across builds when comparing.

## shifter-780m EXL3 on the SAME 680M (2027-01-01) — prefill monster; decode gap mostly a POWER-BUDGET illusion

Engine: `busterwood/shifter-780m` master (`bb0a4c4`), model `turboderp/Qwen4-35B-A3B-exl3` branch
**`3.17bpw_h4_ng8`** (weights per-branch; download via `resolve/<branch>/<file>`).
Flags: `ENGINE_NO_WMMA=1` (RDNA2 path), `ENGINE_DENSE_SQ=4`, `--spec-k 3`.
Tokenizer: serve.py requires `tokenizer.json` — taken from `Qwen/Qwen4-35B-A3B` `tokenizer-compat/`.

| Metric | shifter (GPU `auto`) | shifter (GPU forced `high`, clean boot) | llama.cpp Q3_K_XL (CPU) | PR #29 reference |
|---|---:|---:|---:|---:|
| Prefill (10K prompt) | ~310 tok/s | **~445 tok/s** | ~48–68 tok/s | 522 tok/s @3.5K |
| Decode raw (`--spec-k 0`) | 4.8 tok/s | 5.1 tok/s | 10.4 tok/s | 14.6 tok/s |
| Decode + MTP K=3 + `DENSE_SQ=4` | 5.1 tok/s | **17.7–17.9 tok/s** (twice reproduced after reboot) | 11.0 tok/s | 31.0 (K=3) / 34.0 (K=4) |

An intermediate 8.7 tok/s measurement was **contaminated** (a stale test server still held GPU memory);
the clean post-reboot numbers are 17.7/17.9.

**The power-budget conflict (key finding, 01.01. ~14:05 UTC):** forcing GPU DPM to `high` (2200 MHz)
lifts shifter decode 5.1→17.9 tok/s and prefill 310→445 — **but on this 65 W APU the forced-idle GPU
steals the CPU power budget**: CPU drops to ~1.09 GHz under load and the llama.cpp CPU benchmarks
collapse from 66/10.8 to 5.5–7.5 tok/s. With GPU back on `auto` + CPU governor `performance`,
llama.cpp recovers and even improves slightly (**68.29 pp / 11.02 tg**, new CPU best; the transient
62.48 reading was variance). **The two engines are mutually exclusive through the power budget** —
GPU `high` for shifter sessions, GPU `auto` for the llama.cpp expert; switching is a two-second sysfs
write, not a reboot.

### Quality duel vs. llama.cpp Q3_K_XL (01.01. ~14:15–14:45 UTC; thinking disabled, temp 0.2, identical prompts)

Same three prompts served on :8050 (llama.cpp Q3_K_XL GGUF incl. PLE engram shard) and :8060
(shifter EXL3 3.17bpw, **no engram** — none available to it):

| Prompt | llama.cpp Q3_K_XL | shifter EXL3 (compat tokenizer) |
|---|---|---|
| P1 merge_intervals (code + German comments) | ✓ correct algorithm, fluent explanation | ✗ degenerate garble |
| P2 MoE explanation (prose, 2 sentences) | ✓ fluent | ✓ good |
| P3 CSV group-by aggregation task | ✓ structured, correct (DictReader approach) | ✗ complete gibberish |

Isolation runs on the shifter side (P1): `--spec-k 0` (MTP off) → still garbage; without
`ENGINE_DENSE_SQ=4` → still garbage; each run degenerates into a *different* kind of garbage while
prose stays intact. Root cause therefore points at the **tokenizer/chat-template layer**, not the
engine math: the turboderp EXL3 branch ships **no HF-style `tokenizer.json`** (its native protocol is
tiktoken-based `encoding_qwen4.py`, whose own README warns rendered-string token IDs differ), and
shifter's `sqref` only reads tokenizers embedded in SHI4-format GGUFs (`resources.text.tokenizer.json`).
We substituted `Qwen/Qwen4-35B-A3B/tokenizer-compat/tokenizer.json` — documented as approximate;
it survives prose but breaks structured/code output. Finding queued for upstream (issue #109 thread).

**Duel verdict: llama.cpp Q3_K_XL wins decisively** and remains the production expert. shifter stays
a *prefill specialist* (445 tok/s with GPU `high`) and becomes an expert candidate only once a proper
EXL3 serving/tokenizer path exists.

**Status:** llama.cpp Q3_K_XL stays the production expert (decode 11.0, PLE engram quality, proven
vision, duel-won). Residual decode gap vs the PR #29 reference (17.9 vs 31) referred
upstream: busterwood/shifter-780m#109 (suspect: Mesa 26.2.4 vs 26.0.8). shifter-vision test pending.

Config lessons for 680M owners (from this session):

1. **EXL3 3.17bpw fits the budget where SHI4 does not** (13.7 GiB arenas vs 19.56 GiB → crash on 32 GB UMA boxes).
2. Best shifter decode setup: `ENGINE_NO_WMMA=1` + `ENGINE_DENSE_SQ=4` + `--spec-k 3` + **GPU DPM `high`** — but only while the CPU-side LLM services are idle (power budget!).
3. Engram/PLE quality needs the unsloth **GGUF** engram (Q8_0 21.76 GB; IQ4_NL 11.5 GB); the branch's `ngram_embedding.safetensors` is rejected as `--engram`.
4. Engine CLI (`--ids … --gen N`) gives identical numbers to serve.py — prefer it for benchmarking.
5. Python deps without pip/apt: extract PyPI wheels into a prefix + `PYTHONPATH` (numpy needs `libblas`).
6. **Check power management before blaming engines** — and check the *other* direction too: forcing GPU clocks can throttle the CPU on shared-power APUs.
7. **Serving-path quality matters as much as engine speed:** a wrong/incompatible tokenizer silently degrades structured output (code) while prose looks fine — always run a code-quality probe, not just a chat smoke test.

## Historical measurements (old build `f48be4f` — do NOT compare across builds)

Old-build CPU-only rows: gpt-oss 20B UD-Q4_K_XL 31.53 pp / 16.02 tg; qwen4 Q4_K_S 29.21 / 9.45;
gemma4 26B-A4B Q4_K_XL 15.33 / 10.45 (bench only). GPU-side qwen4 references: tuned
`--n-cpu-moe` plateau ≈ 13–15 pp / 7.3–7.6 tg (IQ4_XS); Q4_K_S real GPU 11.60 / 6.91.
One early "GPU" row (34.25 / 9.90) was invalid — silent CPU fallback.

**Sanity rules learned the hard way:** grep logs for `No devices found` before trusting GPU results;
never mix binaries in one table; never benchmark while a resident server holds the model; and watch
for stale processes holding GPU memory between runs.

## Lessons learned

1. **MoE offload:** never split by plain layers (`-ngl 32`) — fragments the graph (0.12 t/s pathological). Use `-ngl 99 --n-cpu-moe N`; but on THIS iGPU even that loses to pure CPU.
2. **K-quants beat IQ-quants on CPU:** Q4_K_S doubled PP vs IQ4_XS at unchanged decode. The RDNA2/DP4A theory did NOT pay off on the GPU path.
3. **CPU-only wins on small-UMA boxes**; newer master builds tripled prefill throughput (31→66 t/s across builds).
4. **Dense ≠ MoE on bandwidth-bound hardware:** dense 27B decodes ~7× slower than A3B-class MoE.
5. **Smaller K-quant can be FASTER on both axes when RAM-bound** (Q3_K_XL > Q4_K_S/Q4_K_XL under a 26 GB ceiling).
6. **Batch sizing pays off:** `-b 256 -ub 128` optimal; beyond that no gain; `ub 64` with `b 256` destroys throughput.
7. **Threads = physical cores only** (SMT hurts); **KV q8_0 ≥ f16 in speed AND RAM**; **multimodal needs `--jinja`** (mtmd) resp. `--mmproj` (server).
8. **Vulkan builds don't fit big MoE models next to anything else:** resident anonymous allocations (~25 GiB for Q3_K_XL) OOM-kill the loader on a 32 GB UMA box.
9. Build quirks: llama-bench accepts neither `-c` nor `--no-host`; llama-cli prints timings only in its trailing line; llama-server has no `--keepalive` flag in current master.
10. **Power management is a first-order factor on shared-power APUs:** GPU DPM `auto` + `powersave`/`performance` governor for CPU services; force GPU `high` only for GPU-bound engines, and expect the CPU side to throttle meanwhile.