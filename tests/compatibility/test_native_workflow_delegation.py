"""Workflow task grants are owned by the selected node and isolated from its caller."""

import json
from copy import deepcopy
from types import SimpleNamespace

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
from tests.compatibility.test_native_acceptance import assignment
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path
from tests.compatibility.test_native_workflow_acceptance import (
    COORDINATION,
    configure,
    document,
)
from tests.compatibility.test_native_workflow_acceptance import (
    pytestmark as pytestmark,
)

PARENT = "PARENT_ONLY_TOPIC"
CHILD = "CHILD_ONLY_TASK"
CHILD_RESULT = "The inspected guide contains the approved text."
ORIGINAL = "Original guide text."
UPDATED = "Updated only inside the candidate."
INLINE = "Use the Inspect workflow for this topic."


def task(write=None):
    contract = {
        "title": "Inspect the supplied topic",
        "purpose": "analysis",
        "task": CHILD,
        "acceptance_criteria": ["Return a supported result."],
        "read_paths": [{"kind": "file", "path": "guide.md"}],
    }
    if write:
        contract.update(
            purpose="implementation",
            writable_paths=[write],
            read_paths=[{"kind": "file", "path": write}],
            requested_capabilities=["file_read", "file_edit"],
        )
    return contract


def run_task(
    tmp_path,
    *,
    scoped=False,
    write=None,
    permission="workspace_full",
    sibling=False,
    preview=False,
    early=False,
    capacity=None,
    inline=False,
    review=False,
):
    folder = tmp_path / "project"
    folder.mkdir()
    guide = folder / "guide.md"
    guide.write_text(ORIGINAL, encoding="utf-8")
    (folder / "private.md").write_text("Keep this text private.", encoding="utf-8")
    case = SimpleNamespace(
        children=[], parent=[], side=[], before=[], guide=guide, early=False, checks=[], outer=[]
    )

    def exchange(body):
        if scope := _scope_request(body):
            return scope
        messages = _tool_messages(body)
        text = str(body["messages"][0]["content"])
        serial = len(messages)
        if "independent read-only verifier" in text:
            case.checks.append(body)
            if not messages:
                return response(tool="read_file", name="verify", path="guide.md")
            observed = ORIGINAL if inline else UPDATED
            return response(
                tool="submit_verification",
                observations=[
                    {
                        "criterion_id": item["criterion_id"],
                        "finding": observed,
                        "citations": [{"path": "guide.md", "quote": observed}],
                    }
                    for item in assignment(body)["assigned"]
                ],
            )
        if "Complete only this child assignment" in text:
            case.children.append(body)
            if preview:
                return response(CHILD_RESULT)
            if write:
                if not messages:
                    return response(tool="read_file", name="before", path=write)
                if serial == 1:
                    return response(
                        tool="write_file",
                        name="edit",
                        path=write,
                        content=UPDATED,
                        expected_digest=messages[-1].get("digest", "sha256:" + "1" * 64),
                    )
            elif not messages:
                return response(tool="read_file", name="denied", path="private.md")
            elif serial == 1:
                return response(tool="read_file", name="permitted", path="guide.md")
            return response(CHILD_RESULT)
        if "Run only the declared workflow step" not in text:
            if inline and INLINE in str(body["messages"]):
                events = {m.get("tool_call_id"): m for m in body["messages"] if m["role"] == "tool"}
                case.outer = events
                if "query" in events:
                    return response("Recorded.")
                selected = "get_agent_tasks" if "workflow" in events else "run_workflow"
                if selected not in {t["function"]["name"] for t in body["tools"]}:
                    return response(
                        tool="search_tools", name=f"find{serial}", query=selected, load=True
                    )
                if selected == "get_agent_tasks":
                    return response(tool=selected, name="query", include_completed=True)
                return response(
                    tool=selected,
                    name="workflow",
                    workflow_id=workflow["id"],
                    input={"topic": PARENT},
                )
            return response("Ready.")
        if "Check sibling isolation" in str(body["messages"]):
            case.side = messages
            prior = case.parent[0]["id"]
            if not messages:
                return response(tool="get_agent_tasks", name="query", include_completed=True)
            if serial == 1:
                return response(tool="get_agent_tasks", name="fetch", task_ids=[prior])
            if serial == 2:
                return response(
                    tool="start_agent_task", name="inherit", depends_on=[prior], **task()
                )
            return response(json.dumps({"text": "Isolated"}))
        case.parent = messages
        if not messages:
            request = task(write)
            if preview:
                del request["read_paths"]
            return response(tool="start_agent_task", name="start", **request)
        last = messages[-1]
        if last.get("error") or last.get("status") == "accepted":
            return response(json.dumps({"text": "Agent result"}))
        results = last.get("items", [])
        if results and results[0]["status"] == "succeeded":
            child = results[0]
            if not child.get("contract"):
                return response(tool="get_agent_tasks", name="details", task_ids=[child["id"]])
            if early and not case.early:
                case.early = True
                return response(json.dumps({"text": "Not yet accepted"}))
            case.before.append(guide.read_text(encoding="utf-8"))
            return response(
                tool="reply_agent_task",
                name="accept",
                task_id=child["id"],
                expected_revision=child["revision"],
                action="accept",
            )
        if results and results[0]["status"] not in ("queued", "running") or serial > 9:
            return response(json.dumps({"text": "Unexpected terminal task."}))
        return response(
            tool="wait_agent_tasks",
            name=f"wait{serial}",
            timeout_seconds=4,
            after_cursor=last.get("cursor", 0),
        )

    if capacity is not None:
        with native_client(tmp_path / "native") as client:
            client.patch(
                API + "/service/settings",
                json={
                    "limits": {"concurrent_model_requests": capacity, "subagents_per_run": capacity}
                },
                headers={"Idempotency-Key": "bounded", "If-Match": '"1"'},
            ).raise_for_status()
    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        provider(client, endpoint, tools=True)
        if not inline:
            first = begin(
                client, "Hello", None if preview else folder, permission_level="workspace_full"
            )
            assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
            configure(client, enabled=review)
        spec = document(scoped=scoped, permission=permission)
        node = spec["nodes"]["generate"]
        node["tools"].extend(COORDINATION)
        if inline:
            post(
                client,
                "/providers",
                {
                    "definition": {
                        "name": "selected",
                        "protocol": "openai_chat",
                        "base_url": endpoint,
                        "model_profiles": [
                            {
                                "name": "worker",
                                "context_window_tokens": 1_050_000,
                                "max_output_tokens": 128_000,
                                "vision": False,
                                "tool_calling": True,
                                "structured_output": False,
                            }
                        ],
                    },
                    "enabled": True,
                    "write_scope": {"scope": "user"},
                },
            )
            node["model_ref"] = "selected/worker"
        if sibling:
            second = deepcopy(node)
            second["prompt"] = "Check sibling isolation"
            spec["nodes"]["sibling"] = second
            spec["edges"] = [
                {"from": "generate", "to": "sibling"},
                {"from": "sibling", "to": "END"},
            ]
            spec["output_bindings"]["text"]["from"] = "/nodes/sibling/output/text"
        workflow = post(
            client,
            "/workflows",
            {
                "name": "Inspect",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "document": spec,
            },
        )
        if inline:
            path = run_path(
                begin(
                    client,
                    INLINE,
                    folder,
                    harness_mode="standard",
                    permission_level="workspace_full",
                )
            )
        else:
            job = post(
                client,
                f"/workflows/{workflow['id']}/runs",
                {
                    "version_id": workflow["current_version_id"],
                    "session_id": first["session"]["id"],
                    "input": {"topic": PARENT},
                },
                status=202,
            )
            path = "/runs/" + job["run_id"]
        case.run = resource(client, path, FINAL, seconds=24)
        case.actors = resource(client, path + "/invocations")["items"]
        case.tasks = resource(client, f"/developments/{case.run['development_id']}/agent-tasks")[
            "items"
        ]
    return case


