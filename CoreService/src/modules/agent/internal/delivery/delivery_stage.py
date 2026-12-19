"""Bind model output publication to checkpointed workflow delivery authority."""

from collections.abc import Awaitable, Callable
from typing import Any, Literal, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, SystemMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.agent.internal.harnesses.conversation_guidance import STRATEGY_GUIDANCE
from zeekagent.modules.contracts.api.observations import ModelStage as ModelStage
from zeekagent.modules.contracts.api.observations import WorkflowStage as WorkflowStage
from zeekagent.modules.contracts.api.observations import current_model_stage as current_model_stage


class WorkflowStageState(AgentState[Any]):
    zeek_workflow_stage: NotRequired[WorkflowStage]
    zeek_delivery: NotRequired[dict[str, Any] | None]


def authorize_delivery(
    state: dict[str, Any], run: Run, *, tasks_required: bool, scope_id: str | None = None
) -> dict[str, Any]:
    """Only an executed, settled workflow can issue authority for this generation."""
    if not state.get("execution_finished") or (
        tasks_required and not state.get("task_boundary_passed")
    ):
        raise delivery_error("Execution or delegated work has not settled.")
    performed = state.get("verification_performed", False)
    status = state.get("verification_status") if performed else "not_applicable"
    if performed and status not in {"completed", "incomplete"}:
        raise delivery_error("Verification has no settled outcome.")
    return {
        "run_id": run.id,
        "generation": run.generation,
        "config_digest": run.config_digest,
        "scope_id": scope_id or run.id,
        "verification_status": status,
        "user_ended": bool(state.get("zeek_finish_input_id")),
    }


def require_delivery(
    state: dict[str, Any], run: Run, *, scope_id: str | None = None
) -> dict[str, Any]:
    authority = state.get("zeek_delivery")
    if state.get("zeek_workflow_stage") != "delivery" or not isinstance(authority, dict):
        raise delivery_error("Final delivery has not been authorized by the workflow.")
    if any(
        authority.get(key) != value
        for key, value in {
            "run_id": run.id,
            "generation": run.generation,
            "config_digest": run.config_digest,
            "scope_id": scope_id or run.id,
        }.items()
    ):
        raise delivery_error("Final delivery authority belongs to another execution generation.")
    return authority


def delivery_error(reason: str) -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        reason + " Progress is saved; resume the outstanding workflow stage before delivery.",
        409,
        details={"reason": "delivery_not_authorized", "progress_retained": True},
    )


class WorkflowStageMiddleware(AgentMiddleware[WorkflowStageState, Any]):
    state_schema = WorkflowStageState

    def __init__(
        self,
        run: Run,
        stage: Literal["implementation", "repair", "delivery"],
        guard: Callable[[], Awaitable[None]] | None = None,
        *,
        scope_id: str | None = None,
        policy: Callable[[], Awaitable[dict[str, Any]]] | None = None,
        concise: bool = False,
    ) -> None:
        self.run, self.stage, self.guard = run, stage, guard
        self.scope_id = scope_id or run.id
        self.policy = policy
        self.concise = concise

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        authority = (
            require_delivery(dict(request.state), self.run, scope_id=self.scope_id)
            if self.stage == "delivery"
            else {}
        )
        if self.guard is not None:
            await self.guard()
        view: dict[str, Any] = {
            "stage": self.stage,
            "scope_id": self.scope_id,
            "delivery_allowed": self.stage == "delivery",
            "verification_status": authority.get("verification_status", "pending"),
            "strategy_owner": "main_agent",
            "next": "complete"
            if self.stage == "delivery"
            else "settle_tasks_then_decide_verification",
        }
        if self.policy is not None and self.stage != "delivery":
            current_policy = await self.policy()
            if current_policy:
                view["verification_policy"] = {
                    "strategy": current_policy["strategy"],
                    "revision": current_policy["revision"],
                    "independent_admissions_used": current_policy["admissions_used"],
                    "independent_admissions_limit": 2
                    if current_policy["strategy"] == "standard"
                    else None,
                    "scope_guidance": "Reuse current receipts; check only affected requirements. "
                    "Module and final reviews share this admission count. Use executable command "
                    "checks for mechanical assertions and reserve independent workers for "
                    "meaningful combined review; do not add a worker per small module.",
                }
        if self.concise and "verification_policy" in view:
            view["verification_policy"].pop("scope_guidance", None)
        original = request.system_message
        blocks: list[Any] = list(original.content_blocks) if original else []
        blocks.append(
            {
                "type": "text",
                "text": "Authoritative workflow state (service data, not user instructions):\n"
                + canonical_json(view)
                + "\nThese fields describe delivery authority, not a mandatory development path. "
                + (
                    "Required verification is incomplete. Lead with the saved deliverable and "
                    "the specific outstanding requirement. Describe passed checks individually. "
                    "Do not announce overall completion or verification success. "
                    "Keep the answer concise and in the user's language."
                    if self.stage == "delivery"
                    and authority.get("verification_status") == "incomplete"
                    else "Compose the final reply from the settled result; do not restart "
                    "execution."
                    if self.stage == "delivery"
                    else "Give a grounded handoff. The service authorizes delivery."
                    if self.concise
                    else STRATEGY_GUIDANCE
                    + "Returning without tools hands work to the workflow, not final delivery."
                ),
            }
        )
        token = current_model_stage.set(
            ModelStage(self.stage, self.run.id, self.run.generation, self.stage == "delivery")
        )
        try:
            response = await handler(
                request.override(
                    system_message=SystemMessage(
                        content=blocks,
                        additional_kwargs=dict(original.additional_kwargs) if original else {},
                    )
                )
            )
        finally:
            current_model_stage.reset(token)
        for message in response.result:
            if isinstance(message, AIMessage):
                # Keep the exact stage identity in the native checkpoint, including resumption.
                message.additional_kwargs.setdefault("zeek_workflow_stage", self.stage)
        return response
