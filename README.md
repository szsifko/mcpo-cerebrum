# mcpo-cerebrum

SSH exec bridge to a dedicated compute node. Lets an assistant run benchmarks and installations on
that node autonomously instead of copy-pasting commands. Runs as part of a Docker Compose stack on a
separate host, port **8020**.

Follows the established helper-service pattern (`mcpo-internet-fetch`, `mcpo-chromium-viewer`): plain
FastAPI server exposing an OpenAPI **3.0.3** spec (what Open WebUI parses), protected by an API key
middleware — not a raw MCP endpoint.

> **Placeholders:** addresses, hostnames, usernames and key/config paths are replaced by
> `<compute-node>`, `<stack-host>`, `<service-user>`, `<key-dir>`, `<owner>`. The real values live in
> the deployment host's `.env` and in private ops documentation — never in this repository.

## Tools

| Endpoint | Body | Returns |
|---|---|---|
| `POST /exec` | `{"command": "...", "timeout_s": 60}` | `{stdout, stderr, exit_code}` |
| `POST /read_tail` | `{"path": "...", "lines": 50}` | `{path, lines, content}` — restricted to the service user's home |
| `GET /health` | – | `{"ok": true}` (no auth) |

Every exec call is logged (UTC timestamp, command, exit code) to stdout → `docker logs mcpo-cerebrum`.
Output is truncated at 20 000 chars so one tool call cannot blow up the model context.

## Benchmarks

This repo doubles as the home for llama.cpp tuning results on the node:

- [`bench/run_bench.sh`](bench/run_bench.sh) — portable benchmark runner (validated defaults for MoE models).
- [`bench/RESULTS.md`](bench/RESULTS.md) — measured pp/tg numbers per quant/config plus lessons learned
  (MoE offload via `--n-cpu-moe`, K-quants vs IQ-quants on RDNA2 iGPUs).
- [`bench/RESULTS-2027-01-02.md`](bench/RESULTS-2027-01-02.md) — addendum: GTT raise via kernel
  parameters (device budgets 17.3 → 22.0 GiB), context window 8192 → 16384 and what it costs in KV,
  the server's capacity-guard behaviour, a compaction proof, and a controlled prefill/decode bench
  (355 t/s prefill, 18.6 t/s decode at 4.4K prompt — plus why degenerate prompts ruin decode numbers).

Contributions welcome: post your own machine/quant/config rows with `-r` values noted.

## Environment

| Var | Default | Meaning |
|---|---|---|
| `API_KEY` | – | Bearer/X-API-Key required on all endpoints except `/health` |
| `CEREBRUM_HOST` | – (required) | compute node address |
| `CEREBRUM_PORT` | `22` | SSH port |
| `CEREBRUM_USER` | – (required) | dedicated SSH user on the compute node |
| `SSH_KEY_PATH` | – (required) | private key path inside the container (read-only mount, never committed) |

`CEREBRUM_HOST`, `CEREBRUM_USER` and `SSH_KEY_PATH` deliberately have **no defaults**: a missing
value fails loudly with a clear error instead of connecting somewhere unexpected.

## Compute node prerequisites (one-time, manual)

1. Dedicated user `<service-user>`, login **only** via ed25519 key (`authorized_keys`).
2. No full sudo: sudoers entries for the allowed tools only, e.g.
   `<service-user> ALL=(root) NOPASSWD: /path/to/llama-bench, /path/to/llama-cli`.
   apt/cmake deliberately excluded — those stay on a manual path.
3. Read access to the files being benchmarked, e.g.
   `setfacl -R -m u:<service-user>:rX <models-dir>`. Note that the home directory of the owner also
   needs traversal permission, otherwise the ACL has no effect:
   `setfacl -m u:<service-user>:x /home/<owner>`.
4. Optional: membership in the `render` group for GPU access (`/dev/dri`).
5. Exec logging: sudo already logs to the journal/auth.log; the service additionally logs every call
   on the connector side.

Note: SSH runs commands **as `<service-user>`** — anything needing root must go through the
sudoers-whitelisted binaries; everything else is confined by normal user permissions. `$HOME` in that
session is the service user's home, not the owner's.

## Deploy (on the stack host, via the compose stack)

```bash
# 1. key material (private key stays on the stack host, read-only mount)
sudo mkdir -p <key-dir>
sudo cp id_ed25519 <key-dir>/ && sudo chmod 600 <key-dir>/id_ed25519

# 2. dedicated API key + node coordinates in the stack .env (never committed)
echo "MCPO_CEREBRUM_KEY=$(openssl rand -hex 32)" >> .env
# also set: CEREBRUM_HOST, CEREBRUM_PORT, CEREBRUM_USER, SSH_KEY_PATH

# 3. stack update
git clone https://github.com/szsifko/mcpo-cerebrum.git <clone-dir>   # if missing
git pull
docker compose up -d --build mcpo-cerebrum
```

## Verify

```bash
curl -s http://<stack-host>:8020/health          # expect {"ok":true}
curl -s -X POST http://<stack-host>:8020/exec \
  -H "Authorization: Bearer $MCPO_CEREBRUM_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"command":"hostname; free -h | head -3"}'
```
