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

## shifter-780m EXL3 on the SAME 680M (2027-01-01) — prefill monster; decode strong once PLE is actually loaded

Engine: `busterwood/shifter-780m` master (`bb0a4c4`), model `turboderp/Qwen4-35B-A3B-exl3` branch
**`3.17bpw_h4_ng8`** (weights per-branch; download via `resolve/<branch>/<file>`).
Flags: `ENGINE_NO_WMMA=1` (RDNA2 path), `ENGINE_DENSE_SQ=4`, `--spec-k 3`.
Tokenizer: serve.py requires `tokenizer.json` — taken from `Qwen/Qwen4-35B-A3B` `tokenizer-compat/`
(turned out to be adequate; see the PLE discovery below).

| Metric | shifter (GPU `auto`, w/o PLE) | shifter (GPU `high`, w/o PLE) | **shifter (GPU `auto`, WITH PLE)** | llama.cpp Q3_K_XL (CPU) | PR #29 reference |
|---|---:|---:|---:|---:|---:|
| Prefill (10K prompt) | ~310 tok/s | ~445 tok/s | **~350 tok/s** | ~48–68 tok/s | 522 tok/s @3.5K |
| Decode (engine CLI, synthetic ids) | 4.8 tok/s | 5.1–17.9 tok/s | *not representative* † | 10.4 tok/s | 14.6 tok/s |
| **Decode (real chat requests)** | – | – | **14.1–19.3 tok/s** | 11.0 tok/s | 31–34 tok/s (MTP) |

† Early "slow decode" readings came from engine-CLI runs over degenerate synthetic-id continuations
(pathological expert routing) — they do NOT represent real chat generation. Once the model produces
coherent text (see below), real chat decode measures 14–19 tok/s **without any GPU clock forcing**.

**The power-budget conflict (key finding, 01.01. ~14:05 UTC):** forcing GPU DPM to `high` (2200 MHz)
lifted the no-PLE shifter decode 5.1→17.9 tok/s and prefill 310→445 — **but on this 65 W APU the
forced-idle GPU steals the CPU power budget**: CPU drops to ~1.09 GHz under load and the llama.cpp
CPU benchmarks collapse from 66/10.8 to 5.5–7.5 tok/s. With GPU back on `auto` + CPU governor
`performance`, llama.cpp recovers (**68.29 pp / 11.02 tg**, new CPU best). The two engines compete
for the same power envelope when clocks are forced; **in `auto` mode (the permanent setting) there is
no conflict** — shifter-with-PLE simply runs faster than llama.cpp CPU on this box.

### The missing-PLE discovery & fix (01.01. ~15:00 UTC) — CORRECTS the earlier tokenizer suspicion

First quality duel showed shifter producing fluent prose but degenerate garbage on code prompts
(P1 merge_intervals, P3 CSV), reproducible across `--spec-k 3/0` and with/without `ENGINE_DENSE_SQ=4`.
Initial suspicion fell on the compat tokenizer substitution — **wrong**. The real root cause:

- `find_engram_file()` (src/qwen4.cpp) only auto-detects **unsloth-named GGUF engrams**
  (`Qwen4-35B-A3B-engram-{Q8_0,Q5_1,IQ4_NL,BF16}.gguf_file` or short forms), searched in the model
  dir / `../qwen4/` / parent.
- The turboderp EXL3 branch instead ships `ngram_embedding.safetensors` (19.37 GiB) — which
  `exl3_loader.cpp` explicitly SKIPS during shard loading, and no converter exists for it.
- Result: the engine logged `ple: warning: no engram file found; PLE injection disabled` and ran
  **without its 160M-row n-gram embedding table** — a core quality component per the model card.
  Prose survived; structured/code output collapsed. Silent failure, loud consequences.

**Fix applied:** downloaded `unsloth/Qwen4-35B-A3B-GGUF` → `engram/Qwen4-35B-A3B-engram-IQ4_NL.gguf_file`
(10.73 GiB, smallest variant that fits the disk) into the model directory under the exact expected
name → restart → log shows `ple: loaded SSD engram … rows=160003584` → **all three duel prompts
produce coherent, correct answers** (P1 proper merge_intervals with clean German comments, P2 fluent
MoE explanation, P3 structured CSV solution). The compat tokenizer was apparently fine all along.

### Quality duel vs. llama.cpp Q3_K_XL (revised, 01.01. ~15:00 UTC; thinking disabled, temp 0.2)

| Prompt | llama.cpp Q3_K_XL | shifter EXL3 (no PLE) | shifter EXL3 (**with PLE**) |
|---|---|---|---|
| P1 merge_intervals (code + German comments) | ✓ correct | ✗ garbled | ✓ **correct & fluent** |
| P2 MoE explanation (prose) | ✓ fluent | ✓ good | ✓ fluent |
| P3 CSV group-by aggregation | ✓ structured, correct | ✗ gibberish | ✓ **structured, correct** |

