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
| **qwen4-35B-A3B UD-Q3_K_XL** ⭐ LIVE on :8050 | 28.8 GiB | **66.29** | **10.82** | production expert instance (llama-server, KV q8_0, VISION enabled); beats Q4_K_S on both axes |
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
- **Vision end-to-end on :8050 PASSES**: dog collage as data-URL → correct count ("9"), journal shows
  `loaded multimodal model`. Latency honest-duty: a NEW image costs ~30–40 s on CPU (image encoding +
  patch prefill at ~22 t/s); the SAME image again = **0.45 s** (cache hit). Free lever: downscale
  images client-side before sending.
- GPU-accelerated vision was tested and REJECTED physically: the Vulkan-enabled build loads Q3_K_XL
  with ~25 GiB anonymous allocations (no lazy mmap benefit) → OOM-killed repeatedly beside the voice
  instance, even with minimal context/batch flags. CPU-only stays final everywhere on this box.

### Speculative decoding verdicts (all negative on this hardware)

- Unsloth MTP head as separate draft (`--spec-type draft-mtp --spec-draft-model mtp-…Q4_K.gguf`):
  acceptance only 28–31 %, decode 7.8–8.1 t/s vs ~10 without spec → overhead exceeds gain. Not used.
- `ngram-mod` variants: no gain on test prompts. In-built MTP heads in main GGUFs: not recognized.

### Optimization sweep for the live config (clean runs after stopping the server, 01:46–01:54 UTC)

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
→ Even with a working GPU path (RADV REMBRANDT detected, int-dot available), every offload variant
loses badly against CPU-only (66/10.8). **CPU-only is final for cerebrum.** GTT copy costs dominate
on this UMA iGPU regardless of quant family.

### Vision tests (llama-mtmd-cli, CPU mmproj, night of 2027-01-01, times UTC)

- **qwen4-35B-A3B + mmproj-F16** (0.84 GiB): PASS — 3x3 dog collage counted correctly (9), breeds named per cell; image encoding ~7.6 s per image on CPU. Requires `--jinja` in mtmd usage; llama-server needs `--mmproj` + OpenAI-style `image_url` content parts.
- **gemma-4-26B-A4B + mmproj-F16**: PASS after the same `--jinja` fix ("9 Hunde" correct).

### Other findings (qwen4 K_S/Q3, 00:19–01:10 UTC)

- Live chat cross-checks confirm bench numbers in real use.

### Important: the Vulkan backend bug (why two builds exist here)

Gemma-4 crashes every compute round (`ggml_backend_sched_graph_compute_async failed with error -1`)
**whenever the Vulkan backend is compiled in — even with `-ngl 0`**. Fixed by building master with
`GGML_VULKAN=OFF` (`build-novk`). Rule: **for CPU-only service builds, compile without Vulkan.**
Do not mix numbers across builds when comparing.

## shifter-780m EXL3 on the SAME 680M (2027-01-01) — prefill wins, decode gap unexplained

