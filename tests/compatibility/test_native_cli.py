"""Read a live isolated catalog through the same binary used by core:cli."""

import json
import os
import subprocess

import pytest

from tests.compatibility.native_service import (
    API,
    BIN,
    SUFFIX,
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path
from tests.compatibility.test_native_task_routing import fork

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Build both the native service and the CLI before checking their catalog.",
)


def invoke(client, *args):
    return subprocess.run(
        [BIN / f"zeekagent{SUFFIX}", "--endpoint", f"127.0.0.1:{client.base_url.port}", *args],
        capture_output=True,
        timeout=10,
    )


def page(client, *args):
    result = invoke(client, *args)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    return json.loads(result.stdout)


def ids(result):
    return [item["id"] for item in result["items"]]


def register(client, root):
    root.mkdir()
    return post(client, "/workspaces", {"root_path": str(root)})["id"]


def change(client, path, *, delete=False):
    version = client.get(API + path).raise_for_status().headers["etag"]
    headers = {"If-Match": version, "Idempotency-Key": f"change-{path.rsplit('/', 1)[-1]}"}
    if delete:
        client.delete(API + path, headers=headers).raise_for_status()
    else:
        client.patch(API + path, headers=headers, json={"archived": True}).raise_for_status()


def test_workspace_cursor_resumes_after_the_default_page_without_admitting_new_members(tmp_path):
    with native_client(tmp_path / "profile") as client:
        original = {register(client, tmp_path / f"project-{index}") for index in range(51)}
        first = page(client, "workspaces")
        assert len(first["items"]) == 50
        late = register(client, tmp_path / "added-after-snapshot")
        anchor = first["snapshot_cursor"]
        last = page(client, "workspaces", "--cursor", first["next_cursor"])
        listed = ids(first) + ids(last)
        assert len(listed) == len(original) and set(listed) == original
        assert last["next_cursor"] is None and last["snapshot_cursor"] == anchor
        assert page(client, "workspaces", "--snapshot-cursor", anchor) == first
        assert set(ids(page(client, "workspaces", "--limit", "200"))) == original | {late}


def test_archived_and_deleted_workspaces_are_distinct_filters(tmp_path):
    with native_client(tmp_path / "profile") as client:
        active, archived, deleted = [
            register(client, tmp_path / name) for name in ("active", "archive", "retired")
        ]
        change(client, f"/workspaces/{archived}")
        change(client, f"/workspaces/{deleted}", delete=True)
        assert set(ids(page(client, "workspaces"))) == {active, archived}
        assert ids(page(client, "workspaces", "--archived")) == [archived]
        assert ids(page(client, "workspaces", "--archived", "false")) == [active]
        assert ids(page(client, "workspaces", "--deleted")) == [deleted]


def test_session_pages_bind_parent_workspace_and_visibility_to_the_cursor(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    with (
        local_model(route(lambda _: response("Ready."))) as (endpoint, requests),
        native_client(tmp_path / "profile") as client,
    ):
        provider(client, endpoint)
        root = begin(client, "Say hello.", project)
        assert resource(client, run_path(root), FINAL)["status"] == "succeeded"
        resource(client, f"/jobs/{root['title_job_id']}", FINAL)
        parent = root["session"]["id"]
        workspace = root["session"]["workspace_id"]
        children = [fork(client, f"/sessions/{parent}") for _ in range(4)]
        change(client, children[2])
        change(client, children[3], delete=True)
        flags = ["sessions", "--workspace", workspace, "--parent-session", parent]
        calls = len(requests)
        first = page(client, *flags, "--archived", "false", "--limit", "1")
        cursor = first["next_cursor"]
        second = page(
            client,
            *flags,
            "--archived=false",
            "--cursor",
            cursor,
            "--snapshot-cursor",
            first["snapshot_cursor"],
        )
        assert second["next_cursor"] is None
        assert set(ids(first) + ids(second)) == {s.rsplit("/", 1)[-1] for s in children[:2]}
        assert ids(page(client, *flags, "--archived")) == [children[2].rsplit("/", 1)[-1]]
        assert ids(page(client, *flags, "--deleted")) == [children[3].rsplit("/", 1)[-1]]
        other = register(client, tmp_path / "other")
        assert not ids(page(client, "sessions", "--workspace", other))
        wrong_filter = invoke(client, *flags, "--archived", "--cursor", cursor)
        assert wrong_filter.returncode != 0 and not wrong_filter.stdout
        assert b"same filters" in wrong_filter.stderr and cursor.encode() not in wrong_filter.stderr
        invalid = invoke(client, *flags, "--cursor", "invalid-position")
        assert invalid.returncode != 0 and not invalid.stdout
        assert b"without cursors" in invalid.stderr and b"invalid-position" not in invalid.stderr
        assert len(requests) == calls
