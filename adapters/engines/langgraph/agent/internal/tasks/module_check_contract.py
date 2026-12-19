"""Build deterministic verifier inputs from actual admitted acceptance obligations."""

from typing import Any

from zeekagent.adapters.engines.langgraph.verification.verification_delta import (
    evidence_instructions,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModuleVerificationScope
from zeekagent.domain.module_pipeline_state import ModuleCheckRecord, ModulePipelineState
from zeekagent.domain.serialization import canonical_json

STATIC_CONTEXT_LIMIT = 24 * 1024
RUNTIME_CONTEXT_LIMIT = 32 * 1024


def _invalid(message: str) -> ServiceError:
    return ServiceError(ErrorCode.INVALID_REQUEST, message, 422)


def build_check_contract(
    state: ModulePipelineState,
    scope: ModuleVerificationScope,
    record: ModuleCheckRecord | None = None,
    *,
    review_context: dict[str, Any] | None = None,
) -> AgentTaskContract:
    """Reject oversized requirements before dispatch; never summarize away acceptance facts."""
    modules = {module.id: module for module in state.plan.modules}
    relationships = {relationship.id: relationship for relationship in state.plan.relationships}
    if (
        set(scope.module_ids) - modules.keys()
        or set(scope.requirement_ids) - state.plan.requirements.keys()
        or set(scope.relationship_ids) - relationships.keys()
        or (record is not None and record.scope_id != scope.id)
    ):
        raise _invalid("The verification scope must reference the admitted plan and check record.")
    selected_modules = [modules[identifier] for identifier in scope.module_ids]
    context: dict[str, Any] = {
        "scope": {"id": scope.id, "level": scope.level, "input_paths": scope.input_paths},
        "modules": [
            {
                "id": module.id,
                "files": module.files,
                "objective": module.objective,
                "acceptance_criteria": module.acceptance_criteria,
                "interface_contract": module.interface_contract,
                "depends_on": module.depends_on,
            }
            for module in selected_modules
        ],
        "requirements": {
            identifier: state.plan.requirements[identifier] for identifier in scope.requirement_ids
        },
        "relationships": [
            relationships[identifier].model_dump(mode="json")
            for identifier in scope.relationship_ids
        ],
        "non_goals": state.plan.non_goals,
    }
    if len(canonical_json(context)) > STATIC_CONTEXT_LIMIT:
        raise _invalid(
            "The verification contract exceeds its context budget. Use smaller verification "
            "scopes with focused requirements; do not truncate acceptance criteria."
        )
    context["module_versions"] = record.module_versions if record else {}
    context["retained_process_ids"] = record.retained_process_ids if record else []
    if review_context is not None:
        context["review"] = review_context
    rules = [
        "Inspect only the fixed read-only verification inputs. Do not modify source files or "
        "expand the task beyond its admitted requirements and non-goals.",
        "Check the listed requirements and module acceptance criteria against observed behavior; "
        "distinguish supported conclusions from assumptions and unverified coverage.",
        "Return VerificationReport with actual source or managed process evidence. "
        "Missing inputs, prerequisites, or required coverage mean blocked, not passed.",
        "Reuse retained_process_ids when their results cover the check. Do not repeat completed "
        "commands merely to rebuild a report; execute only necessary missing checks.",
        evidence_instructions(scope.check, [], retained_context=True),
    ]
    if scope.level in {"group", "overall"}:
        rules.append(
            "Validate the actual module interactions and user behavior in this scope. "
            "Mocks or isolated module passes cannot establish real integration coverage."
        )
    if scope.check.requires_process:
        rules.append(
            "Cite actual managed process IDs. A zero exit code alone does not prove coverage "
            "of the declared acceptance criteria."
        )
    if scope.check.required:
        rules.append("This check is required and cannot be skipped or weakened.")
    encoded = canonical_json(context)
    if len(encoded) > RUNTIME_CONTEXT_LIMIT:
        raise _invalid(
            "The verification contract and retained evidence exceed the context budget. "
            "Use smaller check contracts without dropping required evidence."
        )
    criteria = list(
        dict.fromkeys(
            [
                *(state.plan.requirements[key] for key in scope.requirement_ids),
                *(goal for module in selected_modules for goal in module.acceptance_criteria),
            ]
        )
    )
    if len(criteria) > 64:
        criteria = ["Each named requirement and module acceptance outcome in the scoped context."]
    return AgentTaskContract(
        title=scope.check.name,
        purpose="verification",
        template_ref=scope.check.template_ref,
        role_brief="\n".join(rules),
        task=scope.check.instructions,
        context=encoded,
        input_artifact_ids=[review_context["details_artifact_id"]]
        if review_context and isinstance(review_context.get("details_artifact_id"), str)
        else [],
        acceptance_criteria=criteria or [scope.check.name],
    )
