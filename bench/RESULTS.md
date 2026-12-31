# Benchmark Results – llama.cpp on AMD APU (Radeon 680M / gfx1033, RADV)

Host: Mini-PC (8C/16T Zen3+ APU, 32 GB LPDDR5 shared UMA, NVMe). llama.cpp Vulkan
build (`build 1, commit f48be4f`), Mesa RADV. Measured with `llama-bench`:
`-p 128 -n 128 -b 128 -ub 64 --load-mode mmap`, single probes `-r 1`.
Comparisons only between runs with equal `-r`. Reproduce with `./run_bench.sh`.

## Model: Qwen4-35B-A3B (35B total / 3B active MoE, Unsloth UD quants)

### Prompt processing (pp128) and token generation (tg128), t/s

| Quant | Config | pp128 | tg128 | Note |
|---|---|---:|---:|---|
| UD-IQ4_XS | CPU-only (`-ngl 0`) | 11.16 | 10.02 | GPU-less reference |
| UD-IQ4_XS | GPU tuned (`--n-cpu-moe` N=45..60) | ~12.8–15.2 | 7.3–7.6 | real 680M run |
| UD-Q4_K_S | CPU-only (`-ngl 0`) | **29.21** | 9.45 | valid CPU baseline |
| UD-Q4_K_S | "GPU" (`-ngl 99 --n-cpu-moe 46/47`) | 34.25 / 29.52 | 9.90 / 9.50 | ⚠️ invalid as GPU data — the runner user lacked `/dev/dri` access, Vulkan found no device and compute silently fell back to CPU; true GPU comparison pending |

All numbers comparable (`-r 1`). Note: with `-ngl 0` the run still reports the
Vulkan backend but performs compute on CPU kernels.

**Sanity rule learned the hard way:** always grep bench logs for
`No devices found` / `failed to open` before trusting a "GPU" result — a missing
device permission makes llama.cpp fall back to CPU *silently*, and the output
still looks plausible. Check with `vkcube`/`vulkaninfo` or the device line in
the log header.

## Lessons learned

1. **MoE offload:** never split by plain layers (`-ngl 32`) — it fragments the
   compute graph (observed splits=268, CPU/GPU ping-pong, 0.12 t/s pathological).
   Use `-ngl 99 --n-cpu-moe N`: attention/shared tensors stay on GPU, only the
   top-N expert layers go to RAM. Throughput plateaus (~7.3–7.6 t/s for IQ4_XS)
   across N=45..60; the interesting cliff is below (N≤44 ≈ 5.6 t/s).
2. **K-quants beat IQ-quants on CPU so far:** Q4_K_S more than doubles prompt
   processing vs IQ4_XS on CPU kernels (11→29 t/s) at unchanged decode speed.
   The RDNA2/GPU-side claim (DP4A fast paths beating IQ dequant on RADV) is
   still UNTESTED here — pending a valid GPU run (see warning above).
3. **CPU-only is competitive for A3B-class MoE** (only ~2 GB of weights read per
   token); how the tuned GPU path compares with K-quants is an open question.
4. Build quirks of this llama.cpp vintage: llama-bench accepts neither `-c` nor
   `--no-host`; llama-cli prints no timings in the REPL. Prefer scripted
   `llama-bench` runs.