Engine: `busterwood/shifter-780m` master (`bb0a4c4`), model `turboderp/Qwen4-35B-A3B-exl3` branch
**`3.17bpw_h4_ng8`** (weights are distributed per-branch; download via `resolve/<branch>/<file>`).
Flags: `ENGINE_NO_WMMA=1` (RDNA2 path), `ENGINE_DENSE_SQ=4`, `--spec-k 3`, capacity 16384, port 8060.
Tokenizer: serve.py requires `tokenizer.json` — taken from `Qwen/Qwen4-35B-A3B` `tokenizer-compat/`
(the branch's native `encoding_qwen4.py`+`merges.txt` protocol is not enough for serve.py).

| Metric | shifter EXL3 (this box) | llama.cpp Q3_K_XL (this box, CPU) | PR #29 reference (7735HS/680M, Mesa 26.0.8) |
|---|---:|---:|---:|
| Prefill (2K–10K prompts) | **~310 tok/s** | ~48–62 tok/s | 522 tok/s @3.5K |
| Decode raw (`--spec-k 0`) | 4.8 tok/s | 10.4 tok/s | 14.6 tok/s |
| Decode + MTP K=3 | 3.4 tok/s | – | 31.0 tok/s |
| Decode + MTP + `ENGINE_DENSE_SQ=4` | **5.1 tok/s** (spec 2.10/round) | – | 34.0 tok/s (K=4) |

**The prefill advantage is real and reproducible: 5–6× llama.cpp on identical hardware.**
The decode gap is NOT: even the engine CLI (`--gen`, greedy, no server) reproduces it, and the
reference box had a *smaller* UMA carve (8 GB vs our 11.5 GiB device-local), so placement does
not explain it. Ruled out on our side: sparse-KV paging (`ENGINE_EAGER_KV=1` identical; it only
OOMs at the 204800 default capacity, fine at 4096), thermals (46–51 °C, no throttling), CPU
pinning, shader build (all 8 `*_rdna2.spv` present, sg=32, zero spills per `SHIFTER_DUMP_STATS=1`).
System-wide corroboration: **llama.cpp Vulkan decode on this box is also only ~7 tok/s** (reference
box: 15.46) → the GPU-decode weakness is machine/stack-wide, not shifter-specific. Remaining
suspects: Mesa 26.2.4 vs 26.0.8 (possible RADV regression on RDNA2) or kernel 7.0.0-56 vs -44.
Long-run note: `--gen 256` averaged 2.9 tok/s vs 4.8 at `--gen 64` with no thermal cause visible.

Config lessons for 680M owners (from this session):

1. **EXL3 3.17bpw fits the budget where SHI4 does not** (13.7 GiB arenas vs 19.56 GiB → crash on 32 GB UMA boxes).
2. Best decode setup found here: `ENGINE_NO_WMMA=1` + `ENGINE_DENSE_SQ=4` + `--spec-k 3` (+50 % vs no DENSE_SQ).
3. Engram/PLE quality needs the unsloth **GGUF** engram (Q8_0 21.76 GB; IQ4_NL 11.5 GB variant exists); the branch's `ngram_embedding.safetensors` is rejected as `--engram` ("not GGUF"). We ran without PLE.
4. Engine CLI (`--ids … --gen N`) gives identical numbers to serve.py — prefer it for benchmarking (no server layer, faster iteration).
5. Python deps without pip/apt on the box: extract PyPI wheels into a prefix + `PYTHONPATH` works (numpy needs `libblas` — `apt install python3-numpy` covers it).

**Status: llama.cpp CPU stays the production champion** (decode 10.4 / prefill 62, with engram quality).
shifter is filed as a *prefill specialist* for long-document/image workloads — pending the decode mystery.

## Historical measurements (old build `f48be4f` — do NOT compare across builds)

Old-build CPU-only rows: gpt-oss 20B UD-Q4_K_XL 31.53 pp / 16.02 tg; qwen4 Q4_K_S 29.21 / 9.45;
gemma4 26B-A4B Q4_K_XL 15.33 / 10.45 (bench only). GPU-side qwen4 references: tuned
`--n-cpu-moe` plateau ≈ 13–15 pp / 7.3–7.6 tg (IQ4_XS); Q4_K_S real GPU 11.60 / 6.91.
One early "GPU" row (34.25 / 9.90) was invalid — silent CPU fallback.

**Sanity rules learned the hard way:** grep logs for `No devices found` before trusting GPU results;
never mix binaries in one table; never benchmark while a resident server holds the model.

## Lessons learned

1. **MoE offload:** never split by plain layers (`-ngl 32`) — fragments the graph (0.12 t/s pathological). Use `-ngl 99 --n-cpu-moe N`; but on THIS iGPU even that loses to pure CPU.
2. **K-quants beat IQ-quants on CPU:** Q4_K_S doubled PP vs IQ4_XS at unchanged decode. The RDNA2/DP4A theory did NOT pay off on the GPU path.
3. **CPU-only wins on small-UMA boxes**; newer master builds tripled prefill throughput (31→66 t/s across builds).
4. **Dense ≠ MoE on bandwidth-bound hardware:** dense 27B decodes ~7× slower than A3B-class MoE.
5. **Smaller K-quant can be FASTER on both axes when RAM-bound** (Q3_K_XL > Q4_K_S/Q4_K_XL under a 26 GB ceiling).
6. **Batch sizing pays off:** `-b 256 -ub 128` optimal; beyond that no gain; `ub 64` with `b 256` destroys throughput.
7. **Threads = physical cores only** (SMT hurts); **KV q8_0 ≥ f16 in speed AND RAM**; **multimodal needs `--jinja`** (mtmd) resp. `--mmproj` (server).
8. **Vulkan builds don't fit big MoE models next to anything else:** resident anonymous allocations (~25 GiB for Q3_K_XL) OOM-kill the loader on a 32 GB UMA box — keep services on no-Vulkan builds, test GPU paths only on smaller models.
9. Build quirks: llama-bench accepts neither `-c` nor `--no-host`; llama-cli prints timings only in its trailing line; llama-server has no `--keepalive` flag in current master (rely on residency + systemd restart policy).