**Revised verdict:** quality parity on these probes — the earlier "decisive llama.cpp win" stood only
against the broken (PLE-less) shifter. llama.cpp REMAINS the production expert today because it is
battle-tested here (vision proven end-to-end, PLE included in its own GGUF split, zero extra moving
parts), but shifter-with-PLE is now a legitimate expert candidate: faster decode (14–19 vs 11 t/s)
and much faster prefill in `auto` mode. Pending before any switch: broader quality probes (tool-calls, longer sessions) and stability over days. ~~shifter-vision test~~ DONE 01.01. ~16:05 UTC (see next section). IQ4_NL engram fits; with the 01.01. cleanup (22 GB free) even Q8_0 (20.3 GiB) would fit now — judgment call still open.

Config lessons for 680M owners (from this session):

1. **EXL3 3.17bpw fits the budget where SHI4 does not** (13.7 GiB arenas vs 19.56 GiB → crash on 32 GB UMA boxes).
2. **Verify optional quality components actually loaded** — grep startup logs for `ple:` warnings. A silently skipped n-gram table degrades structured output while prose looks fine; a plain chat smoke test will NOT catch it. Always include a code-quality probe.
3. Engram source: the EXL3 branch's bundled `ngram_embedding.safetensors` is unusable by the engine as-shipped; use unsloth's GGUF engram with the exact expected filename (IQ4_NL 10.7 GiB fits tight disks; Q8_0 20.3 GiB needs room).
4. Best shifter decode setup: `ENGINE_NO_WMMA=1` + `ENGINE_DENSE_SQ=4` + `--spec-k 3`; GPU DPM `high` adds more but starves CPU services on shared-power APUs (use only while llama.cpp services are idle).
5. Engine-CLI benchmarks on synthetic/degenerate continuations are NOT representative of chat throughput — measure through the serving path with realistic prompts.
6. Python deps without pip/apt: extract PyPI wheels into a prefix + `PYTHONPATH` (numpy needs `libblas`).
7. **Check power management before blaming engines** — and check the *other* direction too: forcing GPU clocks can throttle the CPU on shared-power APUs.

Upstream feedback: posted on busterwood/shifter-780m#109 (01.01., full setup + post-fix numbers + fix recipe). The suggested actionable startup warning is implemented on our own fork szsifko/cerebrum-shifter-680m branch fix/engram-warning (commit 5409ae0, compiles clean); no upstream PR for now — local-fork-only decision.

## shifter-780m VISION test — PASS (2027-01-01 ~16:05 UTC)

Second attempt succeeded where the first one hung (>8 min loading the ViT arena). Preconditions:
disk cleanup (deleted the unusable `ngram_embedding.safetensors`, 19.4 GiB; free space 2.3 → 22 GB)
and pausing the voice instance (:8051) to relieve RAM pressure.

- Server: `serve.py` + `--mmproj mmproj-qwen4-F16.gguf`, `--capacity 8192`, `--spec-k 0`,
  `ENGINE_NO_WMMA=1`, `ENGINE_DENSE_SQ=4`, `PYTHONPATH=/home/mcp-brain/pylibs` (deps from an
  extracted-wheel prefix; serve.py needs no fastapi/uvicorn — stdlib HTTP server).
- Load: **64.8 s total** — `ple: loaded SSD engram … rows=160003584` ✓ and
  `vision: loaded mmproj-qwen4-F16.gguf (27L hidden=1152 …, 888.9 MB VRAM)` ✓ — **no ViT hang**.
  Root cause of the old hang: RAM pressure from three concurrent instances. Shifter resident is
  16.5 GiB; gemma (~5 GiB) + expert (~6.5 GiB) + shifter do NOT fit the 26 GiB usable UMA budget.
  Rule for this box: one heavy instance at a time, or pause a neighbour for the test window.
- Test: `testdata/dogs.jpg` + "Wie viele Hunde sind auf diesem Bild?" → **"9"** in 14.2 s —
  identical to the proven llama.cpp :8050 result. Timings: prefill 136.75 tok/s (819 tok incl.
  image), decode 15.52 tok/s at `--spec-k 0` (chat traffic with `--spec-k 3` measures 14–19 tok/s).
- After the test: test server stopped, :8051/:8050 verified healthy again, results appended to
  `/home/mcp-brain/perf_log_qwen.md`.

Remaining validation before any production switch (llama.cpp → shifter on :8050): tool-call probes,
long sessions, multi-day stability. Then it is an ExecStart swap in the unit file.

## Tool-result round-trip crash — ROOT CAUSE & FIX (2027-01-01 ~19:00 UTC)

The validation battery hit a deterministic worker crash on tool-result round-trips
(assistant.tool_calls + tool-role message in history): `vkQueueSubmit failed:
VkResult -4` / "radv: Not enough memory for command submission", worker retired,
the affected request 500s, auto-recovery ~63 s. Reproduced 6/6 — independent of
capacity (16384/8192), tool grammar (--no-tool-grammar on/off), and disk cache
(fresh dir / disabled). Single-turn tool-call GENERATION (P1–P4) always passed.

