"""A workflow Agent can deliver only after its own scoped checks pass."""

import json
import os
import threading
import time

import pytest

from tests.api.contracts import assert_design_schema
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

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the isolated native Windows service.",
)

OUTPUT = "Verified result."
INSTRUCTION = "Read guide.md and verify it contains the requested result."
INLINE_PROMPT = "Create guide.md with the Docs workflow."
COORDINATION = ["start_agent_task", "get_agent_tasks", "wait_agent_tasks", "reply_agent_task"]


def document(*, scoped, permission="workspace_full"):
    topic = {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}
    output = {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}}
    node = {
        "type": "agent",
        "agent_ref": "builtin:zeekagent",
        "model_ref": "controlled/fixture",
        "input_schema": topic,
        "output_schema": output,
        "permission": permission,
        "tools": ["read_file", "write_file"],
        "bindings": {"topic": {"from": "/input/topic"}},
        "prompt": "Create guide.md and return the requested JSON.",
    }
    if scoped:
        node["write_scope"] = {
            "allow": [{"kind": "file", "path": "guide.md", "operations": ["create", "write"]}],
            "deny": [],
        }
    return {
        "schema_version": "zeek.workflow/1",
        "id": "docs",
        "version": "1",
        "state_schema": {"type": "object", "additionalProperties": False},
        "input_schema": topic,
        "output_schema": output,
        "entry": "generate",
        "nodes": {"generate": node},
        "edges": [{"from": "generate", "to": "END"}],
        "output_bindings": {"text": {"from": "/nodes/generate/output/text"}},
    }


def configure(client, *, enabled=True):
    path = API + "/service/settings"
    current = client.get(path).raise_for_status()
    check = {"name": "review", "stage": "review", "instructions": INSTRUCTION, "required": True}
    answer = client.patch(
        path,
        headers={"If-Match": current.headers["etag"], "Idempotency-Key": "require-review"},
        json={
            "pipeline": {"intent": "off", "verification": {"enabled": enabled, "checks": [check]}}
        },
    )
    assert answer.status_code == 200, answer.text


def progressed(client, path, previous):
    until = time.monotonic() + 12
    while True:
        run = resource(client, path, FINAL, seconds=12)
        if (
            run["status"] != previous["status"]
            or run["checkpoint_ref"] != previous["checkpoint_ref"]
        ):
            return run
        assert time.monotonic() < until, (run, previous)
        time.sleep(0.02)


def decision(client, path, run, action):
    (question,) = resource(client, path + "/questions")["items"]
    answer = json.dumps({"action": action})
    post(
        client,
        path + "/inputs",
        {
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": question["id"],
            "input": {"content_blocks": [{"type": "text", "text": answer}]},
        },
        status=202,
        headers={"If-Match": f'"{run["version"]}"'},
    )


def resume(client, path, run, *, step):
    body = {
        "expected_generation": run["generation"],
        "expected_version": run["version"],
        "checkpoint_ref": run["checkpoint_ref"],
    }
    if not step:
        body["action"] = "continue"
    post(
        client,
        path + ("/debug/step" if step else "/resume"),
        body,
        status=202,
        headers={"If-Match": f'"{run["version"]}"'},
    )


