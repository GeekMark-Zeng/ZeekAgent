"""Independent orders require separate source lines and a read-only ceiling."""

import json
import os
from threading import Event

import pytest

from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    install,
    objective,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Requires the native Windows service.",
)


def plan(folder, lines):
    return json.dumps(
        {
            "summary": "Read each consecutive release entry.",
            "proposals": [
                {"workspace_reference": str(folder), "outcome": f"Row {i + 1}"}
                for i in range(len(lines))
            ],
            "dependencies": [],
            "source_assignments": [
                {"quote": quote, "owner_index": i, "participant_indices": [i]}
                for i, quote in enumerate(lines)
            ],
        }
    )


def submit(client, endpoint, folder, text, *, dispatch=False, permission="workspace_readonly"):
    epoch = install(client, endpoint, dispatch=dispatch)
    post(client, "/workspaces", {"root_path": str(folder)})
    path = objective(
        client,
        epoch,
        text,
        execution_settings={
            "permission_level": permission,
            "model_ref": MODEL,
            "harness_mode": "standard",
            "verification_strategy": "standard",
        },
    )
    return path, wait_plan(client, path)


@pytest.mark.parametrize("mutation", ["none", "neighbor", "changed_back", "unconfirmed"])
def test_separately_addressed_readonly_entries_are_serialized_in_one_workspace(tmp_path, mutation):
    folder = tmp_path / "records"
    folder.mkdir()
    lines = [f'Read document {i} in "{folder}".' for i in (1, 2)]
    for i in (1, 2):
        (folder / f"{i}.md").write_text(f"Entry {i} signed.")
    first = Event()
    release = Event()
    changed = Event()

    def respond(data):
        if "Propose the outcomes" in str(data["messages"][0]):
            return response(plan(folder, lines))
        if scope := _scope_request(data):
            return scope
        (number,) = [n for n in (1, 2) if f"Read document {n}" in str(data["messages"])]
        seen = _tool_messages(data)
        leaf = f"{number}.md"
        if not seen:
            if number == 1:
                first.set()
                assert release.wait(8)
            elif not changed.is_set() and mutation in ("neighbor", "changed_back"):
                name = "1.md" if mutation == "neighbor" else "2.md"
                (folder / name).write_text("Externally revised.")
                changed.set()
            return response(tool="read_file", name="read", path=leaf)
        if number == 2 and mutation == "changed_back" and seen[0]["text"] == "Externally revised.":
            (folder / leaf).write_text("Entry 2 signed.")
        else:
            assert seen[0]["text"] == f"Entry {number} signed."
        if mutation == "unconfirmed" and number == 2 and reviewer(data):
            return response(tool="report_missing_evidence", reason="No accepted comparison.")
        if len(seen) == 1:
            return response(
                tool="submit_verification",
                name="receipt",
                observations=[
                    {
                        "finding": seen[0]["text"],
                        "citations": [{"path": leaf, "quote": seen[0]["text"]}],
                    }
                ],
            )
        return response(seen[0]["text"])

    with native_client(tmp_path / "profile") as client, local_model(route(respond)) as (url, _):
        try:
            path, initial = submit(client, url, folder, "\n".join(lines), dispatch=True)
            assert initial["work_item_count"] == 2, initial["planning"].get("reason")
            assert first.wait(8)
            listing = resource(client, ROOT + "/tasks?objective_id=" + initial["id"])["items"]
            assert (
                sum(
                    bool(resource(client, ROOT + "/tasks/" + t["id"]).get("run_id"))
                    for t in listing
                )
                == 1
            )
        finally:
            release.set()
        tasks = [
            wait_for(client, ROOT + "/tasks/" + row["id"], lambda item: item.get("run_id"))
            for row in listing
        ]
        assert len({row["session_id"] for row in tasks}) == 2
        statuses = []
        for row in tasks:
            run = resource(client, "/runs/" + row["run_id"], FINAL)
            statuses.append(run["status"])
            assert run["execution_limit"]["permission_level"] == "workspace_readonly"
        result = resource(client, path)
        if mutation == "unconfirmed":
            assert sorted(statuses) == ["failed", "succeeded"] and result["closure"] == "open"
            claims = resource(client, path + "/requirements")["items"]
            assert next(r for r in claims if r["text"] == lines[0])["state"] == "evidence_stale"
            return
        assert statuses == ["succeeded", "succeeded"]
        if mutation == "none":
            assert result["closure"] == "completed"
            assert result["completion"]["outcome_count"] == 2
        else:
            assert changed.is_set() and result["closure"] == "open"
            claims = resource(client, path + "/requirements")["items"]
            assert {r["text"]: r["state"] for r in claims} == {
                lines[0]: "evidence_stale",
                lines[1]: "local_verified",
            }
            assert not any(r.get("evidence") for r in claims if r["state"] == "evidence_stale")


@pytest.mark.parametrize(
    ("permission", "attack"),
    [
        ("workspace_full", "readonly_requested_by_planner"),
        ("workspace_readonly", "single_line"),
        ("workspace_readonly", "unnamed_step"),
        ("workspace_readonly", "replayed"),
    ],
)
def test_a_single_assignment_cannot_be_split_by_a_proposal(tmp_path, permission, attack):
    folder = tmp_path / "records"
    folder.mkdir()
    lines = [f'Read document 1 in "{folder}".', f'Read document 2 in "{folder}".']
    if attack == "unnamed_step":
        lines[1] = "Now summarize the result."
    if attack == "replayed":
        lines[1] = lines[0]
    text = (" " if attack == "single_line" else "\n").join(lines)
    with (
        native_client(tmp_path / "profile") as client,
        local_model(route(lambda _: response(plan(folder, lines)))) as (url, calls),
    ):
        _, initial = submit(client, url, folder, text, permission=permission)
        assert initial["work_item_count"] == 0
        assert not resource(client, ROOT + "/tasks")["items"]
        assert len(calls) == 1