def test_workflow_task_uses_its_own_read_scope_and_only_the_assigned_context(tmp_path):
    case = run_task(tmp_path)
    assert case.run["status"] == "succeeded", (case.run, case.parent)
    assert len(case.children) == 3, case.parent
    assert CHILD in str(case.children) and PARENT not in str(case.children)
    assert "Keep this text private." not in str(case.children)
    assert ORIGINAL in str(case.children[-1]["messages"])
    assert not any(
        set(COORDINATION + ["write_file"]).intersection(
            entry["function"]["name"] for entry in body["tools"]
        )
        for body in case.children
    )
    (child,) = [a for a in case.actors if a["kind"] == "subagent"]
    (assignment,) = case.tasks
    assert assignment["id"] == child["task_id"] and assignment["status"] == "accepted"
    assert child["depth"] == 2 and child["title"] == task()["title"]
    assert child["summary"] == CHILD_RESULT
    assert case.parent[-1]["status"] == "accepted"


@pytest.mark.parametrize(
    ("scope", "permission", "path"),
    [
        (False, "workspace_full", "guide.md"),
        (True, "workspace_readonly", "guide.md"),
        (True, "workspace_full", "outside.md"),
    ],
)
def test_workflow_child_must_not_exceed_parent_write_grants(tmp_path, scope, permission, path):
    case = run_task(tmp_path, scoped=scope, permission=permission, write=path)
    assert case.run["status"] == "succeeded" and case.parent[-1].get("error"), case.parent
    assert not case.tasks and not case.children
    assert case.guide.read_text() == ORIGINAL and not (case.guide.parent / "outside.md").exists()