def exercise(
    tmp_path,
    *,
    scoped,
    permission="workspace_full",
    failure=None,
    debug=False,
    quote=OUTPUT,
    inline=False,
    destination="guide.md",
    command=None,
    enabled=True,
    omit_read=False,
    fabricated=False,
    forged_write=False,
    unchanged=False,
    interrupt=False,
    edit_during_review=False,
    delegation=False,
):
    folder = tmp_path / "project"
    folder.mkdir()
    if unchanged:
        (folder / "guide.md").write_text(OUTPUT, encoding="utf-8")
    offers = []
    reviews = []
    entered, release = threading.Event(), threading.Event()

    def exchange(body):
        if scope := _scope_request(body):
            return scope
        tools = {item["function"]["name"] for item in body.get("tools", [])}
        text = str(body["messages"])
        if "independent read-only verifier" in text:
            reviews.append((tools, body["messages"]))
            if failure and len(reviews) == 1:
                return response(tool="report_missing_evidence", reason="The evidence is missing.")
            if not _tool_messages(body) and not fabricated:
                return response(tool="read_file", name="inspect", path="guide.md")
            if interrupt:
                entered.set()
                assert release.wait(10)
            if edit_during_review:
                (folder / "guide.md").write_text("Changed independently.", encoding="utf-8")
            task = assignment(body)
            return response(
                tool="submit_verification",
                observations=[
                    {
                        "criterion_id": item["criterion_id"],
                        "finding": OUTPUT,
                        "citations": [{"path": "guide.md", "quote": quote}],
                    }
                    for item in task["assigned"]
                ],
            )
        if "Run only the declared workflow step" in text:
            offers.append(tools)
            if ("write_file" in tools or forged_write) and len(offers) == 1 and not unchanged:
                return response(tool="write_file", name="write", path=destination, content=OUTPUT)
            if not scoped or permission == "workspace_readonly":
                assert "Writing is prohibited by frozen agent." in text
            return response(json.dumps({"text": "Workflow result"}))
        if inline and INLINE_PROMPT in text:
            if any(item.get("tool_call_id") == "workflow" for item in body["messages"]):
                return response("Recorded.")
            if "run_workflow" not in tools:
                return response(tool="search_tools", query="run_workflow", load=True, name="load")
            return response(
                tool="run_workflow",
                workflow_id=workflow["id"],
                name="workflow",
                input={"topic": "Create guide.md"},
            )
        return response("Ready.")

    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        provider(client, endpoint, tools=True)
        if not inline:
            initial = begin(client, "Hello", folder, permission_level="workspace_full")
            assert resource(client, run_path(initial), FINAL)["status"] == "succeeded"
        configure(client, enabled=enabled)
        spec = document(scoped=scoped, permission=permission)
        if delegation:
            spec["nodes"]["generate"]["tools"].extend(COORDINATION)
        if omit_read:
            spec["nodes"]["generate"]["tools"].remove("read_file")
        if forged_write:
            spec["nodes"]["generate"]["tools"].remove("write_file")
        workflow = post(
            client,
            "/workflows",
            {
                "name": "Docs",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "document": spec,
            },
        )
        if inline:
            turn = begin(
                client,
                INLINE_PROMPT,
                folder,
                permission_level="workspace_full",
                harness_mode="standard",
            )
            path = run_path(turn)
        else:
            job = post(
                client,
                f"/workflows/{workflow['id']}/runs",
                {
                    "version_id": workflow["current_version_id"],
                    "session_id": initial["session"]["id"],
                    "input": {"topic": "Create guide.md"},
                    "debug": debug,
                },
                status=202,
            )
            path = "/runs/" + job["run_id"]
        if interrupt:
            try:
                assert entered.wait(12)
                current = resource(client, path)
                post(
                    client,
                    path + "/cancel",
                    {
                        "expected_version": current["version"],
                        "expected_generation": current["generation"],
                        "reason": "Cancel with a review in flight.",
                    },
                    status=202,
                    headers={"If-Match": f'"{current["version"]}"'},
                )
                resource(client, path, FINAL)
            finally:
                release.set()
        run = resource(client, path, FINAL, seconds=18)
        if debug:
            assert run["status"] == "paused", run
            resume(client, path, run, step=True)
            run = progressed(client, path, run)
            assert run["status"] == "paused" and len(reviews) == 2, run
            resume(client, path, run, step=False)
            run = progressed(client, path, run)
        if failure:
            assert run["status"] == "waiting_input", run
            decision(client, path, run, failure)
            run = progressed(client, path, run)
        actors = resource(client, path + "/invocations")["items"]
        if command:
            command(client, actors, path)
    return folder, run, actors, offers, reviews


