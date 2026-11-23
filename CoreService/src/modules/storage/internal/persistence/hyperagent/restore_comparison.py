"""Compare offline coordination receipts without importing permissions or private messages."""

import json
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from zeekagent.domain.hyper_restore import (
    Comparison,
    HyperRestoreFile,
    HyperRestoreFileVersion,
    HyperRestoreReview,
    HyperRestoreTaskFacts,
    HyperRestoreTaskReview,
    ReviewReason,
    workspace_binding,
)
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_outputs import (
    NATIVE_BINDINGS,
    recorded_outputs,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    TASK_SCOPE,
    task_scope_digest,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import (
    INTAKE_PREFIX,
    MODEL_SETTING,
    CoordinationSettings,
)
from zeekagent.modules.storage.internal.persistence.restore_guard import checked_file


@dataclass
class GoalState:
    row: sqlite3.Row
    items: dict[str, HyperRestoreTaskFacts] = field(default_factory=dict)
    files: dict[str, dict[str, HyperRestoreFileVersion]] = field(default_factory=dict)
    independent: dict[str, PermissionLevel] = field(default_factory=dict)
    linked: set[str] = field(default_factory=set)


@dataclass
class Observations:
    owner: str
    epoch: str
    policy: CoordinationSettings
    goals: dict[str, GoalState]
    unsettled_workspaces: set[str]
    paused_workspaces: dict[str, str]


_GOALS = """
    SELECT g.id, g.created_at, g.client_request_id, g.intent, g.input_revision, g.control_epoch,
           g.requirements_revision, g.review_required, g.closure, g.version,
           (SELECT MAX(u.input_revision) FROM zeek_hyper_inputs u
             WHERE u.objective_id=g.id AND u.issuer_kind='user') AS last_input,
           EXISTS(SELECT 1 FROM zeek_hyper_file_rules f WHERE f.objective_id=g.id) AS file_history,
           EXISTS(SELECT 1 FROM zeek_hyper_transitions t WHERE t.objective_id=g.id
                     AND t.action IN ('dispatch', 'adopt_development')) AS execution_history
      FROM zeek_hyper_objectives g
"""

_ITEMS = (
    NATIVE_BINDINGS
    + """
    , history AS (
        SELECT b.item, b.run_id, r.status, r.generation,
               COUNT(*) OVER (PARTITION BY b.item) AS count,
               MAX(CASE WHEN r.status IS NULL OR r.status NOT IN ('failed','succeeded','cancelled')
                          OR json_extract(r.snapshot_json,'$.development_id') IS NULL
                          OR EXISTS(SELECT 1 FROM zeek_agent_tasks a
                              JOIN zeek_agent_task_leases l ON l.task_id=a.id
                             WHERE a.development_id=json_extract(r.snapshot_json,'$.development_id')
                               AND a.run_id=b.run_id AND l.owner IS NOT NULL)
                        THEN 1 ELSE 0 END) OVER (PARTITION BY b.item) AS unfinished,
               ROW_NUMBER() OVER (PARTITION BY b.item ORDER BY r.created_at DESC,b.run_id DESC) pos
          FROM bindings b LEFT JOIN zeek_runs r ON r.id=b.run_id
    ), effects AS (
        SELECT b.item, SUM(o.status='succeeded') AS succeeded,
               SUM(o.status IN ('unknown','running')) AS unsettled,
               MAX(p.status IN ('starting','running','stopping','recovery_required')) AS unfinished,
               MIN(CASE WHEN o.status IN ('unknown','running') THEN o.id END) AS unresolved
          FROM bindings b CROSS JOIN zeek_operations o
            ON o.owner_key='run:'||b.run_id AND o.run_id=b.run_id
          LEFT JOIN zeek_processes p ON p.operation_id=o.id AND p.run_id=b.run_id
         GROUP BY b.item
    )
    SELECT w.*, ws.display_name AS workspace_name, ws.canonical_root AS workspace_root,
           ws.root_identity, ws.location_epoch,
           (ws.deleted_at IS NULL AND ws.archived_at IS NULL) AS available,
           req.expected_outcome AS outcome,
           h.run_id, h.status AS run_status, h.generation, COALESCE(h.count,0) AS run_count,
           COALESCE(e.succeeded,0) AS succeeded, COALESCE(e.unsettled,0) AS unsettled, e.unresolved,
           (COALESCE(h.unfinished,0) OR COALESCE(e.unfinished,0)) AS unfinished,
           EXISTS(SELECT 1 FROM zeek_hyper_transitions t WHERE t.scope_kind='work_item'
                    AND t.scope_id=w.id
                    AND t.action IN ('adopt_development','dispatch')) AS dispatch_history
      FROM zeek_hyper_work_items w
      JOIN zeek_workspaces ws ON ws.id=w.workspace_id
      LEFT JOIN zeek_hyper_requirements req ON req.id=w.goal_ref AND req.objective_id=w.objective_id
      LEFT JOIN history h ON h.item=w.id AND h.pos=1
      LEFT JOIN effects e ON e.item=w.id
"""
)


def observations(path: Path, *, immutable: bool, include_goals: bool = True) -> Observations:
    uri = path.as_uri() + ("?mode=ro&immutable=1" if immutable else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        meta = {
            r[0]: json.loads(r[1])
            for r in db.execute(
                "SELECT key, value_json FROM zeek_service_meta WHERE key IN (?,?,?)",
                ("event_epoch", "user_id", MODEL_SETTING),
            )
        }
        paused_workspaces = dict(
            db.execute(
                "SELECT w.id, w.created_at FROM zeek_service_meta m JOIN zeek_workspaces w "
                "ON w.id = substr(m.key, ?) WHERE m.key GLOB ? AND w.deleted_at IS NULL "
                "AND json_extract(m.value_json, '$.intake') = 'paused'",
                (len(INTAKE_PREFIX) + 1, INTAKE_PREFIX + "*"),
            )
        )
        goals = {row["id"]: GoalState(row) for row in db.execute(_GOALS)} if include_goals else {}
        unsettled_workspaces: set[str] = set()
        if goals:
            outputs = recorded_outputs(db)
            scopes = {
                row["id"]: row
                for row in db.execute(TASK_SCOPE + " WHERE g.input_revision=w.input_revision")
            }
            for row in db.execute(_ITEMS):
                if row["unfinished"] or row["unsettled"]:
                    unsettled_workspaces.add(row["workspace_id"])
                files = outputs.get(row["id"], {})
                identity = json.loads(row["root_identity"])
                scope = [
                    row[key]
                    for key in (
                        "id",
                        "created_at",
                        "objective_id",
                        "goal_ref",
                        "workspace_id",
                        "input_revision",
                        "settings_revision",
                        "control_epoch",
                    )
                ]
                item = HyperRestoreTaskFacts(
                    workspace_id=row["workspace_id"],
                    workspace_name=row["workspace_name"],
                    workspace_root=row["workspace_root"],
                    workspace_binding=workspace_binding(
                        row["workspace_root"], identity, row["location_epoch"]
                    ),
                    workspace_available=bool(row["available"]),
                    outcome=row["outcome"] or "",
                    intent=row["intent"],
                    management_state=row["management_state"],
                    dispatch_state=row["dispatch_state"],
                    closure=row["closure"],
                    input_revision=row["input_revision"],
                    scope_digest=content_digest(
                        [scope, json.loads(row["execution_settings"]), row["outcome"]]
                    ),
                    session_id=row["session_id"],
                    run_id=row["run_id"],
                    generation=row["generation"],
                    run_status=row["run_status"],
                    run_count=row["run_count"],
                    succeeded_operations=row["succeeded"],
                    unsettled_operations=row["unsettled"],
                    unsettled_operation_id=row["unresolved"],
                    published_files=len(files),
                    execution_recorded=bool(
                        row["dispatch_history"]
                        or row["session_id"]
                        or row["development_id"]
                        or row["run_count"]
                        or files
                        or row["completion_ref"]
                    ),
                )
                goals[row["objective_id"]].items[row["id"]] = item
                goals[row["objective_id"]].files[row["id"]] = files
                placement = scopes.get(row["id"])
                if placement is not None:
                    item.scope_digest = task_scope_digest(placement)
                    goal = goals[row["objective_id"]]
                    if placement["linked"] or placement["declaration"] != "array":
                        goal.linked.add(row["id"])
                    elif (
                        placement["mandate_status"] == "active"
                        and placement["state"] == "registered"
                        and placement["basis"]
                        not in ("native_task", "native_run", "existing_session")
                    ):
                        ceiling = placement["permission_ceiling"]
                        goal.independent[row["id"]] = narrower_permission(
                            ceiling,
                            json.loads(row["execution_settings"]).get("permission_level")
                            or ceiling,
                        )
        policy = CoordinationSettings.model_validate(meta.get(MODEL_SETTING, {}))
        return Observations(
            meta.get("user_id", ""),
            meta.get("event_epoch", ""),
            policy,
            goals,
            unsettled_workspaces,
            paused_workspaces,
        )


def task_reason(
    backup: HyperRestoreTaskFacts | None, previous: HyperRestoreTaskFacts | None
) -> ReviewReason:
    facts = [s for s in (backup, previous) if s is not None]
    if any(s.intent == "stopped" for s in facts):
        return "stopped"
    if any(s.unsettled_operations for s in facts):
        return "unknown_effects"
    if any(s.execution_recorded for s in facts):
        return "execution_recorded"
    if not backup or not previous:
        return "history_unavailable"
    if (
        not backup.workspace_available
        or not previous.workspace_available
        or previous.workspace_binding != backup.workspace_binding
    ):
        return "workspace_changed"
    if (
        previous.scope_digest != backup.scope_digest
        or previous.management_state != "managed"
        or previous.closure != "open"
        or backup.closure != "open"
        or not previous.outcome
    ):
        return "scope_changed"
    return "new_instruction_allowed"


@dataclass
class ComparedObjective:
    header: HyperRestoreReview
    items: list[HyperRestoreTaskReview]
    files: dict[str, list[HyperRestoreFile]]


@dataclass
class RestoreComparison:
    goals: list[ComparedObjective]
    disable_dispatch: bool
    later_workspace_pauses: dict[str, str] = field(default_factory=dict)
    disable_coordination: bool = False


def compare_restore(
    backup_db: Path, original_db: Path, restore_id: str, restored_at: datetime
) -> RestoreComparison:
    backup = observations(checked_file(backup_db), immutable=True)
    try:
        checked_file(original_db)
        wal = checked_file(original_db.with_name(original_db.name + "-wal"), exists=False)
        checked_file(original_db.with_name(original_db.name + "-shm"), exists=False)
        if wal.is_file() and wal.stat().st_size:
            # SQLite can create or update sidecars even for mode=ro. Inspect a private file set
            # only when committed WAL frames may contain work performed after the backup.
            with TemporaryDirectory(prefix="prior-state-", dir=backup_db.parent) as temporary:
                private = Path(temporary) / original_db.name
                shutil.copyfile(original_db, private)
                shutil.copyfile(wal, private.with_name(wal.name))
                original = observations(private, immutable=False, include_goals=bool(backup.goals))
        else:
            original = observations(original_db, immutable=True, include_goals=bool(backup.goals))
    except (OSError, ValueError, KeyError, TypeError, sqlite3.DatabaseError):
        original = None
    result = []
    policy_verified = bool(
        original
        and backup.owner
        and original.owner == backup.owner
        and backup.epoch
        and original.epoch == backup.epoch
        and original.policy == backup.policy
    )
    unsettled_spaces = backup.unsettled_workspaces.union(
        original.unsettled_workspaces if original else ()
    )
    for goal, saved in backup.goals.items():
        row = saved.row
        prior = (
            original.goals.get(goal)
            if original and backup.owner and original.owner == backup.owner
            else None
        )
        if prior and (row["client_request_id"], row["created_at"]) != (
            prior.row["client_request_id"],
            prior.row["created_at"],
        ):
            prior = None
        comparison: Comparison
        if original is None:
            comparison = "original_unavailable"
        elif (
            not backup.epoch
            or original.epoch != backup.epoch
            or not backup.owner
            or original.owner != backup.owner
        ):
            comparison = "different_lineage"
        elif not prior:
            comparison = "objective_unavailable"
        else:
            comparison = "matched"
        items = []
        outputs_by_task = {}
        previous_items = prior.items if prior and comparison == "matched" else {}
        scoped = (
            comparison == "matched"
            and prior is not None
            and policy_verified
            and backup.policy.can_dispatch
            and not row["review_required"]
            and not prior.row["review_required"]
            and row["intent"] == prior.row["intent"] == "active"
            and row["closure"] == prior.row["closure"] == "open"
            and all(
                row[k] == prior.row[k]
                for k in ("control_epoch", "input_revision", "requirements_revision", "last_input")
            )
        )
        for task in sorted(saved.items.keys() | previous_items.keys()):
            before, last = saved.items.get(task), previous_items.get(task)
            reason = task_reason(before, last)
            if comparison != "matched" and reason != "stopped":
                reason = "history_unavailable"
            elif (
                before
                and before.workspace_id in unsettled_spaces
                and reason in ("new_instruction_allowed", "execution_recorded")
            ):
                reason = "unknown_effects"
            ceiling = None
            if scoped and prior and before and last and reason == "new_instruction_allowed":
                if task in saved.linked or task in prior.linked:
                    reason = "dependency_review_required"
                elif (
                    before.intent == last.intent == "active"
                    and task in saved.independent
                    and saved.independent[task] == prior.independent.get(task)
                ):
                    ceiling = saved.independent[task]
            old = saved.files.get(task, {})
            recent = prior.files.get(task, {}) if prior and comparison == "matched" else {}
            outputs_by_task[task] = [
                HyperRestoreFile(
                    id="hfile_"
                    + content_digest([restore_id, goal, task, path]).removeprefix("sha256:"),
                    path=path,
                    backup=old.get(path),
                    last_known=recent.get(path),
                )
                for path in sorted(old.keys() | recent.keys())
            ]
            items.append(
                HyperRestoreTaskReview(
                    task_id=task,
                    backup=before,
                    last_known=last,
                    reason=reason,
                    file_count=len(outputs_by_task[task]),
                    permission_ceiling=ceiling,
                )
            )
        last_row = prior.row if prior else None
        reason = "new_instruction_allowed"
        if row["intent"] == "stopped" or last_row and last_row["intent"] == "stopped":
            reason = "stopped"
        elif comparison != "matched" or not last_row:
            reason = "history_unavailable"
        elif not policy_verified:
            reason = "scope_changed"
        elif any(s.reason == "unknown_effects" for s in items):
            reason = "unknown_effects"
        elif (
            row["execution_history"]
            or last_row["execution_history"]
            or any(s.reason == "execution_recorded" for s in items)
        ):
            reason = "execution_recorded"
        elif (
            row["review_required"]
            or last_row["review_required"]
            or row["file_history"]
            or last_row["file_history"]
        ):
            reason = "requires_reconciliation"
        elif (
            any(
                row[k] != last_row[k]
                for k in (
                    "input_revision",
                    "requirements_revision",
                    "last_input",
                    "control_epoch",
                    "version",
                )
            )
            or row["closure"] != "open"
            or last_row["closure"] != "open"
        ):
            reason = "scope_changed"
        elif any(
            s.reason not in ("new_instruction_allowed", "dependency_review_required") for s in items
        ):
            reason = "requires_reconciliation"
        header = HyperRestoreReview(
            objective_id=goal,
            restore_id=restore_id,
            restored_at=restored_at,
            database_epoch=backup.epoch,
            review_digest=None,
            comparison=comparison,
            eligibility=reason,
            backup_intent=row["intent"],
            last_known_intent=last_row["intent"] if last_row else None,
            backup_input_revision=row["last_input"],
            last_known_input_revision=last_row["last_input"]
            if last_row and comparison == "matched"
            else None,
            task_count=len(items),
        )
        result.append(ComparedObjective(header, items, outputs_by_task))
    later_pauses = {}
    if original and backup.owner and original.owner == backup.owner:
        later_pauses = {
            workspace: created
            for workspace, created in original.paused_workspaces.items()
            if workspace not in backup.paused_workspaces
        }
    same_owner = bool(original and backup.owner and original.owner == backup.owner)
    dispatch_verified = bool(
        original
        and same_owner
        and backup.epoch
        and original.epoch == backup.epoch
        and original.policy.model_dump(exclude={"enabled", "activation_epoch"})
        == backup.policy.model_dump(exclude={"enabled", "activation_epoch"})
    )
    return RestoreComparison(
        result,
        backup.policy.dispatch_enabled and not dispatch_verified,
        later_pauses,
        disable_coordination=bool(
            original and same_owner and not original.policy.enabled and backup.policy.enabled
        ),
    )
