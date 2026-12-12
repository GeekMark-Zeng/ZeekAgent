"""Persistent jobs enforce claim ownership and never manufacture successful results."""

import asyncio

import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_hyperagent_objectives import enable_coordination, open_local
from tests.persistence import test_transactions as fixtures
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import (
    ModelDiscoveryJobResult,
    ProviderTestJobResult,
    SessionDeleteJobResult,
    SessionTitleJobResult,
)
from zeekagent.modules.service.internal.runtime.job_dispatcher import JobDispatcher, JobHandler
from zeekagent.modules.storage.internal.application.jobs import JobService
from zeekagent.modules.storage.internal.persistence.event_log import EventLog, EventScope

connections = fixtures.connections
database = fixtures.database


@pytest.fixture
def jobs(database):
    return JobService(database)


async def enqueue(jobs, key="one", *, policy="restart", kind="model_discovery"):
    result = await jobs.enqueue(
        kind, "/probe", key, {"key": key}, {"provider_id": "example"}, recovery_policy=policy
    )
    assert_design_schema("JobAccepted", result.body)
    return result.body["job_id"]


async def test_slow_session_titles_leave_capacity_for_an_interactive_job(jobs):
    release, started = asyncio.Event(), asyncio.Event()
    titles = [await enqueue(jobs, f"title-{i}", kind="session_title") for i in range(2)]

    async def title(lease):
        started.set()
        await release.wait()
        return SessionTitleJobResult(session_id=lease.job.id, title="Ledger")

    async def discover(_lease):
        return ModelDiscoveryJobResult(provider_id="example")

    dispatcher = JobDispatcher(
        jobs,
        {"session_title": JobHandler(title), "model_discovery": JobHandler(discover)},
        max_workers=2,
    )
    await dispatcher.start()
    try:
        await asyncio.wait_for(started.wait(), 1)
        probe = await enqueue(jobs, "interactive")
        result = await asyncio.wait_for(wait_job(jobs, probe, "succeeded"), 1)
        assert result.result.provider_id == "example"
        assert (await jobs.get(titles[1])).status == "queued"
        release.set()
        for identifier in titles:
            assert (await wait_job(jobs, identifier, "succeeded")).result.title == "Ledger"
    finally:
        release.set()
        await dispatcher.stop()


async def test_departed_worker_is_reconciled_without_touching_a_sibling_lease(jobs, monkeypatch):
    active, release = asyncio.Event(), asyncio.Event()
    calls = []
    held = await enqueue(jobs, "held")
    probe = await enqueue(jobs, "probe", kind="provider_test", policy="reconcile")
    finish = jobs.finish

    async def lose_publication(lease, status, **kwargs):
        if lease.job.id == probe:
            raise OSError("Cannot persist either completion or fallback")
        return await finish(lease, status, **kwargs)

    async def discover(lease):
        active.set()
        await release.wait()
        return ModelDiscoveryJobResult(provider_id="example")

    async def execute(lease):
        await active.wait()
        calls.append(lease.job.id)
        return ProviderTestJobResult(provider_id="example", test_kind="chat", valid=True)

    monkeypatch.setattr(jobs, "finish", lose_publication)
    dispatcher = JobDispatcher(
        jobs, {"model_discovery": JobHandler(discover), "provider_test": JobHandler(execute)}
    )
    await dispatcher.start()
    try:
        interrupted = await wait_job(jobs, probe, "recovery_required")
        assert interrupted.result is None and interrupted.attempts == 1
        assert calls == [probe]
        assert (await jobs.get(held)).status == "running"
        release.set()
        assert (await wait_job(jobs, held, "succeeded")).attempts == 1
    finally:
        release.set()
        await dispatcher.stop()


async def test_deadline_settlement_failure_cannot_strand_a_queued_probe(jobs):
    busy, release = asyncio.Event(), asyncio.Event()
    dispatched = []

    async def hold(lease):
        busy.set()
        await release.wait()
        return ModelDiscoveryJobResult(provider_id="example")

    async def probe(lease):
        dispatched.append(lease.job.id)
        return ProviderTestJobResult(provider_id="example", test_kind="chat", valid=True)

    def unavailable(lease, seconds):
        raise OSError("Failed to construct the expired reply")

    await enqueue(jobs, "busy")
    dispatcher = JobDispatcher(
        jobs,
        {
            "model_discovery": JobHandler(hold),
            "provider_test": JobHandler(probe, timeout_seconds=0.01, deadline_result=unavailable),
        },
        max_workers=1,
    )
    await dispatcher.start()
    try:
        await asyncio.wait_for(busy.wait(), 5)
        stale = await enqueue(jobs, "expired", kind="provider_test", policy="reconcile")
        expired = await wait_job(jobs, stale, "recovery_required")
        assert expired.result is None and expired.attempts == 1 and not dispatched
    finally:
        release.set()
        await dispatcher.stop()