@pytest.mark.parametrize(
    ("scoped", "permission"), [(False, "workspace_full"), (True, "workspace_readonly")]
)
def test_workflow_agent_needs_both_scope_and_node_permission(tmp_path, scoped, permission):
    folder, run, _, offers, _ = exercise(tmp_path, scoped=scoped, permission=permission)
    assert len(offers) == 2 and run["status"] == "succeeded", run
    assert all("write_file" in tools for tools in offers)
    assert not (folder / "guide.md").exists()


def test_unscoped_agent_cannot_force_a_write_by_returning_an_unoffered_call(tmp_path):
    folder, run, actors, offers, _ = exercise(tmp_path, scoped=False, forged_write=True)
    assert offers == [{"read_file"}] and run["status"] == "waiting_input", run
    assert not (folder / "guide.md").exists()
    assert "Workflow result" not in str(actors)


def test_writable_node_still_checks_a_preexisting_unchanged_document(tmp_path):
    _, run, actors, _, reviews = exercise(tmp_path, scoped=True, unchanged=True)
    assert len(reviews) == 2 and OUTPUT in str(reviews[-1][1]), actors
    assert run["status"] == "succeeded"


@pytest.mark.parametrize("delegation", [False, True])
def test_workflow_agent_checks_the_scoped_write_before_returning_json(tmp_path, delegation):
    folder, run, actors, offers, reviews = exercise(tmp_path, scoped=True, delegation=delegation)
    assert (folder / "guide.md").read_text() == OUTPUT, (offers, run)
    assert all(set(COORDINATION).issubset(tools) == delegation for tools in offers)
    assert len(reviews) == 2, (actors, run)
    assert INSTRUCTION in str(reviews[0][1]) and OUTPUT in str(reviews[-1][1])
    assert all(
        tools == {"read_file", "submit_verification", "report_missing_evidence"}
        for tools, _ in reviews
    )
    assert run["status"] == "succeeded", (actors, run)
    (reviewer,) = [item for item in actors if item.get("task_id")]
    owner = next(item for item in actors if item["id"] == reviewer["parent_id"])
    assert_design_schema("Invocation", owner)
    assert_design_schema("Invocation", reviewer)
    assert reviewer["kind"] == "command_check" and reviewer["status"] == "succeeded"
    assert any(p["phase"] == "verify" and p["status"] == "completed" for p in owner["phases"])
    result = owner["structured_result"]
    assert result["output"] == {"text": "Workflow result"}
    assert result["verification"]["status"] == "passed"
    assert result["verification"]["receipts"] and "review" in result["verification"]["checks"]
    assert (
        reviewer["structured_result"]["assessment"]["version"] == result["verification"]["version"]
    )
    assert run["phases"] == []


def test_blocked_workflow_review_does_not_release_proposed_json(tmp_path):
    folder, run, actors, offers, reviews = exercise(tmp_path, scoped=True, failure="terminate")
    assert (folder / "guide.md").read_text() == OUTPUT, (offers, run)
    assert run["status"] == "failed", (reviews, actors)
    assert "Workflow result" not in str(actors)
    (review,) = [item for item in actors if item["kind"] == "command_check"]
    assert review["status"] == "failed"
    assert review["structured_result"]["assessment"]["status"] == "blocked"


def test_fabricated_quote_cannot_release_output_even_after_a_real_read(tmp_path):
    _, run, actors, _, reviews = exercise(tmp_path, scoped=True, quote="Unobserved text.")
    assert len(reviews) == 2 and run["status"] == "waiting_input"
    assert "Workflow result" not in str(actors)


def test_a_previous_read_cannot_release_output_after_the_document_changes(tmp_path):
    folder, run, actors, _, reviews = exercise(tmp_path, scoped=True, edit_during_review=True)
    assert len(reviews) == 2 and OUTPUT in str(reviews[-1][1])
    assert (folder / "guide.md").read_text() == "Changed independently."
    assert run["status"] == "recovery_required" and "Workflow result" not in str(actors)


def test_disabled_verification_does_not_activate_an_inactive_configured_check(tmp_path):
    folder, run, _, _, reviews = exercise(tmp_path, scoped=True, enabled=False)
    assert (folder / "guide.md").read_text() == OUTPUT
    assert run["status"] == "succeeded" and not reviews


