"""Use one durable task execution channel for immediate and deferred specialists."""

from typing import TYPE_CHECKING, Any

from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.domain.verification import VerificationReport
from zeekagent.runtime.task_file_policy import helper_baseline

if TYPE_CHECKING:
    from zeekagent.runtime.delegation import AsyncDelegateInput, Delegation


async def execute_specialist_task(
    delegation: "Delegation", call: FileMutationCall, request: "AsyncDelegateInput"
) -> dict[str, Any]:
    tasks = delegation.tasks
    assert tasks is not None
    result_format = (
        "verification" if delegation.response_schema is VerificationReport else "summary"
    )
    # Immediate specialist questions and final verification inspect the current
    # settled tree. The initial developer baseline can omit main integration edits.
    async with delegation.parent.file_lock:
        baseline = await helper_baseline(delegation.parent)
    started = await tasks.start(
        call,
        {
            "agent": request.agent,
            "task": request.task,
            "context": request.context,
            "images": [image.model_dump(mode="json") for image in request.images],
            "acceptance_criteria": [
                "Deliver the requested read-only report with supported findings and limitations "
                "for the parent to evaluate. Report delivery does not certify the implementation."
            ],
            "result_format": result_format,
        },
        baseline_snapshot_id=baseline,
        managed_by="verification"
        if delegation.response_schema is VerificationReport
        and call.logical_key.startswith("verify:")
        else "coordinator",
    )
    if request.execution_mode == "async":
        return {**started, "execution_mode": "async"}
    identifier = started["task_id"]
    cursor = 0
    while True:
        # Read events first so a completion between the two reads cannot be lost.
        events = await tasks.repository.events(cursor)
        cursor = events["cursor"]
        task = await tasks.repository.get(identifier)
        if task.status not in {"queued", "running", "cancelling"}:
            if task.status == "succeeded":
                # This read-only contract is delivery of a report, not acceptance of
                # implementation changes. Verification still validates real receipts.
                task = await tasks.coordinator.reply(identifier, task.revision, "accept", "")
            return {
                **task.result,
                "invocation_id": task.invocation_id,
                "task_id": identifier,
                "task_status": task.status,
                "task_revision": task.revision,
            }
        await tasks.coordinator.wait(cursor, 30)
