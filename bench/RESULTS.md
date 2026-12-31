# Benchmark Results – llama.cpp on AMD APU (Radeon 680M / gfx1033, RADV)

Host: Mini-PC (8C/16T Zen3+ APU, 32 GB LPDDR5 shared UMA, NVMe). llama.cpp Vulkan
build (`build 1, commit f48be4f`), Mesa RADV. Measured with `llama-bench`:
`-p 128 -n 128 -b 128 -ub 64 --load-mode mmap`, single probes `-r 1`.
Comparisons only between runs with equal `-r`. Reproduce with `./run_bench.sh`.

## Prompt processing (pp128) and token generation (tg128), t/s

### Qwen4-35B-A3B (35B total / 3B active MoE, Unsloth UD quants)

| Quant | Config | pp128 | tg128 | Note |
|---|---|---:|---:|---|
| UD-IQ4_XS | CPU-only (`-ngl 0`) | 11.16 | 10.02 | GPU-less reference |
| UD-IQ4_XS | GPU tuned (`--n-cpu-moe` N=45..60) | ~12.8–15.2 | 7.3–7.6 | real 680M run |
| UD-Q4_K_S | CPU-only (`-ngl 0`) | **29.21** | 9.45 | valid CPU baseline |
| UD-Q4_K_S | "GPU" (`-ngl 99 --n-cpu-moe 46/47`) | 34.25 / 29.52 | 9.90 / 9.50 | ⚠️ invalid as GPU data — silent CPU fallback (no `/dev/dri` access at the time) |
| UD-Q4_K_S | GPU real (`-ngl 99 --n-cpu-moe 46`) | 11.60 | 6.91 | valid; GTT copy costs beat the K-format win — CPU path wins on this iGPU |

### gpt-oss-20B (OpenAI MXFP4-family MoE, ~3.6B active)

| Quant | Config | pp128 | tg128 | Note |
|---|---|---:|---:|---|
| gpt-oss-20b UD-Q4_K_XL (11 GiB) | CPU-only (`-ngl 0`) | **31.53** | **16.02** | best decode so far on this box; live llama-cli runs confirm ~15.6–15.8 t/s generation |

All numbers comparable (`-r 1`). Note: with `-ngl 0` the run still reports the
Vulkan backend but performs compute on CPU kernels.

**Sanity rule learned the hard way:** always grep bench logs for
`No devices found` / `failed to open` before trusting a "GPU" result — a missing
device permission makes llama.cpp fall back to CPU *silently*, and the output
still looks plausible.

## Lessons learned

1. **MoE offload:** never split by plain layers (`-ngl 32`) — it fragments the
   compute graph (observed splits=268, CPU/GPU ping-pong, 0.12 t/s pathological).
   Use `-ngl 99 --n-cpu-moe N`; plateau across N=45..60, cliff below (N≤44 ≈ 5.6).
2. **K-quants beat IQ-quants on CPU:** Q4_K_S more than doubles prompt processing
   vs IQ4_XS on CPU kernels (11→29 t/s) at unchanged decode speed. On this iGPU
   the RDNA2/DP4A theory did NOT pay off on the GPU path (GTT copy costs dominate).
3. **CPU-only wins on small-UMA boxes** for A3B-class MoE — until a different
   quant family with fewer active bytes per token enters: gpt-oss-20B delivers
   both higher pp AND ~1.7× decode of the Qwen4 K-quants on pure CPU.
4. Build quirks: llama-bench accepts neither `-c` nor `--no-host`; llama-cli
   prints no timings in the REPL except its trailing `[ Prompt: … | Generation: … ]` line.