**Isolation:** the standalone engine (build/engine, JSON-stdio protocol) with the
same prompt AND mmproj → passes. serve.py without mmproj → passes. serve.py with
mmproj → crashes. Engine-op instrumentation (SHIFTER_DEBUG_OPS) showed the
differentiator: serve.py's prefix-cache checkpoint loop fires up to FIVE state
snapshots (~63 MiB each, kv=False) per request on multi-turn conversations
(active_sys / active_preuser / active_query / active_split + prompt-save).
Standalone repro: 5 state snapshots fit, the 6th crashes radv.

**Root cause:** with --mmproj loaded the GPU-budget headroom is ~0.3 GiB
(resident 17.00 of ~17.3 GiB). Tool-role/multi-turn prompts generate ALL
checkpoint splits → the 5th/6th snapshot allocation exceeds the headroom →
vkQueueSubmit fails → worker crash. Single-turn requests have fewer splits →
survive. NOT a tool-role bug per se. (A second, real bug was found on the way:
chat_template.jinja's render_tool_calls expected dict arguments while the
OpenAI spec sends a JSON string → ValueError; fixed via a fromjson filter in
generation.py + a string-arguments branch in the model-dir template. Necessary
but NOT sufficient — the snapshot budget was the crash.)

**Fix:** fork `szsifko/cerebrum-shifter-680m` branch `fix/vision-snapshot-oom`, commit
`7173ec0`: skip checkpoint snapshots (pin + 4 active_* + ephemeral save) when
vision is loaded; PROMPT_SAVE (single 63 MiB state snapshot) and the live
"live@" cache remain. Result with mmproj loaded: **P1–P5 tool suite 5/5**
(P5 previously crashed on every attempt), follow-up turn within a tool
conversation OK, zero worker retirements. Trade-off: vision-loaded servers lose
the cross-conversation checkpoint layers (prefix cache weaker; within-conversation
live cache unaffected).

**Phase A validation status after fix:** tool-call generation ✓, tool-result
round-trip ✓ (with fix), long session (10 turns): prefix-cache hits 8/10, fact
recall ✓, instruction-following sloppy on one turn, 3/10 turns empty content
(likely thinking-channel artifact — serve.py default renders thinking; re-test
pending with the fix). Vision ✓ (see section above). Remaining before prod
switch: long-session re-test with fix, multi-day stability, then ExecStart swap.

## PRODUCTION: shifter on :8050 (2027-01-01 ~18:00 UTC)

`cerebrum-shifter.service` now serves the expert role on :8050 (EXL3 3.17bpw +
IQ4_NL engram + mmproj-F16, capacity 8192, --spec-k 3, --no-thinking, GPU DPM
auto). The llama.cpp Q3_K_XL unit stays installed-but-disabled for rollback.
Final fix chain on `szsifko/cerebrum-shifter-680m` master: 5409ae0 -> 7173ec0 ->
3f01223 -> 483973d -> ece95bf -> 6c49309 -> bfcfc2d -> 497b064.

The vision+tool crash needed THREE layers of root cause (each found by
reproducing the next observation):
1. Checkpoint snapshots (~63 MiB state each) exceeded the ~0.3 GiB GPU
   headroom on multi-turn/tool conversations (4 active + prompt_save = 315 MiB
   vs 252 MiB proven fit) - the tools header triggers active_sys, so even
   text-only tool conversations crashed pre-fix.
2. A vision request leaves ViT working-memory residue: post-vision headroom
   drops below 126 MiB -> only PROMPT_SAVE (63 MiB) reliably fits -> dynamic
   `vision_used` flag drops checkpoint layers from the first image on.
3. The vision encoding itself crashed after a text conversation because the
   previous turn's PROMPT_SAVE snapshot (63 MiB, fixed slot) was still
   resident during the ~250-317 MiB ViT encode -> reclaim now frees
   active+pinned+PROMPT_SAVE before the first image feed.

Final matrix green: text conversation, vision-after-text ("9", 6.1 s),
tool round-trip after vision, text+tools multi-turn 6/6, checkpoint cache
in growing conversations (snap@ hits, 34-41 tok re-prefill/turn).

Trade-off (documented): after the first image in a worker generation, that
generation runs PROMPT_SAVE-only until the next worker restart - short chats
stay at 1-3 s full-prefill; very long sessions lose checkpoint reuse. Future
options: capacity 16384 re-test, upstream clean snapshot failure instead of
radv crash, per-request ViT-residue tracking.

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
11. **Silent optional-component failures are the nastiest kind:** a filename-mismatch on the n-gram engram cost hours of misdirection (tokenizer suspicion) before the startup-log warning was connected to the output quality. Read your engine's warnings.