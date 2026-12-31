# Benchmark Results – llama.cpp on AMD APU (Radeon 680M / gfx1033, RADV)

Host: Mini-PC (8C/16T Zen3+ APU, 32 GB LPDDR5 shared UMA, NVMe). llama.cpp Vulkan
build (`build 1, commit f48be4f`), Mesa RADV. Measured with `llama-bench`:
`-p 128 -n 128 -b 128 -ub 64 --load-mode mmap`, single probes `-r 1`.
Comparisons only between runs with equal `-r`. Reproduce with `./run_bench.sh`.

## CPU-only comparison (`-ngl 0`, same flags, `-r 1`) — the ranking that matters here

| Model / Quant | File size | pp128 | tg128 | Note |
|---|---:|---:|---:|---|
| qwen4-35B-A3B UD-Q4_K_S | 31.8 GiB | 29.21 | 9.45 | best prefill of the three |
| **gpt-oss-20B UD-Q4_K_XL** | 11.0 GiB | **31.53** | **16.02** | decode champion, ~70% faster than qwen4; live llama-cli confirms ~15.6–15.8 t/s |
| gemma-4-26B-A4B UD-Q4_K_XL | 15.8 GiB | 15.33 | 10.45 | weaker prefill; real generation currently blocked by build bug (see Known issues) |

With `-ngl 0` the run still reports the Vulkan backend but performs compute on
CPU kernels.

## GPU-side qwen4 measurements (reference)

| Quant | Config | pp128 | tg128 | Note |
|---|---|---:|---:|---|
| UD-IQ4_XS | CPU-only (`-ngl 0`) | 11.16 | 10.02 | GPU-less reference |
| UD-IQ4_XS | GPU tuned (`--n-cpu-moe` N=45..60) | ~12.8–15.2 | 7.3–7.6 | real 680M run |
| UD-Q4_K_S | GPU real (`-ngl 99 --n-cpu-moe 46`) | 11.60 | 6.91 | valid; GTT copy costs beat the K-format win — CPU path wins on this iGPU |
| UD-Q4_K_S | "GPU" (early run) | 34.25 | 9.90 | ⚠️ invalid: silent CPU fallback (missing `/dev/dri` access) |

**Sanity rule learned the hard way:** always grep bench logs for
`No devices found` / `failed to open` before trusting a "GPU" result — a missing
device permission makes llama.cpp fall back to CPU *silently*, and the output
still looks plausible.

## Known issues on this setup

- **gemma-4 decode on build `b1-f48be4f`:** `llama-bench` measures fine, but real
  generation via `llama-cli` fails every round with
  `ggml_backend_sched_graph_compute_async failed with error -1` (independent of
  load mode). Needs a newer llama.cpp build before Gemma is usable here.
- Shifter-780m engine: does not fit this iGPU's memory budget (~19.6 GiB arenas
  vs ~17.3 GiB available); repeated starts wedged amdgpu/sshd once. Upstream
  issue #1 documents UMA/GTT retuning paths for bigger machines.

## Lessons learned

1. **MoE offload:** never split by plain layers (`-ngl 32`) — it fragments the
   compute graph (splits=268, ping-pong, 0.12 t/s pathological). Use
   `-ngl 99 --n-cpu-moe N`; plateau across N=45..60, cliff below (N≤44 ≈ 5.6).
2. **K-quants beat IQ-quants on CPU:** Q4_K_S more than doubles prompt processing
   vs IQ4_XS on CPU kernels (11→29 t/s) at unchanged decode speed. On this iGPU
   the RDNA2/DP4A theory did NOT pay off on the GPU path (GTT copies dominate).
3. **CPU-only wins on small-UMA boxes** for A3B-class MoE — and fewer active
   bytes per token help even more: gpt-oss-20B delivers both higher prefill AND
   ~1.7× decode of the Qwen4 K-quants on pure CPU.
4. Build quirks: llama-bench accepts neither `-c` nor `--no-host`; llama-cli
   prints timings only in its trailing `[ Prompt: … | Generation: … ]` line.