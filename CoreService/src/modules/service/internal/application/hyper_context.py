"""Describe the versioned sources prepared for a coordination model request."""

from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.hyper_handoffs import HyperFileHandoff
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.coordination import CoordinationContext
from zeekagent.modules.contracts.api.coordinator_models import (
    PlanningInput,
)


def planning_sources(
    context: CoordinationContext, inputs: list[PlanningInput]
) -> list[HyperContextSource]:
    entries = []
    for value, fragment in zip(inputs, context.sources, strict=True):
        (origin,) = fragment.references
        projected = value.project_instruction is not None or bool(value.file_rules)
        entries.append(
            HyperContextSource(
                kind="user_input",
                resource_id=origin.resource_id,
                version=origin.version,
                digest=content_digest(value.text) if projected else fragment.digest,
                projection_digest=fragment.digest if projected else None,
                policy_revision=origin.policy_revision,
                included=fragment.included,
                input_id=value.input_id,
                input_revision=value.revision,
            )
        )
        for rule in value.file_rules:
            entries.append(
                HyperContextSource(
                    kind="file_handoff",
                    resource_id=rule.id,
                    version=rule.version,
                    digest=content_digest(
                        rule.model_dump(include=set(HyperFileHandoff.model_fields))
                    ),
                    policy_revision=rule.version,
                    included=fragment.included,
                    input_id=value.input_id,
                    input_revision=value.revision,
                )
            )
    return entries


def review_sources(
    context: CoordinationContext,
    reports: list[HyperReportReference],
    question: HyperContextSource | None,
) -> list[HyperContextSource]:
    root, *report_fragments = context.sources
    (source,) = root.references
    entries = [
        HyperContextSource(
            kind="user_input",
            resource_id=source.resource_id,
            version=source.version,
            digest=root.digest,
            policy_revision=source.policy_revision,
            included=root.included,
            input_id=source.resource_id,
            input_revision=source.version,
        )
    ]
    if question:
        entries.append(question)
    for item, fragment in zip(reports, report_fragments, strict=True):
        (source,) = fragment.references
        entries.append(
            HyperContextSource(
                kind="delivery" if item.kind == "delivery" else "workspace_report",
                resource_id=item.id,
                version=item.version,
                digest=item.digest,
                projection_digest=fragment.digest,
                policy_revision=source.policy_revision,
                included=fragment.included,
                report=item,
            )
        )
    return entries
