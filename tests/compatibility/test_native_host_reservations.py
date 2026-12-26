"""An approved unbounded command must respect outstanding development ownership."""

import os
from types import SimpleNamespace

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_external_files import decide, pending
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import response, route, run_path
from tests.compatibility.test_native_shell_scope import DONE, marker_args

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)


def exercise(root, writer, reader, file, *, host_first=False):
    marker = root / "approved.txt"
    host = host_first
    requests = []
    sent = False

    def reply(body):
        nonlocal sent
        if scope := _scope_request(body):
            return scope
        if reviewer(body):
            return response(tool="report_missing_evidence", reason="Independent check missing.")
        requests.append(body)
        if sent:
            return response("Awaiting verification.")
        offered = {item["function"]["name"] for item in body.get("tools", [])}
        if host and "run_shell" not in offered:
            return response(tool="search_tools", query="run_shell", load=True, name="load")
        sent = True
        if host:
            return response(tool="run_shell", **marker_args(marker))
        return response(tool="write", path=file, content="original work")

    def start(client, project, workspace=None):
        args = {"workspace_id": workspace} if workspace else {}
        session = begin(
            client,
            "Record a synthetic change.",
            None if workspace else project,
            permission_level="workspace_full",
            harness_mode="standard" if host else "sim",
            **args,
        )
        path = run_path(session)
        if host or os.path.isabs(file):
            case = SimpleNamespace(client=client, path=path, requests=requests)
            decide(case, pending(case))
        final = resource(client, path, DONE)
        assert final["status"] == "failed" and "Verification" in final["reason"], final.get(
            "reason"
        )
        return session["session"]["workspace_id"], path

    with local_model(route(reply)) as (endpoint, _), native_client(root / "profile") as client:
        provider(client, endpoint, tools=True)
        workspace, _ = start(client, writer)
        assert (marker if host else writer / file).is_file()
        requests.clear()
        sent = False
        host = not host_first
        _, path = start(client, reader, workspace if writer == reader else None)
        if host_first:
            changes = resource(client, path + "/changes")
            assert changes["active_operations"] == changes["unknown_operations"] == 0
            operations = resource(client, path + "/operations")["items"]
            (declined,) = [
                op for op in operations if op["normalized_action"].get("adapter") == "write_file"
            ]
            assert declined["status"] == "not_started" and declined["result"] is None
        return (
            marker,
            _tool_messages(requests[-1])[-1],
            resource(client, path + "/processes")["items"],
        )


@pytest.mark.parametrize("other", ["same", "child", "parent", "sibling"])
def test_host_approval_never_overrides_a_live_file_reservation(tmp_path, other):
    parent = tmp_path / "project"
    nested = parent / "module"
    nested.mkdir(parents=True)
    sibling = tmp_path / "project-peer"
    sibling.mkdir()
    writer = nested if other == "parent" else parent
    reader = {"same": parent, "child": nested, "parent": parent, "sibling": sibling}[other]
    file = "module/owned.txt" if other == "child" else "owned.txt"
    marker, observation, processes = exercise(tmp_path, writer, reader, file)
    if other == "sibling":
        assert marker.read_bytes() == b"ok" and len(processes) == 1
    else:
        assert not marker.exists() and not processes, observation
        assert "owns the write target" in observation["error"]


def test_the_host_reservation_also_blocks_a_later_nested_writer(tmp_path):
    parent = tmp_path / "project"
    nested = parent / "module"
    nested.mkdir(parents=True)
    _, observation, _ = exercise(tmp_path, parent, nested, "new.txt", host_first=True)
    assert not (nested / "new.txt").exists(), observation
    assert "owns the write target" in observation["error"]


def test_registering_an_external_directory_does_not_erase_its_prior_file_lease(tmp_path):
    writer = tmp_path / "project"
    incoming = tmp_path / "incoming"
    writer.mkdir()
    incoming.mkdir()
    marker, observation, processes = exercise(
        tmp_path, writer, incoming, str(incoming / "owned.txt")
    )
    assert not marker.exists() and not processes, observation
    assert "owns the write target" in observation["error"]


def test_a_file_in_a_different_subtree_does_not_reserve_its_entire_parent(tmp_path):
    writer = tmp_path / "project"
    nested = writer / "nested"
    nested.mkdir(parents=True)
    marker, _, processes = exercise(tmp_path, writer, nested, "nested-other.txt")
    assert marker.read_bytes() == b"ok" and len(processes) == 1
