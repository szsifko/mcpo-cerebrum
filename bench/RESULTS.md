# Benchmark Results – llama.cpp on AMD APU (Radeon 680M / gfx1033, RADV)

Host: Mini-PC (8C/16T Zen3+ APU, 32 GB LPDDR5 shared UMA, NVMe). Measured with `llama-bench`:
`-p 128 -n 128 -b 128 -ub 64 --load-mode mmap`, single probes `-r 1`.
Comparisons only between runs made with the same binary and equal `-r`. Reproduce with `./run_bench.sh`.

## Current ranking — new master build (`6ea86e8`), CPU-only backend, one binary for all models

| Model / Quant | File size | pp128 | tg128 | Note |
|---|---:|---:|---:|---|
| **gpt-oss-20B UD-Q4_K_XL** | 11.0 GiB | **66.40** | **15.72** | decode champion; prefill ~3× faster than on the old build |
| gemma-4-26B-A4B UD-Q4_K_XL | 15.8 GiB | 66.79 | 10.52 | works end-to-end on this binary (see Vulkan note below) |
| qwen4-35B-A3B UD-Q4_K_S | 31.8 GiB | 21.15 | 9.60 | prompt eval slower than on the old build, decode similar |
| Arete-27B Q4_K_S (dense, NousResearch/Qwen3.8-27B SFT) | 15.0 GiB | 14.70 | **2.30** | rejected for speed: dense model re-reads ~15 GiB weights per token; verdict = offline/batch use only, deleted from disk again |

### Important: the Vulkan backend bug (why two builds exist here)

On this machine Gemma-4 crashes every compute round (`ggml_backend_sched_graph_compute_async failed with error -1`)
**whenever the Vulkan backend is compiled in — even with `-ngl 0`**:

- old build (`f48be4f`, Vulkan ON): bench passes, real generation dies every round;
- current master (`6ea86e8`, Vulkan ON): even `llama-bench` fails;
- current master built with `GGML_VULKAN=OFF`: Gemma runs, synthetic and in real chat mode.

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
   MoE at the same footprint class (2.3 vs ~10–16 t/s). For interactive use on this node, prefer
   active-parameter-cheap MoE designs.
5. Build quirks: llama-bench accepts neither `-c` nor `--no-host`; llama-cli prints timings only
   in its trailing `[ Prompt: … | Generation: … ]` line.