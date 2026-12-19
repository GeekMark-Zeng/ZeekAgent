"""Imported public history preserves ownership while excluding executable source state."""

from tests.api.test_exports import app as app
from tests.api.test_exports import client as client
from tests.api.test_exports import message
from tests.api.test_workspace_export import accept, execute
from tests.api.test_workspace_export import workspace as workspace
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.persistence.import_history import (
    imported_id,
    publish_history,
)
from zeekagent.domain.resources import SessionCreate, UserInput
from zeekagent.domain.runs import TurnCreate
from zeekagent.service.internal.integrations.workspace_bundle import read_bundle


async def test_imported_runs_and_child_messages_keep_public_ownership_without_resuming(
    app, client, workspace
):
    _, source_workspace = workspace
    session = await ResourceService(app.state.connections.business).create_session(
        SessionCreate(workspace_id=source_workspace, execution_mode="trusted_local"),
        "source-session",
    )
    accepted = await app.state.runs.create_turn(
        session.body["id"],
        TurnCreate(
            input=UserInput.model_validate(
                {"content_blocks": [{"type": "text", "text": "Inspect this workspace"}]}
            )
        ),
        "source-turn",
    )
    run = await app.state.runs.claim("source-worker")
    assert run.id == accepted.body["run_id"]
    journal = ExecutionJournal(app.state.connections.business)
    parent = await journal.begin_invocation(run.id, run.generation, "parent")
    child = await journal.begin_invocation(
        run.id, run.generation, "child", kind="subagent", parent_id=parent.id
    )
    parent_attempt = await journal.begin_attempt(parent.id, "parent-graph", kind="graph")
    child_attempt = await journal.begin_attempt(
        child.id, "child-model", kind="model", parent_attempt_id=parent_attempt.id
    )
    await message(
        app,
        run.session_id,
        "Main answer",
        turn_id=run.turn_id,
        invocation_id=parent.id,
        attempt_id=parent_attempt.id,
    )
    await message(
        app,
        run.session_id,
        "Child answer",
        turn_id=run.turn_id,
        invocation_id=child.id,
        attempt_id=child_attempt.id,
    )
    assert (await accept(client, source_workspace, ["sessions"])).status_code == 202
    _, files = await execute(app)
    bundle = read_bundle(files)
    job_id = "import-history-test"
    async with app.state.connections.business.transaction() as transaction:
        count = await publish_history(
            transaction,
            bundle,
            source_workspace,
            job_id,
            "archive-test",
            app.state.working_copies.allocate,
        )
    assert count == 1
    imported_session = imported_id(job_id, "session", run.session_id)
    imported_run = imported_id(job_id, "run", run.id)
    restored = (await client.get("/api/v1/runs/" + imported_run)).json()
    assert restored["status"] == "cancelled" and restored["checkpoint_ref"] is None
    assert restored["pending_approval_ids"] == [] and restored["thread_id"] != run.thread_id
    session_response = (await client.get("/api/v1/sessions/" + imported_session)).json()
    assert (
        session_response["active_run_id"] is None
        and session_response["execution_mode"] == "trusted_local"
    )
    assert session_response["working_copy_id"] is not None
    restored_calls = (await client.get(f"/api/v1/runs/{imported_run}/invocations")).json()["items"]
    assert len(restored_calls) == 2
    nested = next(item for item in restored_calls if item["kind"] == "subagent")
    assert nested["parent_id"] == imported_id(job_id, "invocation", parent.id)
    restored_attempts = (await client.get(f"/api/v1/runs/{imported_run}/attempts")).json()["items"]
    child_result = next(item for item in restored_attempts if item["kind"] == "model")
    assert child_result["parent_attempt_id"] == imported_id(job_id, "attempt", parent_attempt.id)
    assert child_result["status"] == "cancelled"
    history = (await client.get(f"/api/v1/sessions/{imported_session}/messages")).json()["items"]
    child_message = next(
        item for item in history if item["content_blocks"][0].get("text") == "Child answer"
    )
    assert child_message["invocation_id"] == nested["id"]
    assert child_message["source_ids"] == ["archive-test"]
    search = await client.get(
        "/api/v1/messages/search", params={"query": "Child", "session_id": imported_session}
    )
    assert search.status_code == 200
    assert [hit["message"]["id"] for hit in search.json()["items"]] == [child_message["id"]]
    assert search.json()["items"][0]["snippet"] == "Child answer"
