"""Reviews are durable, scoped, single-winner, and never pretend to resume execution."""

import asyncio
from datetime import timedelta

import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from tests.api.test_copy_dispatch import occupied_writer
from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import register
from tests.api.test_operations import running as running
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
    RunSnapshotService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.events import StoredEvent
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import RunInputCreate
from zeekagent.domain.serialization import utc_now


def test_job_approval_event_accepts_job_owner_without_run_metadata():
    event = StoredEvent(
        event_id="event-job",
        sequence=1,
        timestamp=utc_now(),
        type="approval.request",
        job_id="job-one",
        payload={
            "approval_id": "approval-one",
            "operation_id": "operation-one",
            "request_version": 1,
            "action_digest": "sha256:" + "a" * 64,
            "status": "pending",
        },
    )
    assert_design_schema("ApprovalEvent", event.model_dump(mode="json"))


async def request_approval(app, run, key="effect", **kwargs):
    operation = await register(app, run, key=key)
    return await app.state.approvals.request(operation.id, high_risk=False, **kwargs)


async def test_reading_a_current_approval_finishes_while_an_unrelated_writer_is_busy(
    app, client, running
):
    approval = await request_approval(app, running, expires_at=utc_now() + timedelta(hours=1))
    async with occupied_writer(app), asyncio.timeout(2):
        current = await client.get(f"/api/v1/approvals/{approval.id}")
    assert current.status_code == 200
    assert (current.json()["id"], current.json()["status"]) == (approval.id, "pending")


async def decide(client, approval, *, decision="approve", scope="none", key="decision", **body):
    return await client.post(
        f"/api/v1/approvals/{approval.id}/decisions",
        headers={"If-Match": f'"{approval.version}"', "Idempotency-Key": key},
        json={
            "expected_version": approval.request_version,
            "action_digest": approval.action_digest,
            "decision": decision,
            "grant_scope": scope,
            **body,
        },
    )


async def test_approval_replays_same_identity_and_snapshot_pages_remain_frozen(
    app, client, running
):
    first = await request_approval(app, running)
    assert (await request_approval(app, running)).id == first.id
    second = await request_approval(app, running, "second")
    snapshot = await RunSnapshotService(app.state.connections.business, page_size=1).capture(
        running.id
    )
    assert set(snapshot.run.pending_approval_ids) == {first.id, second.id}
    assert snapshot.run.status == "running"
    assert len(snapshot.approvals) == 1
    for item in snapshot.approvals:
        assert_design_schema("Approval", item)
    response = await decide(client, second)
    assert response.status_code == 200, response.text
    page = await client.get(snapshot.page_links["approvals"])
    assert page.status_code == 200, page.text
    assert page.json()["items"][0]["status"] == "pending"
    current = await client.get(f"/api/v1/approvals?run_id={running.id}&status=approved")
    assert [item["id"] for item in current.json()["items"]] == [second.id]
    assert_design_schema("ApprovalPage", current.json())
    assert (await app.state.runs.get(running.id)).pending_approval_ids == [first.id]


async def test_first_valid_client_decision_wins_and_same_key_replays(app, client, running):
    approval = await request_approval(app, running)
    responses = await asyncio.gather(
        decide(client, approval), decide(client, approval, decision="reject", key="other")
    )
    assert sorted(response.status_code for response in responses) == [200, 412]
    winner = next(response for response in responses if response.status_code == 200)
    decision = "approve" if winner.json()["approval"]["status"] == "approved" else "reject"
    key = "decision" if decision == "approve" else "other"
    assert (await decide(client, approval, decision=decision, key=key)).json() == winner.json()
    assert_design_schema("ApprovalDecisionResult", winner.json())
    assert winner.json()["resume_queued"] is False
    assert (await app.state.operations.get(approval.operation_id)).status == "not_started"
    assert (await app.state.runs.get(running.id)).pending_approval_ids == []


async def test_request_version_is_independent_from_resource_version(app, client, running):
    approval = await request_approval(app, running, request_version=7)
    wrong = await decide(client, approval, expected_version=1)
    assert wrong.status_code == 409
    correct = await decide(client, approval)
    assert correct.status_code == 200, correct.text
    assert correct.json()["approval"]["request_version"] == 7


@pytest.mark.parametrize(
    "override",
    [
        {"action_digest": "sha256:" + "0" * 64},
        {"decision": "edit", "edited_args": {"content": "other"}},
    ],
)
async def test_unoffered_edits_and_mismatched_digests_do_not_change_pending_review(
    app, client, running, override
):
    approval = await request_approval(app, running)
    response = await decide(client, approval, **override)
    assert response.status_code in {409, 422}
    assert (await app.state.approvals.get(approval.id)).status == "pending"