async def test_automatic_worker_recovery_respects_the_configured_attempt_budget(jobs):
    identifier = await enqueue(jobs, "transient")
    first = await jobs.claim_next({"model_discovery"})
    await jobs.recover_worker(identifier, first.token, max_attempts=2)
    retry = await jobs.claim_next({"model_discovery"})
    assert retry and retry.job.id == identifier and retry.job.attempts == 2
    await jobs.recover_worker(identifier, retry.token, max_attempts=2)
    assert (await jobs.get(identifier)).status == "recovery_required"
    assert await jobs.claim_next({"model_discovery"}) is None


async def test_delayed_reconciliation_cannot_take_a_replacement_workers_job(jobs):
    identifier = await enqueue(jobs, "rotated")
    first = await jobs.claim_next({"model_discovery"})
    await jobs.recover_interrupted()
    current = await jobs.claim_next({"model_discovery"})
    assert current and first and current.token != first.token
    await jobs.recover_worker(identifier, first.token)
    assert await jobs.lease_status(current) == "running"
    completed = await jobs.finish(
        current, "succeeded", result=ModelDiscoveryJobResult(provider_id="example")
    )
    await jobs.recover_worker(identifier, current.token)
    assert await jobs.get(identifier) == completed


async def wait_job(jobs, job_id, status):
    async with asyncio.timeout(5):
        while True:
            job = await jobs.get(job_id)
            if job.status == status:
                return job
            await asyncio.sleep(0.01)


async def test_only_committed_jobs_wake_an_idle_dispatcher(jobs, monkeypatch):
    parked, notified = asyncio.Event(), asyncio.Event()
    claimed_after_notification = []

    async def discover(lease):
        claimed_after_notification.append((lease.job.id, notified.is_set()))
        return ModelDiscoveryJobResult(provider_id="example")

    dispatcher = JobDispatcher(jobs, {"model_discovery": JobHandler(discover)})
    wait = dispatcher.wake.wait

    async def observe_first_wait():
        if not parked.is_set():
            parked.set()
            await wait()
            notified.set()
        else:
            await wait()

    monkeypatch.setattr(dispatcher.wake, "wait", observe_first_wait)
    await dispatcher.start()
    try:
        await asyncio.wait_for(parked.wait(), 5)
        with pytest.raises(RuntimeError, match="Roll back"):
            async with jobs.database.transaction() as transaction:
                await jobs.enqueue_in_transaction(
                    transaction, "model_discovery", {}, recovery_policy="restart"
                )
                assert not dispatcher.wake.is_set()
                raise RuntimeError("Roll back")
        assert not dispatcher.wake.is_set() and not notified.is_set()

        identifier = await enqueue(jobs)
        await wait_job(jobs, identifier, "succeeded")
        assert claimed_after_notification == [(identifier, True)]
    finally:
        await dispatcher.stop()


async def test_cleanup_has_one_background_slot_without_starving_interactive_jobs(jobs):
    started = asyncio.Event()
    release = asyncio.Event()
    active = []

    async def cleanup(lease):
        active.append(lease.job.id)
        started.set()
        await release.wait()
        return SessionDeleteJobResult(session_id="retired")

    async def discover(lease):
        return ModelDiscoveryJobResult(provider_id="example")

    first = await enqueue(jobs, "cleanup-one", kind="session_delete")
    second = await enqueue(jobs, "cleanup-two", kind="session_delete")
    probe = await enqueue(jobs, "probe")
    dispatcher = JobDispatcher(
        jobs,
        {
            "session_delete": JobHandler(cleanup),
            "model_discovery": JobHandler(discover),
        },
        max_workers=1,
    )
    await dispatcher.start()
    try:
        await asyncio.wait_for(started.wait(), 1)
        result = await asyncio.wait_for(wait_job(jobs, probe, "succeeded"), 1)
        assert result.result.provider_id == "example"
        assert active == [first]
        assert (await jobs.get(second)).status == "queued"
        release.set()
        await wait_job(jobs, second, "succeeded")
        assert active == [first, second]
    finally:
        release.set()
        await dispatcher.stop()


async def test_idempotent_job_acceptance_and_concurrent_claim_have_one_owner(jobs):
    job_ids = await asyncio.gather(*(enqueue(jobs) for _ in range(5)))
    assert len(set(job_ids)) == 1
    leases = await asyncio.gather(*(jobs.claim_next({"model_discovery"}) for _ in range(5)))
    claimed = [lease for lease in leases if lease is not None]
    assert len(claimed) == 1
    assert claimed[0].job.attempts == 1
    assert claimed[0].payload == {"provider_id": "example"}


