"""Converge fixed-snapshot reviews using durable evidence, without a run deadline."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, SystemMessage
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.planning.implementation_progress import (
    OBSERVATION_TOOLS,
    repeated_observations,
)
from zeekagent.adapters.engines.langgraph.execution.api.task_errors import TaskModelFailure
from zeekagent.adapters.engines.langgraph.verification.review_observations import (
    VALIDATION_TOOLS,
    review_observations,
)
from zeekagent.adapters.storage.api.context_tables import contexts
from zeekagent.adapters.storage.api.contexts import ContextService
from zeekagent.adapters.storage.api.execution_tables import attempts, invocations, usage_records
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Usage

# Repeated unchanged evidence triggers synthesis; productive calls have no count quota.
REVIEW_REPEATED_CYCLES = 6


@dataclass(frozen=True)
class ReviewFacts:
    model_calls: int = 0
    output_tokens: int = 0


async def review_facts(
    database: Database, invocation_ids: Sequence[str], *, run_id: str | None = None
) -> ReviewFacts:
    """Count sealed attempts, including failed streams, across checkpoint recovery."""
    async with database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(
                    attempts.c.snapshot_json["output_performance"]["output_tokens"].as_integer(),
                    attempts.c.snapshot_json["output_performance"][
                        "observed_output_tokens"
                    ].as_integer(),
                    usage_records.c.usage_json["output_tokens"].as_integer(),
                )
                .outerjoin(usage_records, usage_records.c.attempt_id == attempts.c.id)
                .where(
                    attempts.c.invocation_id.in_(set(invocation_ids)),
                    attempts.c.kind == "model",
                    attempts.c.status != "running",
                    *([attempts.c.run_id == run_id] if run_id is not None else []),
                )
            )
        ).all()
    output_tokens = 0
    for measured, estimated, reported in rows:
        observed = reported
        if observed is None:
            observed = measured
        if observed is None:
            observed = estimated
        output_tokens += max(0, int(observed or 0))
    return ReviewFacts(len(rows), output_tokens)


def progress_diagnostic(reason: str, facts: ReviewFacts, invocation_id: str) -> Diagnostic:
    return Diagnostic(
        code="review_progress_exhausted",
        severity="warning",
        message="The reviewer could not conclude its evidence pass. Existing messages, findings, "
        "tool evidence and the original checkpoint are retained. The review remains incomplete; "
        "the coordinator must inspect that evidence and assign only the remaining scope.",
        details={
            "reason": reason,
            "invocation_id": invocation_id,
            "model_calls": facts.model_calls,
            "output_tokens": facts.output_tokens,
            "review_complete": False,
            "next_action": "Inspect retained evidence; narrow or divide the uncovered scope.",
        },
    )


class ReviewProgressMiddleware(AgentMiddleware[AgentState[Any], Any]):
    """Conclude demonstrably stalled evidence loops without limiting productive review."""

    def __init__(
        self,
        database: Database,
        invocation_id: str,
        *,
        previous_invocation_id: str | None = None,
        report_name: str | None = None,
        task_id: str | None = None,
        run_id: str | None = None,
    ) -> None:
        self.database, self.invocation_id = database, invocation_id
        self.previous_invocation_id, self.report_name = previous_invocation_id, report_name
        self.task_id, self.run_id = task_id, run_id

    async def owners(self) -> list[str]:
        identifiers = {self.invocation_id}
        if self.previous_invocation_id:
            identifiers.add(self.previous_invocation_id)
        if self.task_id is not None and self.run_id is not None:
            async with self.database.engine.connect() as connection:
                identifiers.update(
                    await connection.scalars(
                        select(invocations.c.id).where(
                            invocations.c.run_id == self.run_id,
                            invocations.c.execution_key.startswith("agent-task:"),
                            invocations.c.execution_key.endswith(
                                ":" + self.task_id, autoescape=True
                            ),
                        )
                    )
                )
        return sorted(identifiers)

    async def boundary(
        self, identifiers: Sequence[str], facts: ReviewFacts, reason: str
    ) -> tuple[str, int] | None:
        async with self.database.engine.connect() as connection:
            rows = (
                await connection.execute(
                    select(
                        contexts.c.attempt_id,
                        contexts.c.snapshot_json["diagnostics"],
                        contexts.c.snapshot_json["usage"],
                    )
                    .where(contexts.c.invocation_id.in_(identifiers))
                    .order_by(contexts.c.ordinal.desc())
                )
            ).all()
        for _, diagnostics, _ in rows:
            for diagnostic in diagnostics or []:
                if diagnostic.get("code") == "review_synthesis_boundary":
                    details = diagnostic["details"]
                    if details.get("reason") == "evidence_call_budget":
                        # Old count-only boundaries do not prove a stalled review. Keep their
                        # history intact while allowing the original checkpoint to continue.
                        continue
                    return str(details["reason"]), int(details["model_calls"])
        if not reason:
            return None
        if not rows:
            raise TaskModelFailure(
                progress_diagnostic("missing_observed_review_context", facts, self.invocation_id)
            )
        attempt_id, _, usage = rows[0]
        # This existing context record is already owned by the model attempt. Recording
        # the boundary before dispatch survives a crash without adding native graph nodes,
        # checkpoint channels, new database tables, or fabricated tool executions.
        await ContextService(self.database).usage(
            attempt_id,
            Usage.model_validate(usage),
            diagnostics=[
                Diagnostic(
                    code="review_synthesis_boundary",
                    severity="info",
                    message="The review is synthesizing retained evidence and remaining scope.",
                    details={"reason": reason, "model_calls": facts.model_calls},
                )
            ],
        )
        return reason, facts.model_calls

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        identifiers = await self.owners()
        facts = await review_facts(self.database, identifiers, run_id=self.run_id)
        observations = [
            message.model_copy(
                update={
                    "tool_calls": [
                        {
                            **call,
                            "args": {
                                key: value
                                for key, value in call["args"].items()
                                if call["name"] != "read_file" or key != "max_lines"
                            },
                        }
                        for call in message.tool_calls
                    ]
                }
            )
            if isinstance(message, AIMessage)
            else message
            for message in request.messages
        ]
        # A larger requested page that returns identical evidence is not progress.
        # Keep paths, starting lines and actual results in the unchanged-cycle key.
        cycles, _ = repeated_observations(
            review_observations(observations),
            observation_tools=OBSERVATION_TOOLS | VALIDATION_TOOLS,
        )
        reason = "repeated_unchanged_observations" if cycles >= REVIEW_REPEATED_CYCLES else ""
        boundary = await self.boundary(identifiers, facts, reason)
        if boundary is None:
            return await handler(request)
        reason, synthesis_at = boundary
        if facts.model_calls > synthesis_at:
            # The prior report attempt is durable even if the process stopped before its
            # graph node committed. Resuming cannot grant another evidence loop.
            raise TaskModelFailure(progress_diagnostic(reason, facts, self.invocation_id))
        notice = (
            "Review synthesis boundary: the evidence pass has reached its progress checkpoint "
            f"({reason}). Stop gathering evidence and return your report now using the retained "
            "messages and tool results. No ordinary tools are available. Do not confirm line "
            "numbers again, repeat earlier searches, or invent missing evidence. Preserve every "
            "supported finding, list what was reviewed and what remains unreviewed, and identify "
            "the smallest remaining scope with the relevant paths. A large review may be split "
            "into subsequent scoped assignments that reuse this report and evidence. State passed "
            "only when the entire assigned scope is supported by existing evidence. If anything "
            "required remains unverified, explicitly report blocked/incomplete and explain the "
            "missing coverage; do not present partial work as a clean review. If coverage is "
            "already sufficient, return the supported final outcome without more tools. "
            + (
                f"Deliver the unchanged {self.report_name} schema, including existing findings "
                "and dependency paths; formatting retries must not re-enter investigation."
                if self.report_name
                else "Return a concise summary with findings, covered scope and remaining scope."
            )
        )
        original = request.system_message
        blocks: list[Any] = list(original.content_blocks) if original else []
        blocks.append({"type": "text", "text": notice})
        response = await handler(
            request.override(
                tools=[],
                system_message=SystemMessage(
                    content=blocks,
                    additional_kwargs=dict(original.additional_kwargs) if original else {},
                ),
            )
        )
        outputs = [message for message in response.result if isinstance(message, AIMessage)]
        ordinary_calls = [
            call
            for message in outputs
            for call in [*message.tool_calls, *message.invalid_tool_calls]
            if call.get("name") != self.report_name
        ]
        if ordinary_calls or (
            response.structured_response is None
            and not any(message.text.strip() for message in outputs)
        ):
            raise TaskModelFailure(progress_diagnostic(reason, facts, self.invocation_id))
        return response
