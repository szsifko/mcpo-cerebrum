#!/usr/bin/env bash
# Portable llama.cpp benchmark runner for MoE models (e.g. Qwen4-35B-A3B).
# Usage: ./run_bench.sh <model-part1.gguf> [--llama-bench PATH] [extra llama-bench args...]
#
# Defaults mirror the validated house setup:
#   -p 128 -n 128 -b 128 -ub 64 --load-mode mmap -r 1
# For MoE models prefer '--n-cpu-moe N' with '-ngl 99' instead of naive
# layer splitting ('-ngl 32' fragments the graph and tanks throughput).
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "usage: $0 <model-part1.gguf> [--llama-bench /path/to/llama-bench] [extra args...]" >&2
  exit 1
fi

MODEL="$1"; shift
BIN="${LLAMA_BENCH:-llama-bench}"
EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    --llama-bench) BIN="$2"; shift 2 ;;
    *) EXTRA+=("$1"); shift ;;
  esac
done

ARGS=(-m "$MODEL" -p 128 -n 128 -b 128 -ub 64 --load-mode mmap -r 1)
if [ ${#EXTRA[@]} -eq 0 ]; then
  ARGS+=(-ngl 99 --n-cpu-moe 46)   # sane default for A3B-class MoE on small GPUs
fi

LLAMA_SET_BATCHES=1 exec "$BIN" "${ARGS[@]}" "${EXTRA[@]}"