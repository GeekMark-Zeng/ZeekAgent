"""Publish a plan's registrations together with the dependencies that make them visible."""

import json
from typing import Any, Literal

from sqlalchemy import JSON, bindparam, text, update
from uuid_utils import uuid7

from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import (
    publish_new_choices,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    requirements,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.hyper_targets import HyperTargetResolution, TargetBasis
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.serialization import utc_now


def requirement_values(row: HyperTargetResolution, identifier: str, now: str) -> dict[str, Any]:
    return dict(
        id=identifier,
        objective_id=row.objective_id,
        source_input_id=row.source_input_id,
        input_revision=row.input_revision,
        expected_outcome=row.outcome,
        required=True,
        owner_item_id=None,
        participant_refs=[],
        evidence_refs=[],
        version=1,
        created_at=now,
        updated_at=now,
    )


PLACEMENT_BATCH = 256
_INSERT_REQUIREMENTS = """
    INSERT INTO zeek_hyper_requirements (
        id, objective_id, source_input_id, input_revision, expected_outcome, required,
        owner_item_id, participant_refs, evidence_refs, version, created_at, updated_at
    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, '[]', ?, ?, ?)
"""
_INSERT_TARGETS = """
    INSERT INTO zeek_hyper_target_resolutions (
        id, version, objective_id, source_input_id, input_revision, proposal_index,
        outcome, workspace_reference, state, candidates, workspace, basis,
        work_item_id, answer_text, created_at, updated_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""
_INSERT_NODES = """
    INSERT INTO zeek_hyper_plan_outcomes
        (objective_id, input_revision, proposal_index, requirement_id)
    VALUES (?, ?, ?, ?)
"""
_REGISTER = text("""
    INSERT INTO zeek_hyper_work_items (
        id, objective_id, workspace_id, goal_ref, input_revision, execution_settings,
        settings_revision, priority, dispatch_state, ready_since, version,
        intent, management_state, control_epoch, closure, created_at, updated_at
    )
    SELECT json_extract(value, '$[0]'), :objective, json_extract(value, '$[1]'),
           json_extract(value, '$[2]'), :revision, :settings,
           1, 0, CASE WHEN json_extract(value, '$[3]') THEN 'ready' ELSE 'registered' END,
           CASE WHEN json_extract(value, '$[3]') THEN :now END,
           CASE WHEN json_extract(value, '$[3]') THEN 2 ELSE 1 END,
           'active', 'managed', 1, 'open', :now, :now
    FROM json_each(:items)
""").bindparams(bindparam("items", type_=JSON), bindparam("settings", type_=JSON))


def placement_id(kind: Literal["htarget", "requirement", "hitem"]) -> str:
    """Keep adjacent ledger inserts near one another in the SQLite indexes."""
    return kind + "_" + uuid7().hex


class PlacementRows:
    def __init__(
        self,
        objective: str,
        settings: dict[str, Any],
        revision: int,
        now: str | None = None,
        *,
        dependents: set[int] | None = None,
    ) -> None:
        self.objective = objective
        self.settings = settings
        self.revision = revision
        self.now = now or utc_now().isoformat()
        self.dependents = dependents
        self.requirements: dict[str, tuple[str, str, str | None, str | None]] = {}
        self.new_items: list[tuple[str, str, str, bool]] = []
        self.retained_items: list[str] = []
        self.owners: list[dict[str, Any]] = []
        self.targets: list[tuple[Any, ...]] = []
        self.nodes: list[tuple[str, int, int, str]] = []
        self.choices: list[HyperTargetResolution] = []
        self.profiles: dict[int, tuple[HyperWorkspaceSummary, str]] = {}

    def _profile(self, workspace: HyperWorkspaceSummary) -> str:
        # Preserve SQLite's JSON representation and encode a shared snapshot only once.
        key = id(workspace)
        if key not in self.profiles:
            self.profiles[key] = workspace, json.dumps(workspace.model_dump(mode="json"))
        return self.profiles[key][1]

    def new_requirement(self, source_id: str, outcome: str) -> str:
        identifier = placement_id("requirement")
        self.requirements[identifier] = (source_id, outcome, None, None)
        return identifier

    def register(
        self,
        row: HyperTargetResolution,
        workspace: HyperWorkspaceSummary,
        basis: TargetBasis,
        requirement: str,
        prior_owner: str | None,
        require_original: bool,
    ) -> bool:
        row.workspace, row.basis = workspace, basis
        if require_original:
            row.candidates, row.state, row.existing_task_required = [], "needs_choice", True
            return False
        row.work_item_id = self.work_item(
            row.proposal_index, workspace.id, requirement, prior_owner
        )
        row.state, row.existing_task_required = "registered", False
        return prior_owner is None

    def work_item(
        self, index: int, workspace: str, requirement: str, prior_owner: str | None
    ) -> str:
        if prior_owner:
            item = prior_owner
            self.retained_items.append(item)
        else:
            item = placement_id("hitem")
            # A fresh item has no historical grants or dependencies. Its plan declares every
            # incoming edge. Publish roots already ready in this same atomic transaction.
            root = self.dependents is not None and index not in self.dependents
            self.new_items.append((item, workspace, requirement, root))
            if requirement in self.requirements:
                source, outcome, _, _ = self.requirements[requirement]
                self.requirements[requirement] = source, outcome, item, workspace
            else:
                self.owners.append(
                    dict(requirement_key=requirement, owner=item, participants=[workspace])
                )
        return item

    def add_outcome(self, row: HyperTargetResolution, requirement: str) -> None:
        candidates = "[" + ", ".join(self._profile(workspace) for workspace in row.candidates) + "]"
        self.targets.append(
            (
                row.id,
                row.version,
                row.objective_id,
                row.source_input_id,
                row.input_revision,
                row.proposal_index,
                row.outcome,
                row.workspace_reference,
                row.state,
                candidates,
                self._profile(row.workspace) if row.workspace is not None else "null",
                row.basis,
                row.work_item_id,
                row.answer_text,
                self.now,
                self.now,
            )
        )
        self.nodes.append((row.objective_id, row.input_revision, row.proposal_index, requirement))
        if row.state != "registered":
            self.choices.append(row)

    async def flush(self, tx: Transaction) -> None:
        conn = tx.connection
        if self.new_items:
            await conn.execute(
                _REGISTER,
                dict(
                    items=self.new_items,
                    objective=self.objective,
                    revision=self.revision,
                    settings=self.settings,
                    now=self.now,
                ),
            )
            self.new_items.clear()
        if self.retained_items:
            await conn.execute(
                update(work_items)
                .where(work_items.c.id.in_(self.retained_items))
                .values(
                    input_revision=self.revision,
                    version=work_items.c.version + 1,
                    updated_at=self.now,
                )
            )
            self.retained_items.clear()
        if self.requirements:
            await conn.exec_driver_sql(
                _INSERT_REQUIREMENTS,
                [
                    (
                        identifier,
                        self.objective,
                        source,
                        self.revision,
                        outcome,
                        owner,
                        json.dumps([workspace]) if workspace else "[]",
                        2 if owner else 1,
                        self.now,
                        self.now,
                    )
                    for identifier, (source, outcome, owner, workspace) in self.requirements.items()
                ],
            )
            self.requirements.clear()
        if self.owners:
            await conn.execute(
                update(requirements)
                .where(requirements.c.id == bindparam("requirement_key"))
                .values(
                    owner_item_id=bindparam("owner"),
                    participant_refs=bindparam("participants"),
                    version=requirements.c.version + 1,
                    updated_at=self.now,
                ),
                self.owners,
            )
            self.owners.clear()
        if self.targets:
            await conn.exec_driver_sql(_INSERT_TARGETS, self.targets)
            await conn.exec_driver_sql(_INSERT_NODES, self.nodes)
            self.targets.clear()
            self.nodes.clear()
        if self.choices:
            await publish_new_choices(tx, self.choices)
            self.choices.clear()
