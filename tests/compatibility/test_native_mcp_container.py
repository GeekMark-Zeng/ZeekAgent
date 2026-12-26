"""Isolated stdio must never implicitly gain access to a trusted host process."""

import os
import secrets
from contextlib import contextmanager

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_mcp_questions import pytestmark as pytestmark
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path


@contextmanager
def isolated(tmp_path, *, unbound=False, readonly=False):
    project = None if unbound else tmp_path / "workspace"
    if project:
        project.mkdir()
    with (
        local_model(route(lambda _: response("Ready."))) as (model, _),
        native_client(tmp_path / "profile") as client,
    ):
        provider(client, model)
        first = begin(
            client,
            "Hello",
            project,
            permission_level="workspace_readonly" if readonly else "workspace_full",
            execution_mode="isolated",
            harness_mode="standard",
        )
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        yield client, first["session"]["id"]


def declare(client, **options):
    server = post(
        client,
        "/mcp-servers",
        {
            "name": "isolated",
            "write_scope": {"scope": "user"},
            "enabled": True,
            "connection": {
                "transport": "stdio",
                "execution_mode": "isolated",
                "command": "node",
                "args": ["--version"],
                **options,
            },
        },
    )
    return "/mcp-servers/" + server["id"] + "/connections"


def connect(client, target, session, **context):
    return client.post(
        API + target,
        headers={"Idempotency-Key": secrets.token_hex(16)},
        json={"session_id": session, "execution_context": {"mode": "isolated", **context}},
    )


@pytest.mark.parametrize(
    "unbound,options",
    [
        (True, {"command": "/usr/local/bin/python"}),
        (False, {"command": "/usr/local/bin/python"}),
        (False, {"cwd": "/workspace"}),
        (False, {"env": {"LABEL": "$SYNTHETIC_LABEL"}}),
        (False, {"network_targets": [{"host": "example.invalid", "port": 443}]}),
        (False, {"workspace_access": "workspace_full"}),
    ],
)
def test_missing_linux_image_blocks_the_connection_before_any_startup_job(
    tmp_path, unbound, options
):
    with isolated(tmp_path, unbound=unbound) as (client, session):
        target = declare(client, **options)
        blocked = connect(client, target, session)
        assert blocked.status_code == 503, blocked.text
        assert blocked.json()["error"]["code"] == "dependency_unavailable"
        assert "Linux" in blocked.json()["error"]["message"]
        assert resource(client, target)["items"] == []


@pytest.mark.parametrize("cwd", ["/outside", "/workspace/../outside", "C:/outside"])
def test_linux_working_directory_must_remain_inside_the_isolated_copy(tmp_path, cwd):
    with isolated(tmp_path) as (client, session):
        target = declare(client, command="/usr/local/bin/python", cwd=cwd)
        assert connect(client, target, session).status_code == 422
        assert resource(client, target)["items"] == []


def test_readonly_cannot_request_a_writable_mount_even_when_no_image_is_configured(tmp_path):
    with isolated(tmp_path, readonly=True) as (client, session):
        target = declare(client, workspace_access="workspace_full")
        assert connect(client, target, session).status_code == 403
        assert resource(client, target)["items"] == []


def test_a_local_server_cannot_run_on_a_host_with_only_one_of_the_two_opt_ins(tmp_path):
    with isolated(tmp_path) as (client, session):
        target = declare(client, execution_mode="trusted_local", trusted_host=True)
        assert connect(client, target, session).status_code == 403
        assert resource(client, target)["items"] == []


@pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1", reason="Requires the Windows broker."
)
def test_an_existing_readonly_windows_binding_still_requires_startup_review(tmp_path):
    with isolated(tmp_path) as (client, session):
        target = declare(client, workspace_access="workspace_readonly")
        queued = connect(client, target, session)
        assert queued.status_code == 201, queued.text
        job = resource(client, "/jobs/" + queued.json()["job_id"], FINAL)
        assert job["status"] == "waiting_approval"
        (approval,) = job["approval_ids"]
        ticket = resource(client, "/approvals/" + approval)
        assert ticket["allowed_grant_scopes"] == ["none"]
        assert ticket["target"]["session_id"] == session