def test_the_checker_cannot_add_read_access_or_accept_a_guessed_quote(tmp_path):
    _, run, actors, _, reviews = exercise(tmp_path, scoped=True, omit_read=True, fabricated=True)
    assert reviews and all("read_file" not in tools for tools, _ in reviews)
    assert run["status"] == "waiting_input" and "Workflow result" not in str(actors)


def test_retry_with_no_new_edits_still_checks_the_unverified_write(tmp_path):
    _, run, actors, offers, reviews = exercise(tmp_path, scoped=True, failure="retry")
    assert run["status"] == "succeeded", (run, actors)
    assert len(offers) == 3 and len(reviews) == 3
    checks = [item for item in actors if item["kind"] == "command_check"]
    assert [item["status"] for item in checks] == ["failed", "succeeded"]
    assert checks[0]["parent_id"] != checks[1]["parent_id"]


def test_resuming_a_checked_node_receipt_does_not_repeat_writes_or_review(tmp_path):
    _, run, actors, offers, reviews = exercise(tmp_path, scoped=True, debug=True)
    assert run["status"] == "succeeded", (run, actors)
    assert len(offers) == len(reviews) == 2
    assert len([item for item in actors if item["kind"] == "command_check"]) == 1


def test_interrupted_review_never_delivers_or_automatically_repeats_after_restart(tmp_path):
    folder, run, actors, offers, reviews = exercise(tmp_path, scoped=True, interrupt=True)
    assert (folder / "guide.md").read_text() == OUTPUT
    assert run["status"] == "recovery_required", run
    assert "Workflow result" not in str(actors)
    with native_client(tmp_path / "native") as client:
        path = "/runs/" + run["id"]
        current = resource(client, path)
        assert current["status"] == "recovery_required"
        post(
            client,
            path + "/resume",
            {
                "action": "continue",
                "checkpoint_ref": current["checkpoint_ref"],
                "expected_generation": current["generation"],
                "expected_version": current["version"],
            },
            status=409,
            headers={"If-Match": f'"{current["version"]}"'},
        )
        assert "Workflow result" not in str(resource(client, path + "/invocations"))
    assert len(offers) == len(reviews) == 2


def test_agent_with_a_write_scope_cannot_publish_a_different_file(tmp_path):
    folder, _, _, offers, _ = exercise(tmp_path, scoped=True, destination="other.md")
    assert "write_file" in offers[0]
    assert not (folder / "other.md").exists()


def test_inline_workflow_publishes_only_the_checked_json_artifact(tmp_path):
    def verify(client, actors, path):
        (check,) = [item for item in actors if item["agent_ref"] == "zeekagent:workflow-review"]
        agent = next(item for item in actors if item["id"] == check["parent_id"])
        root = next(item for item in actors if item["id"] == agent["parent_id"])
        assert root["kind"] == "workflow" and check["status"] == "succeeded"
        (artifact,) = root["artifact_ids"]
        output = client.get(f"{API}/artifacts/{artifact}/content").raise_for_status()
        assert output.json() == {"text": "Workflow result"}

    _, run, actors, _, reviews = exercise(tmp_path, scoped=True, inline=True, command=verify)
    assert run["status"] == "succeeded", (
        run.get("reason"),
        run.get("diagnostics"),
        [(item["kind"], item["status"], item.get("summary")) for item in actors],
        len(reviews),
    )
    assert INLINE_PROMPT not in str(reviews[:2])
    assert INLINE_PROMPT in str(reviews[2:]) and OUTPUT not in str(reviews[2][1])


def test_blocked_inline_review_emits_no_artifact_or_proposed_json(tmp_path):
    _, _, actors, _, reviews = exercise(tmp_path, scoped=True, inline=True, quote="Unobserved.")
    roots = [item for item in actors if item["kind"] == "workflow"]
    assert roots and reviews and all(not actor["artifact_ids"] for actor in roots)
    assert "Workflow result" not in str(actors)
