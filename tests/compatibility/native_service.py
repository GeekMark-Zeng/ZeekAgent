"""Offline, process-isolated tests against the selected native executable."""

import json
import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import httpx

ROOT = Path(__file__).parents[2]
API = "/api/v1"
SUFFIX = ".exe" if sys.platform == "win32" else ""
PACKAGED = os.environ.get("ZEEK_TEST_PACKAGED") == "1"
BIN = (
    ROOT / "desktop-resources/core-runtime"
    if PACKAGED
    else ROOT / "target" / ("release" if os.environ.get("ZEEK_RELEASE") == "1" else "debug")
)


@contextmanager
def native_client(directory: Path):
    nonce = secrets.token_hex(16)
    with subprocess.Popen(
        [
            BIN / f"zeekagent-server{SUFFIX}",
            "--data-dir",
            directory,
            "--port",
            "0",
            "--nonce",
            nonce,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as server:
        try:
            server.stdin.write(f"browser_pair {secrets.token_hex(32)}\n")
            server.stdin.flush()
            header, raw = server.stdout.readline(4096).split(" ", 1)
            assert header == "STUDIO_CORE_READY"
            notice = json.loads(raw)
            assert notice["nonce"] == nonce and notice["pid"] == server.pid
            assert notice["endpoint"].startswith("http://127.0.0.1:")
            with httpx.Client(base_url=notice["endpoint"], trust_env=False, timeout=8) as client:
                yield client
            server.stdin.write("shutdown\n")
            server.stdin.flush()
            assert server.wait(10) == 0
        finally:
            if server.poll() is None:
                server.kill()
                server.wait(5)


@contextmanager
def local_model(respond):
    """Callers supply only a loopback response function, with no service process substitutions."""
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def exchange(self, data):
            observed.append((self.command, self.path, data))
            value = respond(self.command, self.path, data)
            if value is None:
                self.close_connection = True
                return
            code, content, mime, *rest = (
                value
                if isinstance(value, tuple)
                else (200, json.dumps(value).encode(), "application/json")
            )
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            if rest:
                for name, header in rest[0].items():
                    self.send_header(name, header)
            self.end_headers()
            try:
                self.wfile.write(content)
            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                # A cancelled probe may release its socket before the delayed reply.
                pass

        def do_GET(self):
            self.exchange(None)

        def do_POST(self):
            self.exchange(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.04,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", observed
        finally:
            server.shutdown()
            thread.join(timeout=2)


def post(client, path, data, key=None, status=201, headers=None):
    response = client.post(
        API + path,
        headers={"Idempotency-Key": key or secrets.token_hex(16), **(headers or {})},
        json=data,
    )
    assert response.status_code == status, (response.status_code, response.json())
    return response.json()


def provider(client, endpoint, tools=False, protocol="openai_chat"):
    definition = {
        "name": "controlled",
        "protocol": protocol,
        "base_url": endpoint,
        "model_profiles": [
            {
                "name": "fixture",
                "context_window_tokens": 1_050_000,
                "max_output_tokens": 128_000,
                "vision": False,
                "tool_calling": tools,
                "structured_output": False,
            }
        ],
    }
    return post(
        client,
        "/providers",
        {"definition": definition, "enabled": True, "write_scope": {"scope": "user"}},
    )


def wait_job(client, job, seconds=8):
    deadline = time.monotonic() + seconds
    while True:
        item = client.get(job["links"]["job"]).raise_for_status().json()
        if item["status"] not in {"running", "queued", "cancelling"}:
            return item
        assert time.monotonic() < deadline, item
        time.sleep(0.02)


def begin(client, text, project=None, key=None, **options):
    workspace = None
    if project is not None:
        workspace = post(client, "/workspaces", {"root_path": str(project)})["id"]
    return post(
        client,
        "/sessions",
        {
            "input": {"content_blocks": [{"type": "text", "text": text}]},
            "model_ref": "controlled/fixture",
            "workspace_id": workspace,
            "harness_mode": "sim",
            "permission_level": "workspace_readonly",
            "execution_mode": "trusted_local",
            **options,
        },
        key,
    )


def resource(client, path, statuses=(), seconds=8):
    deadline = time.monotonic() + seconds
    while True:
        data = client.get(API + path).raise_for_status().json()
        if not statuses or data["status"] in statuses:
            return data
        assert time.monotonic() < deadline, (path, data["status"], data.get("diagnostics"))
        time.sleep(0.02)
