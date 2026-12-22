"""Studio sends a scope preview followed by a separately confirmed, idempotent move."""

import json
import os
import secrets
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, native_client, post, resource, wait_job
from tests.compatibility.test_native_runtime import FINAL, response

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires native service."
)


@contextmanager
def destination(token):
    authorized = []

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, value):
            authorized.append(self.headers.get("Authorization") == f"Bearer {token}")
            data = json.dumps(value).encode()
            self.send_response(200 if authorized[-1] else 401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            assert self.path == "/v1/models"
            self.reply({"data": [{"id": "fixture", "object": "model"}]})

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            data = json.loads(self.rfile.read(int(self.headers["content-length"])))
            self.reply(response('{"status":"ok"}' if "JSON" in str(data["messages"][0]) else "OK"))

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        thread = Thread(target=server.serve_forever, args=(0.04,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", authorized
        finally:
            server.shutdown()
            thread.join(timeout=2)


def create(client, endpoint, variable):
    cred = post(
        client,
        "/credentials",
        {
            "source": "env",
            "env_var": variable,
            "kind": "provider_api_key",
            "write_scope": {"scope": "user"},
        },
    )
    assert_design_schema("Credential", cred)
    assert resource(client, "/credentials/" + cred["id"])["status"] == "available"
    installed = post(
        client,
        "/providers",
        {
            "definition": {
                "name": "controlled",
                "protocol": "openai_chat",
                "base_url": endpoint,
                "credential_ref": cred["id"],
                "model_profiles": [
                    {
                        "name": "fixture",
                        "tool_calling": False,
                        "structured_output": False,
                        "vision": False,
                        "context_window_tokens": 32768,
                        "max_output_tokens": 4096,
                    }
                ],
            },
            "enabled": True,
            "write_scope": {"scope": "user"},
        },
    )
    return cred, installed


def preview(client, resource_id, version, target):
    path = API + "/providers/" + resource_id + "/scope-preview"
    result = client.post(path, json={"write_scope": target}, headers={"If-Match": f'"{version}"'})
    assert result.status_code == 200, result.text
    data = result.json()
    assert_design_schema("ProviderScopePreview", data)
    assert not data["blockers"]
    return data


def migrate(client, base, plan, confirm, key, status):
    body = {
        "write_scope": plan["target_scope"],
        "preview_digest": plan["digest"],
        "copy_credentials": confirm,
    }
    return post(
        client,
        "/providers/" + base["id"] + "/scope",
        body,
        key=key,
        headers={"If-Match": f'"{base["version"]}"'},
        status=status,
    )


def test_workspace_scope_copy_requires_consent_and_restarts_with_the_same_provider_id(
    tmp_path, monkeypatch
):
    profile = tmp_path / "isolated"
    workspace = tmp_path / "project"
    workspace.mkdir()
    key = "ZEEK_SYNTHETIC_" + secrets.token_hex(12).upper()
    token = secrets.token_hex(18)
    monkeypatch.setenv(key, token)
    with destination(token) as (endpoint, seen):
        with native_client(profile) as client:
            owner = post(client, "/workspaces", {"root_path": str(workspace)})["id"]
            credential, base = create(client, endpoint, key)
            target = {"scope": "workspace", "workspace_id": owner}
            plan = preview(client, base["id"], base["version"], target)
            assert plan["credential_copies"] == [credential["id"]]
            migrate(client, base, plan, False, "denied", 422)
            changed = migrate(client, base, plan, True, "confirmed", 200)
            assert_design_schema("ProviderScopeMigrationResult", changed)
            new_provider = changed["provider"]
            copies = changed["copied_credential_ids"]
            assert copies == [new_provider["definition"]["credential_ref"]]
            assert copies[0] != credential["id"]
            assert token not in str([plan, credential, changed])
            assert not seen
        with native_client(profile) as client:
            assert migrate(client, base, plan, True, "confirmed", 200) == changed
            assert resource(client, "/credentials/" + copies[0])["status"] == "available"
            path = "/providers/" + new_provider["id"]
            assert resource(client, path)["definition"] == new_provider["definition"]
            discovered = wait_job(client, post(client, path + "/models/discover", {}, status=202))
            assert discovered["status"] == "succeeded", discovered
            ref = new_provider["id"] + "/fixture"
            probe = wait_job(
                client,
                post(client, path + "/tests", {"test_kind": "chat", "model_ref": ref}, status=202),
            )
            assert probe["status"] == "succeeded" and probe["result"]["valid"], probe
            opened = post(
                client,
                "/sessions",
                {
                    "model_ref": ref,
                    "workspace_id": owner,
                    "permission_level": "workspace_readonly",
                    "execution_mode": "trusted_local",
                    "harness_mode": "sim",
                    "input": {
                        "content_blocks": [{"type": "text", "text": "Confirm the local change."}]
                    },
                },
            )
            assert (
                resource(client, "/runs/" + opened["run"]["run_id"], FINAL)["status"] == "succeeded"
            )
            assert (
                resource(client, "/jobs/" + opened["title_job_id"], FINAL)["status"] == "succeeded"
            )
            assert len(seen) >= 4 and all(seen)
            assert token not in (workspace / ".zeek" / "config.yaml").read_text(encoding="utf8")
        assert token.encode() not in (profile / "native.sqlite3").read_bytes()


def test_moving_between_workspaces_never_rewrites_an_unrelated_profile(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    unrelated = profile / "config.yaml"
    content = b'# User comments are outside both scopes.\r\nschema_version: "1.0"\r\n'
    with native_client(profile) as client:
        unrelated.write_bytes(content)
        source = tmp_path / "Source"
        target = tmp_path / "Destination"
        source.mkdir()
        target.mkdir()
        original = post(client, "/workspaces", {"root_path": str(source)})
        destination = post(client, "/workspaces", {"root_path": str(target)})
        installed = post(
            client,
            "/providers",
            {
                "definition": {
                    "name": "local-copy",
                    "protocol": "openai_chat",
                    "base_url": "http://127.0.0.1:47005/v1",
                    "model_profiles": [
                        dict(
                            name="fixture",
                            context_window_tokens=32768,
                            max_output_tokens=4096,
                            vision=False,
                            tool_calling=False,
                            structured_output=False,
                        )
                    ],
                },
                "enabled": True,
                "write_scope": {"scope": "workspace", "workspace_id": original["id"]},
            },
        )
        plan = preview(
            client,
            installed["id"],
            installed["version"],
            {"scope": "workspace", "workspace_id": destination["id"]},
        )
        assert unrelated.read_bytes() == content and str(unrelated) not in str(plan)
        moved = migrate(client, installed, plan, False, "scope-move", 200)
        assert moved["provider"]["source"]["scope_id"] == destination["id"]
        assert unrelated.read_bytes() == content
        assert b"local-copy" in (target / ".zeek" / "config.yaml").read_bytes()
        assert b"local-copy" not in (source / ".zeek" / "config.yaml").read_bytes()