async def test_expiration_is_persisted_with_run_projection_and_cannot_be_approved(
    app, client, running, monkeypatch
):
    now = utc_now()
    approval = await request_approval(app, running, expires_at=now + timedelta(seconds=10))
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.execution.internal.application.approvals.utc_now",
        lambda: now + timedelta(seconds=11),
    )
    response = await decide(client, approval)
    assert response.status_code == 412
    assert (await app.state.approvals.get(approval.id)).status == "expired"
    assert not (await app.state.runs.get(running.id)).pending_approval_ids


@pytest.mark.parametrize("transition", ["steer", "failed"])
async def test_owner_generation_and_terminal_changes_supersede_pending_reviews(
    app, client, running, transition
):
    approval = await request_approval(app, running)
    if transition == "steer":
        inputs = RunInputService(app.state.connections.business)
        await inputs.submit(
            running.id,
            RunInputCreate(
                kind="steer",
                expected_generation=1,
                input=UserInput.model_validate(
                    {"content_blocks": [{"type": "text", "text": "Stop writing."}]}
                ),
            ),
            (await app.state.runs.get(running.id)).version,
            "steer",
        )
        await inputs.boundary(running.id, 1)
    else:
        await app.state.runs.finish(running.id, 1, "failed")
    assert (await app.state.approvals.get(approval.id)).status == "superseded"
    assert not (await app.state.runs.get(running.id)).pending_approval_ids
    assert (await decide(client, approval)).status_code == 412


async def test_high_risk_review_cannot_offer_or_save_a_reusable_grant(app, client, running):
    operation = await register(app, running)
    with pytest.raises(ValidationError):
        await app.state.approvals.request(operation.id, high_risk=True, grant_scopes=("user",))
    approval = await app.state.approvals.request(operation.id, high_risk=True)
    assert (await decide(client, approval, scope="user")).status_code == 422
    accepted = await decide(client, approval)
    assert accepted.status_code == 200
    assert accepted.json()["grant_id"] is None


async def test_exact_grant_matches_current_scope_and_revocation_takes_effect(app, client, running):
    approval = await request_approval(app, running, grant_scopes=("session", "user"))
    response = await decide(client, approval, scope="session")
    assert response.status_code == 200, response.text
    identifier = response.json()["grant_id"]
    grant = await client.get(f"/api/v1/grants/{identifier}")
    assert_design_schema("Grant", grant.json())
    assert grant.json()["scope_id"] == running.session_id
    operation = await app.state.operations.get(approval.operation_id)
    async with app.state.connections.business.transaction() as transaction:
        assert (await app.state.grants.match(transaction, operation)).id == identifier
        assert (
            await app.state.grants.match(
                transaction, operation.model_copy(update={"target": {"path": "elsewhere"}})
            )
            is None
        )
        assert (
            await app.state.grants.match(
                transaction,
                operation.model_copy(
                    update={"execution_context": ExecutionContext(mode="isolated")}
                ),
            )
            is None
        )
    page = await client.get(f"/api/v1/grants?scope=session&scope_id={running.session_id}")
    assert_design_schema("GrantPage", page.json())
    assert len(page.json()["items"]) == 1
    revoked = await client.delete(f"/api/v1/grants/{identifier}", headers={"If-Match": '"1"'})
    assert revoked.status_code == 204
    async with app.state.connections.business.transaction() as transaction:
        assert await app.state.grants.match(transaction, operation) is None
    assert (await client.get(f"/api/v1/grants/{identifier}")).json()["revoked_at"] is not None
    assert (
        await client.delete(f"/api/v1/grants/{identifier}", headers={"If-Match": '"1"'})
    ).status_code == 412


async def test_job_review_uses_job_owner_and_finishing_job_invalidates_it(app, client):
    await app.state.jobs.enqueue(
        "model_discovery", "/internal/review-test", "job", {}, {}, recovery_policy="restart"
    )
    lease = await app.state.jobs.claim_next({"model_discovery"})
    operation = await app.state.operations.register(
        "job-effect",
        {"tool": "install"},
        {},
        ExecutionContext(mode="trusted_local"),
        job_id=lease.job.id,
    )
    approval = await app.state.approvals.request(
        operation.id, high_risk=False, grant_scopes=("user",)
    )
    assert approval.run_id is None and approval.generation is None
    assert_design_schema("Approval", approval.model_dump(mode="json"))
    with pytest.raises(ServiceError):
        await app.state.approvals.request(operation.id, high_risk=False, request_version=2)
    await app.state.jobs.finish(lease, "failed")
    assert (await app.state.approvals.get(approval.id)).status == "superseded"
    assert (await decide(client, approval)).status_code == 412


async def test_pending_review_prevents_successful_run_completion(app, running):
    approval = await request_approval(app, running)
    with pytest.raises(ServiceError):
        await app.state.runs.finish(running.id, running.generation, "succeeded")
    assert (await app.state.approvals.get(approval.id)).status == "pending"
    assert (await app.state.runs.get(running.id)).status == "running"
