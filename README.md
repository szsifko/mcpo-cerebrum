# mcpo-cerebrum

SSH exec bridge to the **cerebrum** compute node (`192.168.50.150`). Lets the assistant
run benchmarks and installations on cerebrum autonomously instead of copy-pasting
commands. Runs as part of `mcpo-stack` on the mcpo host (`.105`), port **8020**.

Follows the established helper-service pattern (`mcpo-internet-fetch`,
`mcpo-chromium-viewer`): plain FastAPI server exposing an OpenAPI **3.0.3** spec
(what Open WebUI parses), protected by an API key middleware — not a raw MCP endpoint.

## Tools

| Endpoint | Body | Returns |
|---|---|---|
| `POST /exec` | `{"command": "...", "timeout_s": 60}` | `{stdout, stderr, exit_code}` |
| `POST /read_tail` | `{"path": "...", "lines": 50}` | `{path, lines, content}` — restricted to `/home/mcp-brain` |
| `GET /health` | – | `{"ok": true}` (no auth) |

Every exec call is logged (UTC timestamp, command, exit code) to stdout → `docker logs mcpo-cerebrum`.
Output is truncated at 20 000 chars so one tool call cannot blow up the model context.

## Benchmarks

This repo doubles as the home for llama.cpp tuning results on the node:

- [`bench/run_bench.sh`](bench/run_bench.sh) — portable benchmark runner (validated defaults for MoE models).
- [`bench/RESULTS.md`](bench/RESULTS.md) — measured pp/tg numbers per quant/config plus lessons learned
  (MoE offload via `--n-cpu-moe`, K-quants vs IQ-quants on RDNA2 iGPUs).

Contributions welcome: post your own machine/quant/config rows with `-r` values noted.

## Environment

| Var | Default | Meaning |
|---|---|---|
| `API_KEY` | – | Bearer/X-API-Key required on all endpoints except `/health` |
| `CEREBRUM_HOST` | `192.168.50.150` | cerebrum address |
| `CEREBRUM_PORT` | `22` | SSH port |
| `CEREBRUM_USER` | `mcp-brain` | Dedicated SSH user on cerebrum |
| `SSH_KEY_PATH` | `/opt/mcpo/cerebrum/id_ed25519` | Private key (read-only mount, never committed) |

## cerebrum prerequisites (one-time, manual)

1. Dedicated user `mcp-brain`, login **only** via ed25519 key (`authorized_keys`).
2. No full sudo: sudoers entries for the allowed tools only, e.g.
   `mcp-brain ALL=(root) NOPASSWD: /path/to/llama-bench, /path/to/llama-cli`.
   apt/cmake deliberately excluded — those stay on a manual path.
3. Read access to the model files for benchmarks, e.g.
   `setfacl -R -m u:mcp-brain:rX /home/<user>/models`. Note the parent home directory also needs
   traversal permission for the ACL to take effect: `setfacl -m u:mcp-brain:x /home/<user>`.
4. cerebrum-side exec logging: sudo already logs to the journal/auth.log; the service
   additionally logs every call on the connector side.

Note: SSH runs commands **as `mcp-brain`** — anything needing root must go through the
sudoers-whitelisted binaries; everything else is confined by normal user permissions.

## Deploy (on `.105`, via `mcpo-stack`)

```bash
# 1. key material (private key stays on .105, read-only mount)
sudo mkdir -p /opt/mcpo/cerebrum
sudo cp id_ed25519 /opt/mcpo/cerebrum/ && sudo chmod 600 /opt/mcpo/cerebrum/id_ed25519

# 2. dedicated API key in /opt/mcpo/.env (never committed)
echo "MCPO_CEREBRUM_KEY=$(openssl rand -hex 32)" | sudo tee -a /opt/mcpo/.env

# 3. stack update
cd /opt/mcpo
git clone https://github.com/szsifko/mcpo-cerebrum.git /opt/mcpo-cerebrum   # if missing
git pull
docker compose up -d --build mcpo-cerebrum
```

## Verify

```bash
curl -s http://192.168.50.150:8020/health          # from .105 -> expect {"ok":true}
curl -s -X POST http://192.168.50.150:8020/exec \
  -H "Authorization: Bearer $MCPO_CEREBRUM_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"command":"hostname; free -h | head -3"}'   # the reachability test from the chat
```

Spec: `ai-workspace` repo, `docs/mcpo-cerebrum.md`.