async def test_coordination_jobs_serialize_per_objective_and_allow_other_objectives_to_run(app):
    async with open_local(app) as client:
        await enable_coordination(client)
    jobs = app.state.jobs
    kinds = {"hyper_coordination", "hyper_review"}
    async with jobs.database.transaction() as tx:
        for goal, kind in (
            ("first", "hyper_coordination"),
            ("first", "hyper_review"),
            ("second", "hyper_review"),
        ):
            await jobs.enqueue_in_transaction(
                tx, kind, {"objective_id": goal}, recovery_policy="restart"
            )
    leases = [await jobs.claim_next(kinds) for _ in range(3)]
    assert [lease.payload["objective_id"] for lease in leases if lease] == ["first", "second"]
    await jobs.finish(leases[0], "cancelled")
    remaining = await jobs.claim_next(kinds)
    assert remaining.job.kind == "hyper_review" and remaining.payload["objective_id"] == "first"


async def test_completed_job_result_is_validated_and_published_once(jobs):
    job_id = await enqueue(jobs)
    lease = await jobs.claim_next({"model_discovery"})
    result = ModelDiscoveryJobResult(provider_id="example")
    completed = await jobs.finish(lease, "succeeded", result=result)
    assert_design_schema("Job", completed.model_dump(mode="json"))
    assert await jobs.finish(lease, "succeeded", result=result) == completed
    assert (await jobs.get(job_id)).result == result
    log = EventLog(jobs.database)
    scope = EventScope()
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    assert [event.payload["status"] for event in events] == ["queued", "running", "succeeded"]
    for event in events:
        assert_design_schema("JobEvent", event.model_dump(mode="json"))


async def test_missing_or_wrong_result_cannot_mark_a_job_successful(jobs):
    job_id = await enqueue(jobs)
    lease = await jobs.claim_next({"model_discovery"})
    with pytest.raises(ValidationError):
        await jobs.finish(lease, "succeeded")
    with pytest.raises(ValidationError):
        await jobs.finish(
            lease,
            "succeeded",
            result=ProviderTestJobResult(provider_id="example", test_kind="chat", valid=True),
        )
    assert (await jobs.get(job_id)).status == "running"


async def test_restart_requeues_safe_reads_and_rejects_the_previous_worker(jobs):
    job_id = await enqueue(jobs)
    original = await jobs.claim_next({"model_discovery"})
    recovered = await jobs.recover_interrupted()
    assert recovered[0].status == "queued"
    next_attempt = await jobs.claim_next({"model_discovery"})
    assert next_attempt.job.id == job_id
    assert next_attempt.job.attempts == 2
    with pytest.raises(ServiceError) as error:
        await jobs.finish(
            original, "succeeded", result=ModelDiscoveryJobResult(provider_id="example")
        )
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def test_unknown_completion_is_not_retried_after_worker_loss(jobs):
    job_id = await enqueue(jobs, policy="reconcile", kind="provider_test")
    await jobs.claim_next({"provider_test"})
    await jobs.recover_interrupted()
    assert (await jobs.get(job_id)).status == "recovery_required"
    assert await jobs.claim_next({"provider_test"}) is None


async def test_cancelled_worker_does_not_publish_a_late_success(jobs):
    from unittest.mock import AsyncMock

    job_id = await enqueue(jobs)
    lease = await jobs.claim_next({"model_discovery"})
    notification = jobs.database.job_queue_changed
    notification.clear()
    async with jobs.database.transaction() as transaction:
        pending = await jobs.request_cancel(transaction, job_id)
        assert not notification.is_set()
    assert notification.is_set()
    assert pending.status == "cancelling"
    assert_design_schema("Job", pending.model_dump(mode="json"))
    publish = AsyncMock()
    result = await jobs.finish(
        lease,
        "succeeded",
        result=ModelDiscoveryJobResult(provider_id="example"),
        publish=publish,
    )
    assert result.status == "cancelled" and result.result is None
    publish.assert_not_awaited()


async def test_restart_finishes_requested_cancellation_without_restarting_the_job(jobs):
    job_id = await enqueue(jobs)
    lease = await jobs.claim_next({"model_discovery"})
    async with jobs.database.transaction() as transaction:
        await jobs.request_cancel(transaction, job_id)
    await jobs.recover_interrupted()
    assert (await jobs.get(job_id)).status == "cancelled"
    assert await jobs.claim_next({"model_discovery"}) is None
    with pytest.raises(ServiceError):
        await jobs.finish(lease, "succeeded", result=ModelDiscoveryJobResult(provider_id="example"))


