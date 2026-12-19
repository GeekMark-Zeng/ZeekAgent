"""Background review decisions resume the same job without dispatching unapproved effects."""

import asyncio

import pytest

from tests.api.test_approvals import decide
from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from zeekagent.adapters.engines.langgraph.execution.internal.application.job_approvals import (
    JobSuspended,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.jobs import ProviderTestJobResult
from zeekagent.domain.operations import ExecutionContext
from zeekagent.service.internal.runtime.job_dispatcher import JobDispatcher, JobHandler


async def enqueue(app, key="review"):
    result = await app.state.jobs.enqueue(
        "provider_test", "/test-review", key, {}, {}, recovery_policy="restart"
    )
    return result.body["job_id"]


async def operation(app, lease, key="effect"):
    return await app.state.operations.register(
        key,
        {"action": "test_effect"},
        {"resource": "test"},
        ExecutionContext(mode="trusted_local"),
        job_id=lease.job.id,
    )


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_job_waits_and_valid_decision_requeues_the_same_identity(app, client, decision):
    job_id = await enqueue(app)
    lease = await app.state.jobs.claim_next({"provider_test"})
    effect = await operation(app, lease)
    approval = await app.state.approvals.request(effect.id, high_risk=True)
    assert (await app.state.jobs.get(job_id)).approval_ids == [approval.id]
    with pytest.raises(JobSuspended):
        await app.state.job_approvals.wait(lease, approval.id)
    assert (await app.state.jobs.get(job_id)).status == "waiting_approval"
    assert (await app.state.operations.get(effect.id)).status == "not_started"
    assert await app.state.jobs.recover_interrupted() == []
    result = await decide(client, approval, decision=decision)
    assert result.status_code == 200 and result.json()["resume_queued"] is True
    assert await app.state.jobs.claim_next({"provider_test"}, exclude_ids={job_id}) is None
    resumed = await app.state.jobs.claim_next({"provider_test"})
    assert resumed.job.id == job_id and resumed.token != lease.token
    if decision == "approve":
        await app.state.job_approvals.wait(resumed, approval.id)
    else:
        with pytest.raises(ServiceError) as denied:
            await app.state.job_approvals.wait(resumed, approval.id)
        assert denied.value.status_code == 403


async def test_decision_before_wait_does_not_enqueue_a_second_worker(app, client):
    job_id = await enqueue(app)
    lease = await app.state.jobs.claim_next({"provider_test"})
    effect = await operation(app, lease)
    approval = await app.state.approvals.request(effect.id, high_risk=True)
    result = await decide(client, approval)
    assert result.status_code == 200 and not result.json()["resume_queued"]
    await app.state.job_approvals.wait(lease, approval.id)
    assert (await app.state.jobs.get(job_id)).status == "running"
    assert await app.state.jobs.claim_next({"provider_test"}) is None


async def test_multiple_pending_approvals_wait_for_all_acceptances(app, client):
    job_id = await enqueue(app)
    lease = await app.state.jobs.claim_next({"provider_test"})
    first = await app.state.approvals.request(
        (await operation(app, lease, "first")).id, high_risk=True
    )
    second = await app.state.approvals.request(
        (await operation(app, lease, "second")).id, high_risk=True
    )
    with pytest.raises(JobSuspended):
        await app.state.job_approvals.wait(lease, first.id)
    assert not (await decide(client, first, key="first")).json()["resume_queued"]
    assert (await app.state.jobs.get(job_id)).status == "waiting_approval"
    assert (await decide(client, second, key="second")).json()["resume_queued"]


async def test_dispatcher_releases_review_worker_and_executes_only_after_approval(app, client):
    effects = []
    waiting = asyncio.Event()
    approval_holder = []

    async def execute(lease):
        effect = await operation(app, lease)
        approval = await app.state.approvals.request(effect.id, high_risk=True)
        approval_holder[:] = [approval]
        waiting.set()
        await app.state.job_approvals.wait(lease, approval.id)
        effects.append(lease.job.id)
        return ProviderTestJobResult(provider_id="test-provider", test_kind="chat", valid=True)

    dispatcher = JobDispatcher(app.state.jobs, {"provider_test": JobHandler(execute)})
    job_id = await enqueue(app)
    await dispatcher.start()
    try:
        await asyncio.wait_for(waiting.wait(), 5)
        for _ in range(100):
            if (await app.state.jobs.get(job_id)).status == "waiting_approval":
                break
            await asyncio.sleep(0.01)
        assert (await app.state.jobs.get(job_id)).status == "waiting_approval"
        assert effects == []
        assert (await decide(client, approval_holder[0])).status_code == 200
        dispatcher.notify()
        for _ in range(100):
            if (await app.state.jobs.get(job_id)).status == "succeeded":
                break
            await asyncio.sleep(0.01)
        assert (await app.state.jobs.get(job_id)).status == "succeeded"
        assert effects == [job_id]
    finally:
        await dispatcher.stop()
