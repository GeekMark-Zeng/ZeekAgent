"""Isolated stdio must never implicitly gain access to a trusted host process."""

import json
import os
import secrets
from contextlib import contextmanager

import pytest
import yaml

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


IMAGE = "sha256:" + "1" * 64


def configure(root, **options):
    file = root / "config.yaml"
    data = yaml.safe_load(file.read_text(encoding="utf-8")) if file.exists() else {}
    data.setdefault("settings", {})["sandbox"] = {"enabled": True, "image": IMAGE, **options}
    file.write_text(json.dumps(data), encoding="utf-8")


def startup(client, target, session):
    result = connect(client, target, session)
    assert result.status_code == 201, result.text
    queued = result.json()
    job = resource(client, "/jobs/" + queued["job_id"], FINAL)
    assert job["status"] == "waiting_approval", job
    (review,) = job["approval_ids"]
    return queued, resource(client, "/approvals/" + review)


@pytest.mark.parametrize("unbound", [False, True])
def test_a_missing_directory_in_the_approved_copy_cannot_queue_a_startup(tmp_path, unbound):
    with isolated(tmp_path, unbound=unbound) as (client, session):
        configure(tmp_path / "profile")
        if not unbound:
            (tmp_path / "workspace" / "created-later").mkdir()
        target = declare(client, command="/usr/bin/tool", cwd="/workspace/created-later")
        assert connect(client, target, session).status_code == 422
        assert resource(client, target)["items"] == []


@pytest.mark.parametrize("scope", ["user", "workspace"])
def test_a_readonly_agent_override_on_disk_prevents_a_writable_review(tmp_path, scope):
    with isolated(tmp_path) as (client, session):
        configure(tmp_path / "profile")
        target = declare(client, workspace_access="workspace_full")
        root = tmp_path / "profile" if scope == "user" else tmp_path / "workspace" / ".zeek"
        directory = root / "agents"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "zeekagent.yaml").write_text(
            json.dumps(
                {
                    "name": "zeekagent",
                    "type": "main",
                    "extends": "builtin",
                    "permission": "workspace_readonly",
                }
            ),
            encoding="utf-8",
        )
        assert connect(client, target, session).status_code == 403
        assert resource(client, target)["items"] == []


@pytest.mark.parametrize("unbound", [True, False])
def test_the_review_binds_the_image_private_snapshot_and_only_declared_targets(tmp_path, unbound):
    with isolated(tmp_path, unbound=unbound) as (client, session):
        configure(tmp_path / "profile")
        hosts = [{"host": "example.invalid", "port": 443, "allow_private": False}]
        target = declare(
            client, command="/usr/bin/tool", network_targets=hosts, env={"V": "$ONLY_SYNTHETIC"}
        )
        queued, ticket = startup(client, target, session)
        assert ticket["allowed_grant_scopes"] == ["none"]
        scope = ticket["target"]["container"]
        assert scope["image"] == IMAGE and scope["read_only"] is True
        assert scope["network_targets"] == hosts
        assert (scope["snapshot"] is None) == unbound
        environment = queued["execution_context"]["environment_id"]
        assert environment.startswith("zeek-mcp-env_") and scope["environment_id"] == environment
        assert str(tmp_path / "workspace") not in str(scope)
        duplicate = connect(client, target, session).raise_for_status().json()
        assert duplicate["job_id"] == queued["job_id"]
        assert duplicate["execution_context"]["environment_id"] == environment


def test_a_different_image_after_review_never_starts_or_rebinds_the_original_job(tmp_path):
    with isolated(tmp_path) as (client, session):
        configure(tmp_path / "profile")
        target = declare(client, workspace_access="workspace_full")
        queued, ticket = startup(client, target, session)
        assert ticket["target"]["container"]["read_only"] is False
        configure(tmp_path / "profile", image="sha256:" + "2" * 64)
        assert connect(client, target, session).status_code == 409
        post(
            client,
            "/approvals/" + ticket["id"] + "/decisions",
            {
                "decision": "approve",
                "grant_scope": "none",
                "expected_version": ticket["version"],
                "action_digest": ticket["action_digest"],
            },
            status=200,
            headers={"If-Match": f'"{ticket["version"]}"'},
        )
        job = resource(client, "/jobs/" + queued["job_id"], FINAL)
        assert job["status"] == "failed"
        assert resource(client, "/operations/" + ticket["operation_id"])["status"] == "not_started"


def test_workspace_configuration_cannot_enable_the_local_engine(tmp_path):
    with isolated(tmp_path) as (client, session):
        directory = tmp_path / "workspace" / ".zeek"
        directory.mkdir(exist_ok=True)
        configure(directory)
        target = declare(client, command="/usr/bin/tool")
        assert connect(client, target, session).status_code == 503
        assert resource(client, target)["items"] == []


@pytest.mark.parametrize("options", [{"endpoint": "tcp://127.0.0.1:1"}, {"image": "tool:latest"}])
def test_untrusted_engine_and_mutable_image_selection_fail_before_review(tmp_path, options):
    with isolated(tmp_path) as (client, session):
        configure(tmp_path / "profile", **options)
        target = declare(client)
        assert connect(client, target, session).status_code == 422
        assert resource(client, target)["items"] == []
