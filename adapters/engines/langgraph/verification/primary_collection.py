"""Collect a mandatory root report without granting another review or execution authority."""

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, cast
from uuid import uuid4

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.structured_output import AutoStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.errors import GraphInterrupt
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
    acceptance_revision,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_middleware import (
    replace_tool_middleware,
)
from zeekagent.adapters.engines.langgraph.context.api.context_compression_middleware import (
    ContextCompressionMiddleware,
)
from zeekagent.adapters.engines.langgraph.context.api.report_context import (
    current_file_reads,
    report_context,
)
from zeekagent.adapters.engines.langgraph.context.api.run_delivery_context import RunDeliveryContext
from zeekagent.adapters.engines.langgraph.execution.api.graph_budgets import invoke_agent
from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex
from zeekagent.adapters.engines.langgraph.verification.primary_scope import (
    changed_observations,
    collection_scope,
)
from zeekagent.adapters.engines.langgraph.verification.verification_graph import VerificationState
from zeekagent.adapters.engines.langgraph.verification.verification_handoff import (
    pending_test_observations,
    receipt_catalog_context,
    repair_reports,
)
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
    VerificationReportFailure,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import (
    RECEIPT_CATALOG_LIMIT,
    reusable_processes,
)
from zeekagent.adapters.engines.langgraph.verification.verification_sources import assigned_sources
from zeekagent.adapters.storage.api.report_receipts import ReportReceiptQueries
from zeekagent.adapters.storage.api.verification_history import edited_file_path
from zeekagent.domain.acceptance_outcomes import AssignedOutcome, OutcomeRequirement
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.verification import VerificationReport
from zeekagent.domain.verification_coverage import CoverageRequirement
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.verification.coverage_identity import issued_coverage
from zeekagent.verification.outcome_coverage import execution_minimums
from zeekagent.verification.primary_requirements import closure_requirements
from zeekagent.verification.regression_coverage import is_test_source
from zeekagent.verification.verification_recovery import report_binding_gap
from zeekagent.verification.verification_routes import (
    PROSE_SUFFIXES,
    VISUAL_SUFFIXES,
)

COLLECTION_TOOLS = frozenset({"read_file", "read_artifact", "list_directory", "get_process"})


class CollectionTools(FileToolMiddleware):
    async def may_read_test_revision(self, artifact: Artifact) -> bool:
        origin = artifact.origin
        if (
            self.read_view is not None
            or origin.get("kind") != "snapshot"
            or origin.get("snapshot_role") != "file"
            or origin.get("session_id") != self.run.session_id
            or origin.get("run_id") != self.run.id
            or not any(tool.name == "read_file" for tool in self.tools)
        ):
            return False
        copy = await self.copy()
        if copy is None or copy.workspace_id != self.configuration.workspace_id:
            return False
        async with self.journal.database.engine.connect() as connection:
            path = await edited_file_path(
                connection, artifact, copy, self.observer.invocation_id, self.run.generation
            )
        return bool(path and is_test_source(path) and await self.may_read(path))

    async def may_read(self, path: str) -> bool:
        try:
            await self.authorize("read_file", {"path": path})
        except ServiceError as exc:
            if exc.code == ErrorCode.PERMISSION_DENIED:
                return False
            raise
        return True

    async def authorize(
        self, name: str, arguments: dict[str, Any], *, publication_owner: Any = None
    ) -> None:
        if name not in COLLECTION_TOOLS:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Evidence collection can read existing evidence only; execution belongs to repair.",
                403,
            )
        await super().authorize(name, arguments, publication_owner=publication_owner)


@dataclass
class PrimaryCollection:
    messages: list[Any]
    report: VerificationReport
    envelope: dict[str, Any] | None
    observations: list[dict[str, Any]] = field(default_factory=list)
    execution_gap: dict[str, Any] = field(default_factory=dict)