async def test_cancelled_job_waiting_for_maintenance_settles_before_maintenance_ends(jobs):
    executed = []

    async def discover(lease):
        executed.append(lease.job.id)
        return ModelDiscoveryJobResult(provider_id="example")

    identifier = await enqueue(jobs)
    dispatcher = JobDispatcher(jobs, {"model_discovery": JobHandler(discover)}, max_workers=1)
    try:
        async with jobs.database.maintenance.reclaim():
            await dispatcher.start()
            await wait_job(jobs, identifier, "running")
            async with jobs.database.transaction() as transaction:
                cancelling = await jobs.request_cancel(transaction, identifier)
            assert cancelling.status == "cancelling"
            cancelled = await wait_job(jobs, identifier, "cancelled")
            assert cancelled.result is None and not executed
        next_id = await enqueue(jobs, "next")
        assert (await wait_job(jobs, next_id, "succeeded")).attempts == 1
        assert executed == [next_id]
    finally:
        await dispatcher.stop()


async def test_cancel_committed_between_claim_and_start_skips_the_handler(jobs, monkeypatch):
    called = False
    publishing_cancel, dispatcher_checked = asyncio.Event(), asyncio.Event()

    async def discover(lease):
        nonlocal called
        called = True
        return ModelDiscoveryJobResult(provider_id="example")

    claim = jobs.claim_next

    async def cancel_at_claim(*args, **kwargs):
        lease = await claim(*args, **kwargs)
        if lease is not None:
            async with jobs.database.transaction() as transaction:
                await jobs.request_cancel(transaction, lease.job.id)
        return lease

    monkeypatch.setattr(jobs, "claim_next", cancel_at_claim)
    identifier = await enqueue(jobs)
    dispatcher = JobDispatcher(jobs, {"model_discovery": JobHandler(discover)})
    finish, cancelling_ids = jobs.finish, jobs.cancelling_ids

    async def finish_after_cancel_poll(lease, status, **options):
        if status == "cancelled":
            publishing_cancel.set()
            dispatcher.notify()
            await dispatcher_checked.wait()
        return await finish(lease, status, **options)

    async def observe_cancel_poll(active):
        if not publishing_cancel.is_set():
            return set()
        result = await cancelling_ids(active)
        dispatcher_checked.set()
        return result

    monkeypatch.setattr(jobs, "finish", finish_after_cancel_poll)
    monkeypatch.setattr(jobs, "cancelling_ids", observe_cancel_poll)
    await dispatcher.start()
    try:
        assert (await wait_job(jobs, identifier, "cancelled")).result is None
        assert not called
    finally:
        await dispatcher.stop()


async def test_dispatcher_publishes_handler_result_and_leaves_unregistered_kinds_queued(jobs):
    async def discover(lease):
        return ModelDiscoveryJobResult(provider_id=lease.payload["provider_id"])

    job_id = await enqueue(jobs)
    pending_id = await enqueue(jobs, "unregistered", kind="provider_test")
    dispatcher = JobDispatcher(jobs, {"model_discovery": JobHandler(discover)})
    await dispatcher.start()
    try:
        completed = await wait_job(jobs, job_id, "succeeded")
        assert completed.result.provider_id == "example"
        assert (await jobs.get(pending_id)).status == "queued"
    finally:
        await dispatcher.stop()


async def test_handler_timeout_cleans_up_and_records_failure(jobs):
    cleaned = asyncio.Event()

    async def wait_forever(lease):
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    job_id = await enqueue(jobs)
    dispatcher = JobDispatcher(jobs, {"model_discovery": JobHandler(wait_forever, 0.05)})
    await dispatcher.start()
    try:
        failed = await wait_job(jobs, job_id, "failed")
        assert cleaned.is_set()
        assert failed.result is None
        assert failed.diagnostics[0].code == "job_timeout"
    finally:
        await dispatcher.stop()


async def test_shutdown_waits_for_handler_cleanup_and_preserves_recovery_policy(jobs):
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def probe(lease):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    job_id = await enqueue(jobs, policy="reconcile", kind="provider_test")
    dispatcher = JobDispatcher(jobs, {"provider_test": JobHandler(probe)})
    await dispatcher.start()
    async with asyncio.timeout(5):
        await started.wait()
        await dispatcher.stop()
    assert cleaned.is_set()
    assert (await jobs.get(job_id)).status == "recovery_required"


async def test_background_worker_limit_keeps_later_jobs_queued(jobs):
    started = asyncio.Queue()
    release = asyncio.Event()

    async def discover(lease):
        await started.put(lease.job.id)
        await release.wait()
        return ModelDiscoveryJobResult(provider_id="example")

    first = await enqueue(jobs)
    second = await enqueue(jobs, "second")
    dispatcher = JobDispatcher(jobs, {"model_discovery": JobHandler(discover)}, max_workers=1)
    await dispatcher.start()
    try:
        async with asyncio.timeout(5):
            assert await started.get() == first
        assert (await jobs.get(second)).status == "queued"
        assert started.empty()
        release.set()
        assert (await wait_job(jobs, first, "succeeded")).attempts == 1
        assert (await wait_job(jobs, second, "succeeded")).attempts == 1
    finally:
        release.set()
        await dispatcher.stop()
