"""SSH exec bridge to a dedicated compute node.

Exposes two tools as an OpenAPI 3.0.3 server (the format Open WebUI parses):
  - POST /exec       run a shell command on the compute node, return stdout/stderr/exit_code
  - POST /read_tail  read the last N lines of a file under the service user's home

Auth: same pattern as internet-fetch / chromium-viewer (API key middleware,
Bearer or X-API-Key). Every exec call is logged with timestamp, command and
exit code (stdout -> docker logs).

Connection coordinates come from the environment only (host address, port, SSH
user, private key path) - no defaults with real values are baked in, so a
misconfigured deployment fails loudly instead of connecting somewhere else.
"""
import os
import posixpath
import shlex
from datetime import datetime, timezone

import paramiko
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

API_KEY = os.environ.get("API_KEY", "")
HOST = os.environ.get("CEREBRUM_HOST", "")
PORT = int(os.environ.get("CEREBRUM_PORT", "22"))
USER = os.environ.get("CEREBRUM_USER", "")
KEY_PATH = os.environ.get("SSH_KEY_PATH", "")

HOME = f"/home/{USER}" if USER else ""
MAX_OUTPUT = 20000          # truncate results so a tool call cannot blow up the context
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 600
MAX_LINES = 500

REQUIRED_ENV = ("CEREBRUM_HOST", "CEREBRUM_USER", "SSH_KEY_PATH")

SPEC = {
    "openapi": "3.0.3",
    "info": {
        "title": "compute-node",
        "description": "Run commands and read logs on the compute node (SSH).",
        "version": "1.0",
    },
    "paths": {
        "/exec": {
            "post": {
                "operationId": "exec",
                "summary": "Run a shell command on the compute node",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "command": {"type": "string"},
                                    "timeout_s": {"type": "integer", "description": f"Timeout in seconds (default {DEFAULT_TIMEOUT}, max {MAX_TIMEOUT})."},
                                },
                                "required": ["command"],
                            }
                        }
                    },
                },
                "responses": {"200": {"description": "stdout/stderr/exit_code", "content": {"application/json": {"schema": {"type": "object"}}}}}},
            }
        },
        "/read_tail": {
            "post": {
                "operationId": "read_tail",
                "summary": "Read the last lines of a log file (restricted to the service user's home)",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "path": {"type": "string"},
                                    "lines": {"type": "integer", "description": f"Number of lines (default 50, max {MAX_LINES})."},
                                },
                                "required": ["path"],
                            }
                        }
                    },
                },
                "responses": {"200": {"description": "File tail", "content": {"application/json": {"schema": {"type": "object"}}}}}},
            }
        },
    },
}


def _presented_token(request: Request) -> str:
    """Extract the API token from X-API-Key or an Authorization: Bearer header."""
    hdr = request.headers.get("x-api-key", "")
    if hdr:
        return hdr.strip()
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def _missing_env() -> list[str]:
    """Return the names of required connection settings that are not configured."""
    values = {"CEREBRUM_HOST": HOST, "CEREBRUM_USER": USER, "SSH_KEY_PATH": KEY_PATH}
    return [name for name in REQUIRED_ENV if not values[name]]


app = FastAPI(openapi_url=None)


@app.middleware("http")
async def api_key_guard(request: Request, call_next):
    # Require the configured API key on every endpoint except the health check.
    if API_KEY and request.url.path != "/health":
        if _presented_token(request) != API_KEY:
            return PlainTextResponse("Unauthorized", status_code=401)
    return await call_next(request)


def _log(message: str) -> None:
    print(f"{datetime.now(timezone.utc).isoformat()} {message}", flush=True)


def _ssh_client() -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    # LAN-only host, key-only auth; host keys are not persisted in the container.
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    pkey = paramiko.Ed25519Key.from_private_key_file(KEY_PATH)
    client.connect(HOST, port=PORT, username=USER, pkey=pkey, timeout=10)
    return client


def _truncate(text: str) -> str:
    if len(text) > MAX_OUTPUT:
        return text[:MAX_OUTPUT] + f"\n... [truncated, {len(text) - MAX_OUTPUT} chars omitted]"
    return text


def _safe_remote_path(path: str) -> str | None:
    """Resolve path against HOME and reject anything outside it."""
    if not path or not HOME:
        return None
    full = posixpath.normpath(path if path.startswith("/") else posixpath.join(HOME, path))
    if full != HOME and not full.startswith(HOME + "/"):
        return None
    return full


def _run(command: str, timeout_s: int) -> dict:
    """Execute one command over SSH and always log the call."""
    missing = _missing_env()
    if missing:
        message = "misconfigured: missing " + ", ".join(missing)
        _log(f"exec FAILED cmd={command!r} error={message}")
        return {"stdout": "", "stderr": message, "exit_code": -1}
    client = None
    try:
        client = _ssh_client()
        _stdin, stdout, stderr = client.exec_command(command, timeout=timeout_s)
        out = stdout.read(MAX_OUTPUT * 4).decode("utf-8", "replace")
        err = stderr.read(MAX_OUTPUT * 4).decode("utf-8", "replace")
        code = stdout.channel.recv_exit_status()
        _log(f"exec exit={code} cmd={command!r}")
        return {"stdout": _truncate(out), "stderr": _truncate(err), "exit_code": code}
    except Exception as e:
        _log(f"exec FAILED cmd={command!r} error={e}")
        return {"stdout": "", "stderr": f"SSH/exec error: {e}", "exit_code": -1}
    finally:
        if client is not None:
            client.close()


@app.get("/openapi.json")
async def openapi():
    return JSONResponse(SPEC)


@app.get("/health")
async def health():
    ok = not _missing_env()
    return JSONResponse({"ok": ok, "misconfigured": _missing_env()}, status_code=200 if ok else 503)


@app.post("/exec")
async def exec_command(request: Request):
    body = await request.json()
    command = str(body.get("command", "")).strip()
    if not command:
        return JSONResponse({"error": "Missing 'command'."}, status_code=400)
    try:
        timeout_s = int(body.get("timeout_s", DEFAULT_TIMEOUT))
    except (TypeError, ValueError):
        timeout_s = DEFAULT_TIMEOUT
    timeout_s = max(1, min(timeout_s, MAX_TIMEOUT))
    return JSONResponse(_run(command, timeout_s))


@app.post("/read_tail")
async def read_tail(request: Request):
    body = await request.json()
    path = _safe_remote_path(str(body.get("path", "")))
    if path is None:
        return JSONResponse(
            {"error": "Path not allowed (or service user home unknown)."},
            status_code=403,
        )
    try:
        lines = int(body.get("lines", 50))
    except (TypeError, ValueError):
        lines = 50
    lines = max(1, min(lines, MAX_LINES))
    result = _run(f"tail -n {lines} -- {shlex.quote(path)}", DEFAULT_TIMEOUT)
    if result["exit_code"] != 0:
        return JSONResponse(result, status_code=404)
    return JSONResponse({"path": path, "lines": lines, "content": result["stdout"]})