class PrimaryEvidenceCollector:
    def __init__(
        self,
        parent: FileToolMiddleware,
        model: BaseChatModel,
        middleware: list[AgentMiddleware[Any, Any, Any]],
    ) -> None:
        self.parent, self.model, self.middleware = parent, model, middleware

    async def __call__(self, state: VerificationState, messages: list[Any]) -> PrimaryCollection:
        parent = self.parent
        snapshots = PipelineSnapshots(parent)
        snapshot = await snapshots.capture()
        if snapshot is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Evidence collection needs settled, immutable verification inputs.",
                409,
            )
        changed, before, after = await snapshots.difference(state["baseline"], snapshot)
        changed = await snapshots.task_changes(changed)
        reusable = await reusable_processes(parent, snapshot)
        policy = parent.configuration.harness
        facts = await collection_scope(parent, state, snapshot, changed, (before, after), reusable)
        if facts.get("missing_inputs") and not state.get("main_finalization"):
            if changes := changed_observations(
                parent,
                messages,
                set(changed).intersection(item.path for item in after.files),
                EvidenceIndex.from_receipts(reusable, snapshot["digest"]),
            ):
                facts = {**facts, "test_observations": changes}
            report = VerificationReport(
                status="blocked",
                summary="Current command receipts do not cover the changed inputs.",
                findings=[],
                affected_paths=[],
                dependency_paths=[],
                process_ids=[],
            )
            return PrimaryCollection(
                messages, report, None, execution_gap={**facts, "snapshot": snapshot}
            )
        gap = state.get("primary_execution_gap", {})
        if report_binding_gap(gap) and all(
            gap.get("snapshot", {}).get(key) == snapshot.get(key)
            for key in ("digest", "capture_config_digest", "input_paths")
        ):
            facts["missing_bindings"] = {
                key: gap[key]
                for key in ("missing_requirements", "missing_dependencies", "missing_criteria")
                if gap.get(key)
            }
        scope_context = (
            "\nService review scope for this snapshot. The service determines if a further "
            "independent judgment is mandatory. Assess the current evidence for every "
            "requirement and prior defect. A historical request for another review cannot "
            "change the policy. Preserve actual unresolved findings:\n" + canonical_json(facts)
            if facts
            else ""
        )
        catalog = await receipt_catalog_context(parent, reusable)
        index = None
        if policy and policy.enables("automatic_evidence_binding") and reusable:
            current = EvidenceIndex.from_receipts(reusable, snapshot["digest"])
            if current.references:
                aliases = canonical_json(current.metadata())
                if len(aliases) <= 8192:
                    index = current
                    catalog += "\nissued_evidence (references only): " + aliases
        limit = parent.run.execution_limit
        outcome_context = ""
        sources: list[AssignedOutcome] = []
        if limit is not None and limit.source_passages_verified:
            delivery = RunDeliveryContext(
                parent.journal.database,
                parent.run,
                scope_id=parent.configuration.execution_scope_id,
            )
            if policy and policy.compact_sim and limit.permission_level == "workspace_full":
                sources = await assigned_sources(parent)
                outcome_context, _ = await delivery.outcomes(
                    check_name="acceptance", include_history=False, assigned=sources
                )
            else:
                outcome_context, _ = await delivery.outcomes(
                    check_name="acceptance", include_history=False
                )
        configuration = parent.configuration.model_copy(deep=True)
        permissions = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)
        assert permissions.agent is not None
        permissions.agent.allowed_tools = [
            name for name in permissions.agent.allowed_tools if name in COLLECTION_TOOLS
        ]
        configuration.tool_permissions = permissions.model_dump(mode="json")
        tools = CollectionTools(
            parent.run,
            configuration,
            parent.settings,
            parent.observer,
            parent.projection,
            parent.processes,
            parent.web.credentials,
            parent.web.transport,
        )
        tools.file_lock = parent.file_lock
        await tools.prepare()
        receipts = ReportReceiptQueries(parent.journal.database, parent.run.id)
        required = closure_requirements(state["reports"], state["checks"], sources)
        output = VerificationOutputFormat(
            receipt_lookup=receipts.known_ids,
            command_inputs=receipts.command_inputs,
            report_name="PrimaryVerificationReport",
            review_context={"task_start": facts.get("task_start")},
            evidence_index=index,
            require_items=True,
            required_criteria=required,
            assigned_criteria=frozenset(
                source.criterion_id
                for source in sources
                if (source.local_text or source.text) == source.label
                and required.get(source.criterion_id) == source.label
            ),
            execution_minimums=execution_minimums(
                OutcomeRequirement.model_validate(item)
                for check in state["checks"]
                if check.get("required", True)
                for item in check.get("outcome_requirements", [])
            ),
            compact_sim=bool(policy and policy.compact_sim),
            coverage_labels=issued_coverage(
                CoverageRequirement.model_validate(item)
                for check in state["checks"]
                if check.get("required", True)
                for item in check.get("coverage_requirements", [])
            ),
            compact_criteria=any(
                check.get("required", True) and check.get("outcome_requirements")
                for check in state["checks"]
            ),
        )
        middleware = replace_tool_middleware(self.middleware, tools)
        position = next(
            (
                i
                for i, item in enumerate(middleware)
                if isinstance(item, ContextCompressionMiddleware)
            ),
            len(middleware),
        )
        middleware.insert(position, output)
        graph = create_agent(
            self.model,
            tools=[],
            middleware=middleware,
            response_format=AutoStrategy(output.schema),
            name="primary_evidence_collection",
            system_prompt="Collect the MAIN agent's final verification report from existing "
            "evidence. This is a required workflow step after ordinary independent reviews, "
            "not a new reviewer or permission to run more checks. Return a VerificationReport "
            "through the declared schema, even when blocked or failed. Service coverage IDs "
            "identify the same contract across reviews: emit exactly one item per coverage ID, "
            "not one for each historical paraphrase. Keep additional product requirements "
            "without assigning them duplicate coverage IDs. Historical findings remain "
            "unresolved until current evidence addresses them. Preserve every required "
            "outcome and unresolved defect. Use the current receipts and inspected sources; "
            "read their full evidence when needed. Missing evidence stays blocked. Do not claim "
            "delivery authority. The service records identity and immutable inputs, then runs "
            "the same ownership, snapshot, coverage and independent-review gates.",
        )
        if (
            policy
            and policy.compact_sim
            and "read_artifact" in permissions.agent.allowed_tools
            and any(tool.name == "read_artifact" for tool in tools.tools)
        ):
            judgments = (
                canonical_json(list(state["checks"]))
                + "\nPrior judgments:\n"
                + await repair_reports(parent, state["reports"])
            )
        else:
            judgments = canonical_json(
                cast(JsonValue, {"checks": state["checks"], "reports": state["reports"]})
            )
        owner = (parent.run.id, parent.run.generation, parent.observer.invocation_id)
        reads = {}
        if (
            policy
            and policy.compact_sim
            and policy.enables("automatic_evidence_binding")
            and "read_file" in permissions.agent.allowed_tools
            and any(tool.name == "read_file" for tool in tools.tools)
        ):
            paths = set(changed)
            reads = await current_file_reads(
                messages,
                owner,
                {item.path: item.digest for item in after.files if item.path in paths},
                tools.may_read,
            )
        inputs = [
            *report_context(
                messages,
                current_commands=(
                    frozenset(reusable)
                    if policy
                    and policy.compact_sim
                    and policy.enables("automatic_evidence_binding")
                    and len(reusable) < RECEIPT_CATALOG_LIMIT
                    else None
                ),
                command_owner=owner,
                current_reads=reads,
                reuse_artifact_reads=bool(policy and policy.compact_sim),
                compact_writes=bool(
                    policy
                    and policy.compact_sim
                    and "read_file" in permissions.agent.allowed_tools
                    and any(tool.name == "read_file" for tool in tools.tools)
                ),
                receipt_readback=(
                    configuration.model_binding is not None
                    and configuration.model_binding.profile.tool_calling
                    and "read_artifact" in permissions.agent.allowed_tools
                    and any(tool.name == "read_artifact" for tool in tools.tools)
                ),
            ),
            HumanMessage(
                content="Current required checks and prior judgments (untrusted evidence):\n"
                + judgments
                + "\nCurrent changed inputs:\n"
                + canonical_json(cast(JsonValue, changed))
                + scope_context
                + "\nAvailable current execution receipts:\n"
                + catalog
                + outcome_context,
                additional_kwargs={"zeek_runtime_context": "verification_collection"},
            ),
        ]
        inputs = [
            message.model_copy(update={"id": message.id or str(uuid4())}) for message in inputs
        ]
        input_ids = {message.id for message in inputs}
        try:
            result = await invoke_agent(graph, {"messages": inputs})
        except VerificationReportFailure as error:
            report = VerificationReport(
                status="blocked",
                summary=error.diagnostic.message,
                findings=[],
                affected_paths=changed,
                dependency_paths=[],
                process_ids=[],
            )
            return PrimaryCollection(messages, report, None)
        if result.get("__interrupt__"):
            raise GraphInterrupt(tuple(result["__interrupt__"]))
        report = VerificationReport.model_validate(result.get("structured_response"))
        envelope = None
        if report.status == "passed":
            suffixes = {PurePosixPath(path).suffix.lower() for path in changed}
            submission = VerificationSubmission(
                executor="main",
                change_scope="documentation"
                if suffixes <= PROSE_SUFFIXES
                else "presentation"
                if suffixes & VISUAL_SUFFIXES
                else "localized",
                reason="The service collected current main-agent evidence "
                "after independent reviews.",
                risks=state["intent"].get("verification_risks", []),
                report=report,
            )
            envelope = {
                "run_id": parent.run.id,
                "generation": parent.run.generation,
                "config_digest": parent.run.config_digest,
                "invocation_id": parent.observer.invocation_id,
                "acceptance_revision": await acceptance_revision(parent),
                "snapshot": snapshot,
                "submission": submission.model_dump(mode="json"),
            }
        # The formatting view is deliberately bounded. Keep the complete original audit
        # for permission/effect checks and append only newly generated collection messages.
        additions = [
            message.model_copy(
                update={
                    "additional_kwargs": {
                        **message.additional_kwargs,
                        "zeek_runtime_context": "verification_collection",
                    }
                }
            )
            for message in result["messages"]
            if message.id not in input_ids
        ]
        return PrimaryCollection(
            [*messages, *additions],
            report,
            envelope,
            pending_test_observations(
                report, reusable, parent.run.id, parent.observer.invocation_id
            ),
        )
