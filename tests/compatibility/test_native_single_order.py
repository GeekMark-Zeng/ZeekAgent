"""The user's one-workspace ticket owns the original instruction, including all local stages."""

import os
from pathlib import Path

import pytest

from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import ROOT, install, objective, wait_plan
from tests.compatibility.test_native_handoffs import submit, workspaces
from tests.compatibility.test_native_hyper_outputs import select, send, settled
from tests.compatibility.test_native_responses import responses, wire
from tests.compatibility.test_native_runtime import response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Native service required"
)

HEADER = (
    "\u8bf7\u73b0\u5728\u7ed9\u5df2\u767b\u8bb0\u7684 Harbor \u5de5\u4f5c\u533a"
    "\u6d3e\u53d1\u4e00\u5f20\u72ec\u7acb\u5f00\u53d1\u5de5\u5355\uff0c"
)


def stages(name, parts):
    return {
        "summary": "Build and verify the command",
        "proposals": [{"outcome": part, "workspace_reference": name} for part in parts],
        "dependencies": [
            {"upstream_index": i - 1, "downstream_index": i, "required_result": f"Stage {i}"}
            for i in range(1, len(parts))
        ],
        "source_assignments": [
            {"quote": part, "owner_index": i, "participant_indices": [i]}
            for i, part in enumerate(parts)
        ],
    }


def assert_one_order(client, path, workspace, text):
    detail = wait_plan(client, path)
    planning = detail["planning"]
    assert planning["status"] == "proposed", planning.get("reason")
    plan = planning["plan"]
    name = Path(workspace["root_path"]).name
    assert plan["proposals"] == [{"outcome": text, "workspace_reference": name}]
    assert not plan["dependencies"]
    (claim,) = plan["source_assignments"]
    assert claim["quote"] == text and claim["input_revision"] == 1
    assert claim["participant_indices"] == [claim["owner_index"]] == [0]
    (task,) = resource(client, ROOT + "/tasks?objective_id=" + detail["id"])["items"]
    (item,) = resource(client, path + "/requirements")["items"]
    assert item["owner_task_id"] == task["id"] and task["workspace_id"] == workspace["id"]
    assert item["text"] == text and (item["start"], item["end"]) == (0, len(text))
    assert resource(client, "/sessions")["items"] == []
    return task["id"]


def test_one_conversation_ticket_keeps_joint_local_stages_with_the_original_owner(tmp_path):
    parts = [HEADER + "Build only under orders/.", "Test a restart.", "Report the results."]
    text = " ".join(parts)
    plan = stages("Harbor", parts)
    plan["source_assignments"][0]["participant_indices"] = [0, 1, 2]
    decision = {"kind": "delegate", "destination": "new", "authorization": HEADER, "plan": plan}

    def reply(n, _):
        return wire(n, tool="ConversationDecision", arguments={"decision": decision})

    folder = tmp_path / "Harbor"
    folder.mkdir()
    with (
        local_model(responses(reply)) as (url, calls),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = select(client, url, "tool", protocol="openai_responses")
        workspace = post(client, "/workspaces", {"root_path": str(folder)})
        turn = settled(client, send(client, epoch, text))
        assert turn["status"] == "delegated", turn
        assert_one_order(client, ROOT + "/objectives/" + turn["objective_id"], workspace, text)
        assert len(calls) == 1


def test_the_original_ticket_prefix_is_not_an_unowned_requirement(tmp_path):
    folder = tmp_path / "Dock-17"
    folder.mkdir()
    parts = ["Read only the project guide.", "Report any discrepancies."]
    text = "Send one independent development ticket to Dock-17 workspace: " + " ".join(parts)
    plan = stages(folder.name, parts)
    with (
        local_model(route(lambda _: response(tool="CurrentPlan", **plan))) as (url, calls),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = install(client, url)
        workspace = post(client, "/workspaces", {"root_path": str(folder)})
        task = assert_one_order(client, objective(client, epoch, text), workspace, text)
        detail = resource(client, ROOT + "/tasks/" + task)
        assert detail["permission_ceiling"] == "workspace_readonly"
        assert len(calls) == 1


@pytest.mark.parametrize("context", ["followup", "handoff"])
def test_local_rebinding_requires_an_initial_unprojected_order(tmp_path, context):
    parts = ["Build only under orders/.", "Verify a restart."]
    text = "Dispatch one ticket to Producer workspace: " + " ".join(parts)
    initial = "Inspect the index in Recipient."
    replies = []
    if context == "followup":
        replies.append(("CurrentPlan", stages("Recipient", [initial])))
    name = "HistoryPlan" if context == "followup" else "CurrentPlan"
    replies.append((name, stages("Producer", parts)))

    def reply(_):
        tool, plan = replies.pop(0)
        return response(tool=tool, **plan)

    with local_model(route(reply)) as (url, _), native_client(tmp_path / "profile") as client:
        epoch = install(client, url)
        _, _, handoff = workspaces(client, tmp_path)
        if context == "followup":
            path = objective(client, epoch, initial)
            assert wait_plan(client, path)["planning"]["status"] == "proposed"
            submit(client, path, epoch, text)
        else:
            path = objective(client, epoch, text, file_handoffs=[handoff])
        detail = wait_plan(client, path)
        assert detail["planning"]["status"] == "blocked"
        assert detail["planning"]["reason"] == "source_acceptance_owner_missing"
        assert detail["work_item_count"] == int(context == "followup")
        assert resource(client, "/sessions")["items"] == []
