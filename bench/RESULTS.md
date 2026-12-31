# Benchmark Results – llama.cpp on AMD APU (Radeon 680M / gfx1033, RADV)

Host: Mini-PC (8C/16T Zen3+ APU, 32 GB LPDDR5 shared UMA, NVMe). llama.cpp Vulkan
build (`build 1, commit f48be4f`), Mesa RADV. Measured with `llama-bench`:
`-p 128 -n 128 -b 128 -ub 64 --load-mode mmap`, single probes `-r 1`.
Comparisons only between runs with equal `-r`. Reproduce with `./run_bench.sh`.

## Model: Qwen4-35B-A3B (35B total / 3B active MoE, Unsloth UD quants)

### Prompt processing (pp128) and token generation (tg128), t/s

| Quant | Config | pp128 | tg128 |
|---|---|---:|---:|
| UD-IQ4_XS | CPU-only (`-ngl 0`) | 11.16 | 10.02 |
| UD-IQ4_XS | GPU best tuning (various `--n-cpu-moe`) | ~12.8–15.2 | 7.3–7.6 |
| UD-Q4_K_S | CPU-only (`-ngl 0`) | **29.21** | 9.45 |
| UD-Q4_K_S | GPU (`-ngl 99 --n-cpu-moe 46`) | **34.25** | **9.90** |
| UD-Q4_K_S | GPU (`-ngl 99 --n-cpu-moe 47`) | 29.52 | 9.50 |

All numbers comparable (`-r 1`). Note: with `-ngl 0` the run still reports the
Vulkan backend but performs compute on CPU kernels.

## Lessons learned

1. **MoE offload:** never split by plain layers (`-ngl 32`) — it fragments the
   compute graph (observed splits=268, CPU/GPU ping-pong, 0.12 t/s pathological).
   Use `-ngl 99 --n-cpu-moe N`: attention/shared tensors stay on GPU, only the
   top-N expert layers go to RAM. Throughput plateaus (~7.3–7.6 t/s for IQ4_XS)
   across N=45..60; the interesting cliff is below (N≤44 ≈ 5.6 t/s).
2. **K-quants beat IQ-quants on RDNA2:** legacy K formats hit faster dequant
   paths on RADV. Switching IQ4_XS → Q4_K_S more than doubled prompt processing
   (11→29 t/s CPU-only, ~15→34 t/s tuned GPU) at unchanged decode speed.
3. **CPU-only is competitive for A3B-class MoE** (only ~2 GB of weights read per
   token), but the tuned GPU path wins on both axes once K-quants are used.
4. Build quirks of this llama.cpp vintage: llama-bench accepts neither `-c` nor
   `--no-host`; llama-cli prints no timings in the REPL. Prefer scripted
   `llama-bench` runs.