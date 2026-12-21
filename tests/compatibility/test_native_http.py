"""Compare observable effects through public clients on two isolated, offline profiles."""

import json
import os
import secrets
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.api.contracts import assert_design_schema
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Build the native server and CLI in the selected Cargo profile first.",
)

ROOT = Path(__file__).parents[2]
API = "/api/v1"
SUFFIX = ".exe" if sys.platform == "win32" else ""
BIN = ROOT / "target" / ("release" if os.environ.get("ZEEK_RELEASE") == "1" else "debug")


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


@pytest.fixture
def pair(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "legacy", user_home=tmp_path / "fake-user")
    with (
        TestClient(
            create_app(settings, start_executor=False),
            base_url="http://127.0.0.1:8765",
            client=("127.0.0.1", 50000),
        ) as legacy,
        native_client(tmp_path / "candidate") as native,
    ):
        yield legacy, native


def test_cli_health_uses_the_same_endpoint_as_studio(tmp_path):
    with native_client(tmp_path / "candidate") as client:
        expected = client.get(API + "/health").json()
        result = subprocess.run(
            [
                BIN / f"zeekagent{SUFFIX}",
                "--endpoint",
                f"127.0.0.1:{client.base_url.port}",
                "health",
            ],
            check=True,
            capture_output=True,
            timeout=10,
        )
        assert json.loads(result.stdout) == expected
        assert_design_schema("Health", expected)


def test_settings_identity_and_effective_defaults_match(pair):
    def settings(client):
        response = client.get(API + "/service/settings")
        assert response.status_code == 200
        data = response.json()
        assert_design_schema("ServiceSettings", data)
        return {k: v for k, v in data.items() if k not in ("created_at", "updated_at")}

    legacy, native = pair
    assert settings(legacy) == settings(native)


def test_workspace_registration_replays_even_after_the_directory_disappears(pair, tmp_path):
    project = tmp_path / "projects" / "Design"
    project.mkdir(parents=True)
    request = {"root_path": str(project), "aliases": ["design-global"]}
    headers = {"idempotency-key": "register"}
    first = [c.post(API + "/workspaces", json=request, headers=headers) for c in pair]
    project.rmdir()
    for client, response in zip(pair, first, strict=True):
        assert response.status_code == 201, response.text
        resource = response.json()
        assert_design_schema("Workspace", resource)
        assert resource["root_path"] == str(project.resolve())
        assert resource["name"] == "Design"
        replay = client.post(API + "/workspaces", json=request, headers=headers)
        assert replay.status_code == response.status_code
        assert replay.headers["etag"] == response.headers["etag"] == '"1"'
        assert replay.json() == resource
        assert client.get(response.headers["location"]).json() == resource


def test_artifact_metadata_and_downloads_survive_wire_round_trip(pair):
    for client in pair:
        response = client.post(
            API + "/artifacts",
            files={"file": ("../../report.txt", b"two lines\nof text", "text/plain")},
            headers={"Idempotency-Key": "upload"},
        )
        assert response.status_code == 201, response.text
        artifact = response.json()
        assert_design_schema("Artifact", artifact)
        assert artifact["filename"] == "report.txt"
        result = client.get(artifact["content_url"], headers={"Range": "bytes=-4"})
        assert result.status_code == 206
        assert result.content == b"text"
        assert result.headers["etag"] == f'"{artifact["digest"]}"'
        assert result.headers["content-range"] == "bytes 13-16/17"
        assert result.headers["content-disposition"] == "attachment; filename*=UTF-8''report.txt"


@pytest.mark.parametrize(
    ("method", "path", "payload", "headers"),
    [
        ("PATCH", "/service/settings", {}, {"Idempotency-Key": "no-condition"}),
        ("POST", "/workspaces", {}, {"Idempotency-Key": "bad-input"}),
        ("GET", "/events?session_id=a&run_id=b", None, {}),
        ("GET", "/workspaces?limit=201", None, {}),
        ("GET", "/sessions/missing", None, {}),
        ("GET", "/health", None, {"Origin": "https://invalid.example"}),
    ],
)
def test_error_codes_match(pair, method, path, payload, headers):
    def outcome(client):
        response = client.request(method, API + path, json=payload, headers=headers)
        assert not response.is_success
        error = response.json()
        assert_design_schema("ErrorResponse", error)
        assert response.headers["X-Request-ID"] == error["error"]["request_id"]
        return response.status_code, error["error"]["code"]

    legacy, native = pair
    assert outcome(legacy) == outcome(native)


def test_configuration_notification_satisfies_the_shared_schema(tmp_path):
    with (
        native_client(tmp_path / "candidate") as client,
        client.stream("GET", API + "/events") as stream,
    ):
        response = client.patch(
            API + "/service/settings",
            json={"limits": {"tool_timeout_seconds": 31}},
            headers={"Idempotency-Key": "limit", "If-Match": '"1"'},
        )
        assert response.status_code == 200
        frame = next(line[6:] for line in stream.iter_lines() if line.startswith("data: "))
        event = json.loads(frame)
        assert event["type"] == "configuration.changed"
        assert_design_schema("ConfigurationEventPayload", event["payload"])
