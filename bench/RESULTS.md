# Benchmark Results – llama.cpp on AMD APU (Radeon 680M / gfx1033, RADV)

Host: Mini-PC (8C/16T Zen3+ APU, 32 GB LPDDR5 shared UMA, NVMe). Measured with `llama-bench`:
`-p 128 -n 128 --load-mode mmap`, single probes `-r 1` unless noted.
Comparisons only between runs made with the same binary and equal `-r`. Reproduce with `./run_bench.sh`.

## Current ranking — new master build (`6ea86e8`), CPU-only backend, one binary for all models

| Model / Quant | File size | pp128 | tg128 | Note |
|---|---:|---:|---:|---|
| **gpt-oss-20B UD-Q4_K_XL** | 11.0 GiB | **66.40** | **15.72** | decode champion overall; NO vision support here |
| gemma-4-26B-A4B UD-Q4_K_XL | 15.8 GiB | 66.79 | 10.52 | works end-to-end (see Vulkan note); vision OK via mtmd + `--jinja` |
| **qwen4-35B-A3B UD-Q3_K_XL** ⭐ | 28.8 GiB* | **66.82** (-b 256/-ub 128) | **10.76–10.88** | NEW speed leader among vision-capable models; beats Q4_K_S on both axes; vision verified |
| qwen4-35B-A3B UD-Q4_K_S | 31.8 GiB | 21.15 | 9.60 | superseded by Q3_K_XL for speed |
| Arete-27B Q4_K_S (dense) | 15.0 GiB | 14.70 | **2.30** | rejected for speed (dense re-reads ~15 GiB/token); deleted from disk |

\* Q3_K_XL row: file = part1 18.0 GiB + shared engram shard 10.7 GiB (identical across ALL quants of this family — verified by LFS OID). Batch tuning matters: default `-b 128 -ub 64` gave pp 48.06 (-r 1) / 58.89 ±0.72 (-r 3); `-b 256 -ub 128` gives pp 66.82, `-b 512 -ub 256` no further gain (66.87). Decode improves slightly with bigger batches too (10.35 → 10.76/10.88). Recommended service config: `-ngl 0 -t 8 -b 256 -ub 128 --load-mode mmap`. Quality check vs Q4_K_S started (CSV-aggregation probe) but is INCONCLUSIVE via raw llama-cli dumps (reasoning-model leaks) — judge in a proper chat setup before promoting.

### Vision tests (llama-mtmd-cli, CPU mmproj, night of 2027-01-01, times UTC)

- **qwen4-35B-A3B + mmproj-F16** (0.84 GiB): PASS — 3x3 dog collage counted correctly (9), breeds named per cell; image encoding ~7.6 s on CPU. Requires `--jinja` (default template path crashes with "this custom template is not supported").
- **gemma-4-26B-A4B + mmproj-F16**: PASS after the same `--jinja` fix ("9 Hunde" correct). The earlier crash was the chat-template issue, NOT the model.

### Threading & speculative decoding experiments (qwen4 K_S/Q3, 00:19–01:10 UTC)

- `-t 8` (physical cores): optimal. `-t 16` (SMT) HURTS badly: pp 17.6→12.7, tg 9.6→5.6.
- `--spec-type draft-mtp`: no effect — the Unsloth GGUF does not expose an MTP head llama.cpp recognizes here.
- `--spec-type ngram-mod` on a repetitive list prompt: no gain (7.6 t/s vs baseline).
- Live chat cross-check Q3 vs K_S (same prompt): Q3 Prompt 31.1 / Gen 10.2 t/s vs K_S 4.6 / 7.2 t/s — bench numbers confirmed in real use.

### Important: the Vulkan backend bug (why two builds exist here)

On this machine Gemma-4 crashes every compute round (`ggml_backend_sched_graph_compute_async failed with error -1`)
**whenever the Vulkan backend is compiled in — even with `-ngl 0`**:

- old build (`f48be4f`, Vulkan ON): bench passes, real generation dies every round;
- current master (`6ea86e8`, Vulkan ON): even `llama-bench` fails;
- current master built with `GGML_VULKAN=OFF`: everything runs, synthetic and in real chat/vision mode.

Rule of thumb going forward: **for CPU-only service builds, compile without Vulkan.**
Do not mix numbers across builds when comparing.

## Historical measurements (old build `f48be4f`, kept for reference — do NOT compare across builds)

Old-build CPU-only rows: gpt-oss 20B UD-Q4_K_XL 31.53 pp / 16.02 tg; qwen4 Q4_K_S 29.21 / 9.45;
gemma4 26B-A4B Q4_K_XL 15.33 / 10.45 (bench only; generation blocked by the Vulkan bug above).

GPU-side qwen4 reference (real 680M runs): tuned `--n-cpu-moe` plateau ≈ 13–15 pp / 7.3–7.6 tg (IQ4_XS);
Q4_K_S real GPU run 11.60 pp / 6.91 tg → GTT copy costs dominate, CPU path wins on this iGPU.
One early "GPU" row (34.25 / 9.90) was invalid — silent CPU fallback due to missing `/dev/dri` access.

**Sanity rules learned the hard way:** always grep bench logs for `No devices found` /
`failed to open` before trusting a GPU result; and never present values from different
binaries as one comparison table.

## Lessons learned

1. **MoE offload:** never split by plain layers (`-ngl 32`) — it fragments the compute graph
   (splits=268, ping-pong, 0.12 t/s pathological). Use `-ngl 99 --n-cpu-moe N`; plateau across
   N=45..60, cliff below (N≤44 ≈ 5.6).
2. **K-quants beat IQ-quants on CPU:** Q4_K_S more than doubles prompt processing vs IQ4_XS on
   CPU kernels at unchanged decode speed. On this iGPU the RDNA2/DP4A theory did NOT pay off on
   the GPU path (GTT copies dominate).
3. **CPU-only wins on small-UMA boxes** — and newer master builds tripled prompt throughput for
   gpt-oss-class models on pure CPU kernels (31→66 t/s across builds).
4. **Dense ≠ MoE on bandwidth-bound hardware:** a dense 27B decodes ~7× slower than an A3B-class
   MoE at the same footprint class (2.3 vs ~10–16 t/s). Prefer active-parameter-cheap MoE designs.
5. **Smaller K-quant can be FASTER on both axes when RAM-bound:** Q3_K_XL beats Q4_K_S of the
   same model on pp AND tg under a 26 GB RAM ceiling (less weight traffic per pass) — quality
   tradeoff still unjudged; verify on real tasks before promoting to permanent service.
6. **Batch size pays off:** moving from `-b 128 -ub 64` to `-b 256 -ub 128` lifted qwen4-Q3 pp
   from ~48–59 to ~67 and decode from 10.35 to ~10.8; beyond that (512/256) nothing changes.
7. **Threads = physical cores only** (SMT hurts); **multimodal needs `--jinja`** in mtmd-cli.
8. Build quirks: llama-bench accepts neither `-c` nor `--no-host`; llama-cli prints timings only
   in its trailing `[ Prompt: … | Generation: … ]` line.