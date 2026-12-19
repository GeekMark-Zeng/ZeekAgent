"""Question answers resolve task constraints without consuming the suspended tool's progress."""

import asyncio
import json

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_workflow_tool import workflow_tool_api as workflow_tool_api
from tests.api.test_workflow_conversion import document as document
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_task_constraints import scope_decision
from zeekagent.adapters.storage.internal.persistence.task_constraints import read_scope, scope_id


async def pending_workflow(service):
    _, client, session, _, _ = service
    accepted = (await create_turn(client, session["id"], "workflow-resume-scope")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    child = next(item for item in snapshot["invocations"] if item["kind"] == "workflow")
    question = next(item for item in snapshot["questions"] if item["status"] == "pending")
    return run, child, question


async def answer(client, run_id, question_id, text, key):
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    response = await client.post(
        f"/api/v1/runs/{run_id}/inputs",
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": key},
        json={
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": question_id,
            "input": {"content_blocks": [{"type": "text", "text": text}]},
        },
    )
    assert response.status_code == 202, response.text


async def new_pending_question(client, run_id, previous_id):
    async with asyncio.timeout(15):
        while True:
            questions = (await client.get(f"/api/v1/runs/{run_id}/questions")).json()["items"]
            found = next(
                (
                    item
                    for item in questions
                    if item["status"] == "pending" and item["id"] != previous_id
                ),
                None,
            )
            run = (await client.get(f"/api/v1/runs/{run_id}")).json()
            assert run["status"] not in {"failed", "succeeded", "recovery_required"}, run
            # input.request precedes the transaction that releases the running owner.
            # Use the waiting version for If-Match, just as for the initial question.
            if found is not None and run["status"] == "waiting_input":
                return found, questions
            await asyncio.sleep(0.02)


async def test_constraint_clarification_preserves_the_original_workflow_answer(workflow_tool_api):
    app, client, _, selected, _ = workflow_tool_api
    run, child, question = await pending_workflow(workflow_tool_api)
    analyses = 0

    async def resolve(_):
        nonlocal analyses
        analyses += 1
        return (
            scope_decision("clarify", question="Which exact files may change?")
            if analyses == 1
            else scope_decision("release", evidence="Withdraw the ambiguous restriction.")
        )

    selected["scope_reply"] = resolve
    original = json.dumps({"approved": True, "text": "Only change the frontend."})
    await answer(client, run["id"], question["id"], original, "workflow-answer")
    clarification, questions = await new_pending_question(client, run["id"], question["id"])
    assert clarification["id"] != question["id"]
    assert clarification["prompt"] == "Which exact files may change?"
    assert next(item for item in questions if item["id"] == question["id"])["status"] == "answered"
    await answer(
        client,
        run["id"],
        clarification["id"],
        "Withdraw the ambiguous restriction.",
        "scope-answer",
    )
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    children = [item for item in snapshot["invocations"] if item["kind"] == "workflow"]
    assert len(children) == 1 and children[0]["id"] == child["id"]
    assert children[0]["status"] == "succeeded" and len(children[0]["artifact_ids"]) == 1
    output = await client.get(f"/api/v1/artifacts/{children[0]['artifact_ids'][0]}/content")
    assert output.json() == {"text": "Only change the frontend."}
    assert final["generation"] == run["generation"]
    async with app.state.runs.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(await app.state.runs.get(run["id"])))
    assert not scope.pending and not scope.restrictions
    assert analyses == 2


async def test_restriction_in_answer_is_applied_before_workflow_continues(workflow_tool_api):
    app, client, _, selected, _ = workflow_tool_api
    run, child, question = await pending_workflow(workflow_tool_api)

    async def restrict(_):
        return scope_decision(evidence="Do not modify files.")

    selected["scope_reply"] = restrict
    await answer(
        client,
        run["id"],
        question["id"],
        json.dumps({"approved": True, "text": "Do not modify files."}),
        "restrict-answer",
    )
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    children = [item for item in snapshot["invocations"] if item["kind"] == "workflow"]
    assert len(children) == 1 and children[0]["id"] == child["id"]
    assert children[0]["status"] == "waiting_input" and not children[0]["artifact_ids"]
    async with app.state.runs.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(await app.state.runs.get(run["id"])))
    assert not scope.pending and len(scope.restrictions) == 1
    assert not scope.restrictions[0].write_scope.allow
    assert final["generation"] == run["generation"]


async def test_parallel_workflow_answers_keep_distinct_checkpoints_and_share_scope_resolution(
    workflow_tool_api,
):
    _, client, session, selected, _ = workflow_tool_api
    selected["parallel"] = True
    analyses = 0

    async def resolve(_):
        nonlocal analyses
        analyses += 1
        return decision(intent="question")

    selected["scope_reply"] = resolve
    accepted = (await create_turn(client, session["id"], "parallel-resume")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    original_ids = {item["id"] for item in snapshot["invocations"] if item["kind"] == "workflow"}
    questions = [item for item in snapshot["questions"] if item["status"] == "pending"]
    assert len(original_ids) == len(questions) == 2
    for index, question in enumerate(questions):
        topic = json.loads(question["prompt"].partition("\n")[2])["input"]["topic"]
        await answer(
            client,
            run["id"],
            question["id"],
            json.dumps({"approved": True, "text": topic}),
            "parallel-answer-" + str(index),
        )
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    children = [item for item in snapshot["invocations"] if item["kind"] == "workflow"]
    assert {item["id"] for item in children} == original_ids
    assert all(
        item["status"] == "succeeded" and len(item["artifact_ids"]) == 1 for item in children
    )
    outputs = [
        (await client.get(f"/api/v1/artifacts/{item['artifact_ids'][0]}/content")).json()["text"]
        for item in children
    ]
    assert set(outputs) == {"WORKFLOW INPUT 0", "WORKFLOW INPUT 1"}
    assert analyses == 1
