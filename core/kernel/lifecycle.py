"""Drive claimed runs independently of the execution engine and harness."""

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import PhaseSummary, Run, RunConfiguration
from zeekagent.kernel.control import IterationExit
from zeekagent.ports.api.run_lifecycle import ClaimInputs, ClaimJournal, ClaimStore


async def execute_claim(
    claimed: Run,
    *,
    runs: ClaimStore,
    inputs: ClaimInputs,
    journal: ClaimJournal,
    model_source: ContextVar[tuple[str, str] | None],
    diagnose: Callable[[Exception], Diagnostic],
    execute_step: Callable[[Run, RunConfiguration], Awaitable[IterationExit]],
    stopping: Callable[[], bool],
    retryable: Callable[[Exception], bool],
    queue_answered: Callable[[str], Awaitable[None]],
    notify_children: Callable[[str], Awaitable[None]],
) -> None:
    run = claimed
    source_token = None
    try:
        configuration = await runs.configuration(run.id)
        restricted = any(
            limit is not None and limit.allowed_model_routes is not None
            for limit in (claimed.execution_limit, configuration.execution_limit)
        )
        if not restricted:
            restricted = await runs.needs_source_routing(run)
        if restricted:
            source_token = model_source.set((run.session_id, run.id))
        if configuration.model_binding is None and configuration.workflow is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "This run has no resolved model configuration.",
                503,
            )
        while True:
            current = await runs.get(run.id)
            if current.generation != run.generation or current.status not in {
                "running",
                "cancelling",
            }:
                return
            if current.status == "cancelling":
                await runs.finish(run.id, current.generation, "cancelled")
                return
            if stopping():
                await runs.finish(
                    run.id,
                    current.generation,
                    "recovery_required",
                    "The service stopped before the next execution boundary.",
                )
                return
            if current.pending_hyper_adoption:
                current = await runs.apply_live_adoption(current, configuration)
                if current.execution_limit_ref and source_token is None:
                    source_token = model_source.set((current.session_id, current.id))
            preserve = configuration.inline_workflow_guidance or (
                configuration.tracks_workflow_guidance
                and await runs.has_workflow_in_progress(current)
            )
            preserve = preserve or configuration.task_scope_required
            boundary = await inputs.boundary(
                run.id,
                current.generation,
                preserve_generation=preserve,
            )
            run = boundary.run
            stopped = await execute_step(run, configuration)
            current = await runs.get(run.id)
            if current.generation != run.generation or current.status not in {
                "running",
                "cancelling",
            }:
                return
            if stopped == "cancelled" or current.status == "cancelling":
                await runs.finish(run.id, run.generation, "cancelled")
                return
            if stopped == "awaiting_children":
                await runs.await_children(run)
                await notify_children(run.id)
                return
            if stopped == "waiting_input" or stopped == "waiting_approval":
                await runs.set_waiting(
                    run.id,
                    run.generation,
                    stopped,
                    "The graph is waiting for a saved user decision.",
                )
                await queue_answered(run.id)
                return
            if stopped == "shutdown":
                await runs.finish(
                    run.id,
                    run.generation,
                    "recovery_required",
                    "The service stopped during execution.",
                )
                return
            if stopped == "paused":
                return
            if stopped in {"user_finished", "guided"} or current.pending_input_ids:
                continue
            try:
                await runs.finish(run.id, run.generation, "succeeded")
                return
            except ServiceError as error:
                if (
                    error.details.get("reason")
                    not in ("addressed_input_pending", "live_adoption_pending")
                    and not (await runs.get(run.id)).pending_input_ids
                ):
                    raise
    except asyncio.CancelledError:
        current = await runs.get(run.id)
        if current.generation == run.generation and current.status == "running":
            await runs.finish(
                run.id,
                current.generation,
                "recovery_required",
                "The service stopped during execution.",
            )
        raise
    except Exception as error:
        current = await runs.get(run.id)
        if current.generation != run.generation:
            return
        if current.status == "cancelling":
            await runs.finish(run.id, current.generation, "cancelled")
        elif current.status == "running":
            diagnostic = diagnose(error)
            reason = diagnostic.message
            for phase in reversed(current.phases):
                if phase.status in {"started", "failed"} and phase.generation in {
                    None,
                    current.generation,
                }:
                    await journal.phase(
                        run.id,
                        current.generation,
                        PhaseSummary(
                            phase=phase.phase,
                            iteration=phase.iteration,
                            status="failed",
                            reason=reason,
                            details={
                                **phase.details,
                                "diagnostic": diagnostic.model_dump(mode="json"),
                            },
                        ),
                    )
                    break
            recovery = (
                isinstance(error, ServiceError) and error.details.get("recovery_required") is True
            )
            if not recovery and (
                retryable(error)
                or isinstance(error, ServiceError)
                and error.details.get("external_request_exhausted") is True
            ):
                await runs.set_waiting(run.id, current.generation, "paused", reason)
            else:
                await runs.finish(
                    run.id,
                    current.generation,
                    "recovery_required" if recovery else "failed",
                    reason,
                )
    finally:
        if source_token is not None:
            model_source.reset(source_token)