def test_scoped_workflow_child_publishes_only_after_acceptance(tmp_path):
    case = run_task(tmp_path, scoped=True, write="guide.md")
    assert case.run["status"] == "succeeded", (case.run, case.parent)
    assert case.before == [ORIGINAL] and case.guide.read_text() == UPDATED, case.children[-1][
        "messages"
    ]
    assert case.parent[-1]["status"] == "accepted"


def test_sibling_workflow_node_cannot_discover_or_borrow_the_previous_task(tmp_path):
    case = run_task(tmp_path, sibling=True)
    assert case.run["status"] == "succeeded", (case.run, case.parent, case.side)
    listed, requested, dependency = case.side
    assert listed["items"] == requested["items"] == []
    assert dependency.get("error") and len(case.tasks) == 1


@pytest.mark.parametrize("capacity", [1, 2])
def test_workflow_analysis_without_workspace_runs_with_no_implicit_project_access(
    tmp_path, capacity
):
    case = run_task(tmp_path, preview=True, capacity=capacity)
    assert case.run["status"] == "succeeded" and len(case.children) == 1, case.parent
    assert {t["function"]["name"] for t in case.children[0]["tools"]} == {"report_agent_blocked"}
    assert case.parent[-1]["status"] == "accepted" and PARENT not in str(case.children)


def test_schema_valid_output_cannot_skip_a_completed_tasks_acceptance(tmp_path):
    case = run_task(tmp_path, early=True)
    assert case.early
    assert "Not yet accepted" not in str(case.actors)
    assert case.run["status"] == "succeeded" and case.parent[-1]["status"] == "accepted"


def test_delegated_publication_is_checked_again_by_the_independent_node_reviewer(tmp_path):
    case = run_task(tmp_path, scoped=True, write="guide.md", review=True)
    assert case.run["status"] == "succeeded", (case.run, case.parent)
    assert len(case.checks) == 2 and UPDATED in str(case.checks[-1]["messages"])
    assert assignment(case.checks[0])["changed_files"] == ["guide.md"]
    assert CHILD_RESULT not in str(case.checks)
    assert all("start_agent_task" not in str(review["tools"]) for review in case.checks)
    (reviewer,) = [a for a in case.actors if a["kind"] == "command_check"]
    assert reviewer["structured_result"]["assessment"]["status"] == "passed"


def test_inline_workflow_keeps_its_pinned_model_and_does_not_expose_task_events_to_main(tmp_path):
    case = run_task(tmp_path, inline=True, capacity=1)
    assert case.run["status"] == "succeeded", (case.run.get("reason"), case.parent, case.outer)
    assert case.parent and case.parent[-1]["status"] == "accepted"
    assert all(c["model"] == "worker" for c in case.children) and case.children
    assert json.loads(case.outer["query"]["content"])["items"] == []
    assert CHILD_RESULT not in str(case.outer)
