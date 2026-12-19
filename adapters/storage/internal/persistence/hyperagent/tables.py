"""Durable coordinator records. Project artifacts and execution history remain in their owners."""

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    and_,
    func,
    literal_column,
)

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    resource_columns,
    workspace_aliases,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.context_tables import CONTEXT_TABLES
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import HANDOFF_TABLES
from zeekagent.adapters.storage.internal.persistence.hyperagent.purpose_tables import PROFILE_TABLES
from zeekagent.adapters.storage.internal.persistence.tables import metadata

objectives = Table(
    "zeek_hyper_objectives",
    metadata,
    Column("position", Integer, primary_key=True),
    Column("id", String, nullable=False, unique=True),
    Column("client_request_id", String, nullable=False, unique=True),
    Column("title", String, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("requirements_revision", Integer, nullable=False),
    Column("context_epoch", Integer, nullable=False, server_default="1"),
    Column("control_epoch", Integer, nullable=False, server_default="1"),
    Column("intent", String, nullable=False, server_default="active"),
    Column("closure", String, nullable=False, server_default="open"),
    Column("review_required", Boolean, nullable=False, server_default="0"),
    Column("version", Integer, nullable=False),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
    CheckConstraint("input_revision > 0 AND requirements_revision > 0 AND control_epoch > 0"),
    CheckConstraint("intent IN ('active','paused','stopped')"),
    sqlite_autoincrement=True,
)

conversations = Table(
    "zeek_hyper_conversations",
    metadata,
    Column("id", String, primary_key=True),
    Column("first_objective_id", String, ForeignKey(objectives.c.id), unique=True),
    Column("latest_objective_id", String, ForeignKey(objectives.c.id)),
    Column("objective_count", Integer, nullable=False),
    Column("title", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
    CheckConstraint(
        "(objective_count = 0 AND first_objective_id IS NULL AND latest_objective_id IS NULL) OR "
        "(objective_count > 0 AND first_objective_id IS NOT NULL "
        "AND latest_objective_id IS NOT NULL)"
    ),
)
Index("ix_hyper_conversations_recent", conversations.c.updated_at, conversations.c.id)
conversation_goals = Table(
    "zeek_hyper_conversation_objectives",
    metadata,
    Column("position", Integer, primary_key=True),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False, unique=True),
    Column("conversation_id", String, ForeignKey(conversations.c.id), nullable=False),
    Column("creation_mode", String, nullable=False),
    CheckConstraint("creation_mode IN ('automatic','new','existing')"),
)
Index(
    "ix_hyper_conversation_goals",
    conversation_goals.c.conversation_id,
    conversation_goals.c.position,
)
conversation_turns = Table(
    "zeek_hyper_conversation_turns",
    metadata,
    Column("position", Integer, primary_key=True),
    Column("id", String, nullable=False, unique=True),
    Column("conversation_id", String, ForeignKey(conversations.c.id), nullable=False),
    Column("request_key", String, nullable=False, unique=True),
    Column("request_digest", String, nullable=False),
    Column("body", JSON, nullable=False),
    Column("scope_goal", String, ForeignKey(objectives.c.id)),
    Column("objective_id", String, ForeignKey(objectives.c.id)),
    Column("input_id", String, ForeignKey("zeek_hyper_inputs.id"), unique=True),
    Column("scope_version", Integer),
    Column("context_epoch", Integer),
    Column("activation_epoch", Integer, nullable=False),
    Column("binding", JSON(none_as_null=True)),
    Column("reply_routes", JSON(none_as_null=True)),
    Column("job_id", String, unique=True),
    Column("status", String, nullable=False),
    Column("reply", Text),
    Column("model_ref", String),
    Column("reason", String),
    Column("proposal", JSON(none_as_null=True)),
    Column("created_at", String, nullable=False),
    Column("responded_at", String),
    CheckConstraint("status IN ('pending','reply','clarify','delegated','failed')"),
)
Index("ix_hyper_chat_history", conversation_turns.c.conversation_id, conversation_turns.c.position)
CONVERSATION_TABLES = (conversations, conversation_goals, conversation_turns)

work_items = Table(
    "zeek_hyper_work_items",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column("session_id", String, ForeignKey("zeek_sessions.id")),
    Column("development_id", String, ForeignKey("zeek_developments.id")),
    Column("goal_ref", String, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("execution_settings", JSON, nullable=False),
    Column("settings_revision", Integer, nullable=False),
    Column("priority", Integer, nullable=False),
    Column("ready_since", String),
    Column("dispatch_state", String, nullable=False),
    Column("intent", String, nullable=False),
    Column("management_state", String, nullable=False),
    Column("control_epoch", Integer, nullable=False),
    Column("closure", String, nullable=False),
    Column("completion_ref", String),
    UniqueConstraint("objective_id", "id"),
)
Index(
    "ix_hyper_items_ready",
    work_items.c.dispatch_state,
    work_items.c.priority,
    work_items.c.ready_since,
    work_items.c.id,
)
ready_for_dispatch = and_(
    work_items.c.dispatch_state == "ready",
    work_items.c.session_id.is_(None),
    work_items.c.intent == "active",
    work_items.c.management_state == "managed",
    work_items.c.closure == "open",
)
# A bounded head start lets a later urgent request overtake nearby work while an older
# ordinary request still has a finite place. Actual readiness and authorization stay separate.
dispatch_rank_sql = (
    "coalesce(cast(round((julianday(ready_since) - 2440587.5) * 86400000) as integer), 0) "
    "- case when priority > 0 then 60000 else 0 end"
)
dispatch_group_index = Index(
    "ix_hyper_dispatch_group_rank",
    work_items.c.objective_id,
    work_items.c.workspace_id,
    literal_column(dispatch_rank_sql),
    work_items.c.ready_since,
    work_items.c.id,
    sqlite_where=ready_for_dispatch,
)
execution_scope_index = Index(
    "ix_hyper_items_execution_scope",
    work_items.c.session_id,
    work_items.c.development_id,
    sqlite_where=work_items.c.session_id.is_not(None),
)
bound_objectives = Index(
    "ix_hyper_items_bound_objective_session",
    work_items.c.objective_id,
    work_items.c.session_id,
    sqlite_where=work_items.c.session_id.is_not(None),
)
Index(
    "ix_hyper_items_objective",
    work_items.c.objective_id,
    work_items.c.workspace_id,
    work_items.c.id,
)

inputs = Table(
    "zeek_hyper_inputs",
    metadata,
    Column("id", String, primary_key=True),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("work_item_id", String),
    Column("parent_input_id", String),
    Column("client_request_id", String, nullable=False),
    Column("request_epoch", String, nullable=False),
    Column("accepted_version", Integer, nullable=False),
    Column("alias_cutoff", Integer, nullable=False, server_default="0"),
    Column("profile_edit", JSON(none_as_null=True)),
    Column("input_revision", Integer, nullable=False),
    Column("issuer_kind", String, nullable=False),
    Column("issuer_ref", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("content_digest", String, nullable=False),
    Column("execution_settings", JSON),
    Column("mandate_revision", Integer),
    Column("control_epoch", Integer, nullable=False),
    Column("run_input_id", String),
    Column("delivery_state", String, nullable=False),
    Column("consumed_at", String),
    Column("created_at", String, nullable=False),
    UniqueConstraint("objective_id", "id"),
    UniqueConstraint("objective_id", "client_request_id"),
    ForeignKeyConstraint(
        ["objective_id", "work_item_id"], [work_items.c.objective_id, work_items.c.id]
    ),
    ForeignKeyConstraint(
        ["objective_id", "parent_input_id"],
        ["zeek_hyper_inputs.objective_id", "zeek_hyper_inputs.id"],
    ),
    CheckConstraint("issuer_kind IN ('user','coordinator')"),
    CheckConstraint(
        "issuer_kind != 'coordinator' OR (parent_input_id IS NOT NULL AND work_item_id IS NOT NULL "
        "AND mandate_revision IS NOT NULL)"
    ),
)
input_recipients = Index(
    "ix_hyper_input_recipients",
    inputs.c.objective_id,
    inputs.c.parent_input_id,
    sqlite_where=inputs.c.parent_input_id.is_not(None),
)
input_verification_strategy = func.json_extract(
    inputs.c.execution_settings, literal_column("'$.verification_strategy'")
)
input_strategy_history = Index(
    "ix_hyper_input_strategy_epoch",
    inputs.c.objective_id,
    inputs.c.request_epoch,
    inputs.c.input_revision,
    sqlite_where=input_verification_strategy.is_not(None),
)
Index(
    "uq_hyper_user_input_revision",
    inputs.c.objective_id,
    inputs.c.input_revision,
    unique=True,
    sqlite_where=inputs.c.issuer_kind == "user",
)

requirements = Table(
    "zeek_hyper_requirements",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("source_input_id", String, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("expected_outcome", Text),
    Column("required", Boolean, nullable=False),
    Column("owner_item_id", String),
    Column("participant_refs", JSON, nullable=False),
    Column("evidence_refs", JSON, nullable=False),
    Column("evidence_manifest_ref", String),
    ForeignKeyConstraint(["objective_id", "source_input_id"], [inputs.c.objective_id, inputs.c.id]),
    ForeignKeyConstraint(
        ["objective_id", "owner_item_id"], [work_items.c.objective_id, work_items.c.id]
    ),
)
Index(
    "ix_hyper_requirement_owner",
    requirements.c.objective_id,
    requirements.c.required,
    requirements.c.owner_item_id,
)
requirement_scope_index = Index(
    "uq_hyper_requirement_scope", requirements.c.objective_id, requirements.c.id, unique=True
)

mandates = Table(
    "zeek_hyper_mandates",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("work_item_id", String),
    Column("issuer_ref", String, nullable=False),
    Column("scope_refs", JSON, nullable=False),
    Column("allowed_model_routes", JSON, nullable=False),
    Column("permission_ceiling", String, nullable=False),
    Column("verification_strategy", String, nullable=False),
    Column("revocation_epoch", Integer, nullable=False),
    Column("status", String, nullable=False),
    ForeignKeyConstraint(
        ["objective_id", "work_item_id"], [work_items.c.objective_id, work_items.c.id]
    ),
)

assignments = Table(
    "zeek_hyper_assignments",
    metadata,
    *resource_columns(),
    Column("work_item_id", String, ForeignKey(work_items.c.id), nullable=False),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("generation", Integer, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("settings_revision", Integer, nullable=False),
    Column("config_digest", String, nullable=False),
    Column("run_limit_ref", String, nullable=False),
    Column("mandate_revision", Integer, nullable=False),
    Column("control_epoch", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("dispatch_key", String, unique=True, nullable=False),
    UniqueConstraint("run_id", "generation"),
)
Index(
    "uq_hyper_active_assignment",
    assignments.c.work_item_id,
    unique=True,
    sqlite_where=assignments.c.status == "active",
)
assignment_history = Index("ix_hyper_assignment_history", assignments.c.work_item_id)

dependencies = Table(
    "zeek_hyper_dependencies",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("upstream_id", String, nullable=False),
    Column("downstream_id", String, nullable=False),
    Column("required_result", String, nullable=False),
    Column("result_ref", String),
    Column("status", String, nullable=False),
    ForeignKeyConstraint(
        ["objective_id", "upstream_id"], [work_items.c.objective_id, work_items.c.id]
    ),
    ForeignKeyConstraint(
        ["objective_id", "downstream_id"], [work_items.c.objective_id, work_items.c.id]
    ),
    UniqueConstraint("upstream_id", "downstream_id", "required_result"),
    UniqueConstraint("id", "upstream_id", "downstream_id"),
    CheckConstraint("upstream_id != downstream_id"),
)
Index("ix_hyper_dependency_consumer", dependencies.c.downstream_id, dependencies.c.status)
pending_producers_index = Index(
    "ix_hyper_dependency_producers",
    dependencies.c.objective_id,
    dependencies.c.status,
    dependencies.c.upstream_id,
    dependencies.c.downstream_id,
)

handoffs = Table(
    "zeek_hyper_handoffs",
    metadata,
    *resource_columns(),
    Column("dependency_id", String, nullable=False),
    Column("producer_item_id", String, nullable=False),
    Column("recipient_item_id", String, nullable=False),
    Column("artifact_ref", String, nullable=False),
    Column("artifact_digest", String, nullable=False),
    Column("purpose", String, nullable=False),
    Column("permitted_use", JSON, nullable=False),
    Column("mandate_revision", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("consumption_receipt_ref", String),
    ForeignKeyConstraint(
        ["dependency_id", "producer_item_id", "recipient_item_id"],
        [dependencies.c.id, dependencies.c.upstream_id, dependencies.c.downstream_id],
    ),
)
Index(
    "uq_hyper_handoff_grant",
    handoffs.c.dependency_id,
    handoffs.c.recipient_item_id,
    handoffs.c.artifact_digest,
    handoffs.c.purpose,
    unique=True,
    sqlite_where=handoffs.c.status == "active",
)
Index("ix_hyper_handoff_source", handoffs.c.artifact_ref, handoffs.c.artifact_digest)
superseded_handoffs = Index(
    "ix_hyper_superseded_handoffs",
    handoffs.c.id,
    sqlite_where=handoffs.c.status == "superseded",
)

transitions = Table(
    "zeek_hyper_transitions",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("scope_kind", String, nullable=False),
    Column("scope_id", String, nullable=False),
    Column("cause_ref", String, nullable=False),
    Column("expected_version", Integer, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("database_epoch", String, nullable=False),
    Column("action", String, nullable=False),
    Column("reason", String),
    Column("job_id", String, ForeignKey("zeek_jobs.id")),
    Column("status", String, nullable=False),
    Column("coordinator_binding_snapshot", JSON),
    Column("lease_token", String),
    UniqueConstraint("scope_kind", "scope_id", "cause_ref", "action", "input_revision"),
)
Index("ix_hyper_transition_ready", transitions.c.status, transitions.c.created_at, transitions.c.id)
accepted_dispatch = and_(transitions.c.action == "dispatch", transitions.c.status == "accepted")
dispatch_turn_indexes = (
    Index(
        "ix_hyper_last_dispatch",
        transitions.c.updated_at.desc(),
        transitions.c.id.desc(),
        transitions.c.objective_id,
        sqlite_where=accepted_dispatch,
    ),
    Index(
        "ix_hyper_last_objective_dispatch",
        transitions.c.objective_id,
        transitions.c.updated_at.desc(),
        transitions.c.id.desc(),
        transitions.c.scope_id,
        sqlite_where=accepted_dispatch,
    ),
)
source_work = Index(
    "ix_hyper_transition_action",
    transitions.c.action,
    transitions.c.status,
    transitions.c.created_at,
    transitions.c.id,
)
source_progress = Index(
    "ix_hyper_transition_cause",
    transitions.c.action,
    transitions.c.cause_ref,
    transitions.c.scope_id,
)
Index(
    "ix_hyper_transition_control",
    transitions.c.objective_id,
    transitions.c.status,
    transitions.c.reason,
)

event_cursors = Table(
    "zeek_hyper_event_cursors",
    metadata,
    Column("consumer_id", String, primary_key=True),
    Column("scope_ref", String, primary_key=True),
    Column("event_epoch", String, nullable=False),
    Column("event_cursor", String, nullable=False),
    Column("version", Integer, nullable=False),
)
inbox = Table(
    "zeek_hyper_inbox",
    metadata,
    Column("event_epoch", String, primary_key=True),
    Column("event_id", String, primary_key=True),
    Column("semantic_key", String, nullable=False),
    Column("source_ref", String, nullable=False),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("work_item_id", String),
    Column("generation", Integer),
    Column("source_version", Integer, nullable=False),
    Column("priority", Integer, nullable=False),
    Column("status", String, nullable=False),
    ForeignKeyConstraint(
        ["objective_id", "work_item_id"], [work_items.c.objective_id, work_items.c.id]
    ),
    UniqueConstraint("event_epoch", "objective_id", "semantic_key", "source_version"),
)
Index("ix_hyper_inbox_pending", inbox.c.status, inbox.c.priority, inbox.c.event_id)
notifications = Table(
    "zeek_hyper_notifications",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("purpose", String, nullable=False),
    Column("subject_kind", String, nullable=False),
    Column("subject_id", String, nullable=False),
    Column("priority", Integer, nullable=False),
    Column("source_refs", JSON, nullable=False),
    Column("batch_key", String, nullable=False),
    Column("first_received_at", String, nullable=False),
    Column("due_at", String, nullable=False),
    Column("max_due_at", String, nullable=False),
    Column("semantic_revision", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("read_revision", Integer, nullable=False, server_default="0"),
    UniqueConstraint("objective_id", "purpose", "subject_kind", "subject_id", "batch_key"),
)
Index("ix_hyper_notification_due", notifications.c.status, notifications.c.due_at)
_n = notifications.c
notification_indexes = (
    Index("ix_hyper_notice_page", _n.created_at, _n.id, sqlite_where=_n.status == "published"),
    Index(
        "ix_hyper_notice_subject", _n.purpose, _n.subject_id, sqlite_where=_n.status == "published"
    ),
    Index(
        "ix_hyper_goal_notice_page",
        _n.objective_id,
        _n.created_at,
        _n.id,
        sqlite_where=_n.status == "published",
    ),
    Index(
        "ix_hyper_notice_unread",
        _n.status,
        _n.objective_id,
        _n.read_revision,
        _n.semantic_revision,
        sqlite_where=(_n.status == "published") & (_n.read_revision < _n.semantic_revision),
    ),
    Index(
        "ix_hyper_notice_members",
        _n.batch_key,
        _n.status,
        _n.id,
        sqlite_where=_n.purpose == "stage_result",
    ),
)

target_resolutions = Table(
    "zeek_hyper_target_resolutions",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("source_input_id", String, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("proposal_index", Integer, nullable=False),
    Column("outcome", Text, nullable=False),
    Column("workspace_reference", Text),
    Column("state", String, nullable=False),
    Column("candidates", JSON, nullable=False),
    Column("workspace", JSON),
    Column("basis", String),
    Column("work_item_id", String),
    Column("answer_text", Text),
    ForeignKeyConstraint(["objective_id", "source_input_id"], [inputs.c.objective_id, inputs.c.id]),
    ForeignKeyConstraint(
        ["objective_id", "work_item_id"], [work_items.c.objective_id, work_items.c.id]
    ),
    UniqueConstraint("objective_id", "input_revision", "proposal_index"),
    CheckConstraint("state IN ('needs_reference','needs_choice','registered')"),
    CheckConstraint("(state = 'registered') = (work_item_id IS NOT NULL)"),
    CheckConstraint("input_revision > 0 AND proposal_index >= 0"),
)
Index(
    "ix_hyper_target_work_item",
    target_resolutions.c.objective_id,
    target_resolutions.c.work_item_id,
)
pending_workspace_choices = Index(
    "ix_hyper_pending_workspace_choice",
    target_resolutions.c.objective_id,
    target_resolutions.c.input_revision,
    sqlite_where=target_resolutions.c.state != "registered",
)

plan_outcomes = Table(
    "zeek_hyper_plan_outcomes",
    metadata,
    Column("objective_id", String, primary_key=True),
    Column("input_revision", Integer, primary_key=True),
    Column("proposal_index", Integer, primary_key=True),
    Column("requirement_id", String, nullable=False),
    ForeignKeyConstraint(
        ["objective_id", "input_revision", "proposal_index"],
        [
            target_resolutions.c.objective_id,
            target_resolutions.c.input_revision,
            target_resolutions.c.proposal_index,
        ],
    ),
    ForeignKeyConstraint(
        ["objective_id", "requirement_id"], [requirements.c.objective_id, requirements.c.id]
    ),
    UniqueConstraint("objective_id", "input_revision", "requirement_id"),
)
plan_edges = Table(
    "zeek_hyper_plan_edges",
    metadata,
    Column("id", String, primary_key=True),
    Column("objective_id", String, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("upstream_index", Integer, nullable=False),
    Column("downstream_index", Integer, nullable=False),
    Column("required_result", Text, nullable=False),
    Column("dependency_id", String, ForeignKey(dependencies.c.id)),
    ForeignKeyConstraint(
        ["objective_id", "input_revision", "upstream_index"],
        [
            plan_outcomes.c.objective_id,
            plan_outcomes.c.input_revision,
            plan_outcomes.c.proposal_index,
        ],
    ),
    ForeignKeyConstraint(
        ["objective_id", "input_revision", "downstream_index"],
        [
            plan_outcomes.c.objective_id,
            plan_outcomes.c.input_revision,
            plan_outcomes.c.proposal_index,
        ],
    ),
    UniqueConstraint(
        "objective_id", "input_revision", "upstream_index", "downstream_index", "required_result"
    ),
    CheckConstraint("upstream_index != downstream_index"),
)
Index(
    "ix_hyper_plan_edges_consumer",
    plan_edges.c.objective_id,
    plan_edges.c.input_revision,
    plan_edges.c.downstream_index,
    plan_edges.c.id,
)
work_item_workspace_page = Index(
    "ix_hyper_items_workspace_page", work_items.c.workspace_id, work_items.c.id
)
objective_state_page = Index(
    "ix_hyper_items_objective_state_page",
    work_items.c.objective_id,
    work_items.c.dispatch_state,
    work_items.c.id,
)
workspace_state_page = Index(
    "ix_hyper_items_workspace_state_page",
    work_items.c.workspace_id,
    work_items.c.dispatch_state,
    work_items.c.id,
)

INITIAL_COORDINATION_TABLES = (
    objectives,
    work_items,
    inputs,
    requirements,
    mandates,
    assignments,
    dependencies,
    handoffs,
    transitions,
    event_cursors,
    inbox,
    notifications,
)
PLAN_TABLES = (plan_outcomes, plan_edges)
source_spans = Table(
    "zeek_hyper_source_spans",
    metadata,
    Column("objective_id", String, nullable=False),
    Column("source_input_id", String, primary_key=True),
    Column("source_revision", Integer, nullable=False),
    Column("start_offset", Integer, primary_key=True),
    Column("end_offset", Integer, nullable=False),
    Column("plan_revision", Integer),
    Column("owner_index", Integer),
    Column("participant_indices", JSON, nullable=False),
    Column("joint_required", Boolean, nullable=False),
    Column("evidence", JSON(none_as_null=True)),
    ForeignKeyConstraint(["objective_id", "source_input_id"], [inputs.c.objective_id, inputs.c.id]),
    ForeignKeyConstraint(
        ["objective_id", "plan_revision", "owner_index"],
        [
            target_resolutions.c.objective_id,
            target_resolutions.c.input_revision,
            target_resolutions.c.proposal_index,
        ],
    ),
    CheckConstraint("end_offset > start_offset AND start_offset >= 0 AND source_revision > 0"),
    UniqueConstraint("objective_id", "source_revision", "start_offset"),
)
Index(
    "ix_hyper_source_verifier",
    source_spans.c.objective_id,
    source_spans.c.plan_revision,
    source_spans.c.owner_index,
)
setting_changes = Table(
    "zeek_hyper_setting_changes",
    metadata,
    Column("id", String, primary_key=True),
    Column("work_item_id", String, ForeignKey(work_items.c.id), nullable=False),
    Column("settings_revision", Integer, nullable=False),
    Column("decision", JSON, nullable=False),
    Column("created_at", String, nullable=False),
    UniqueConstraint("work_item_id", "settings_revision"),
)
inquiries = Table(
    "zeek_hyper_inquiries",
    metadata,
    Column("id", String, primary_key=True),
    Column("input_id", String, unique=True),
    Column("objective_id", String, ForeignKey(objectives.c.id), nullable=False),
    Column("kind", String, nullable=False),
    Column("snapshot", JSON, nullable=False),
    Column("status", String, nullable=False),
    Column("reason", String),
    Column("job_id", String, ForeignKey("zeek_jobs.id")),
    Column("model_snapshot", JSON(none_as_null=True)),
    Column("source_manifest", JSON(none_as_null=True)),
    Column("processed_routes", JSON(none_as_null=True)),
    Column("analysis", JSON(none_as_null=True)),
    ForeignKeyConstraint(["objective_id", "input_id"], [inputs.c.objective_id, inputs.c.id]),
)
workspace_reports = Table(
    "zeek_hyper_workspace_reports",
    metadata,
    *resource_columns(),
    Column("objective_id", String, nullable=False),
    Column("work_item_id", String, nullable=False),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("generation", Integer, nullable=False),
    Column("invocation_id", String, nullable=False),
    Column("logical_key", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("summary", Text, nullable=False),
    Column("content_digest", String, nullable=False),
    Column("allowed_model_routes", JSON, nullable=False),
    Column("review_id", String, ForeignKey(inquiries.c.id)),
    ForeignKeyConstraint(
        ["objective_id", "work_item_id"], [work_items.c.objective_id, work_items.c.id]
    ),
    UniqueConstraint("run_id", "generation", "invocation_id", "logical_key"),
)
Index(
    "ix_hyper_reports_by_task",
    workspace_reports.c.work_item_id,
    workspace_reports.c.created_at,
    workspace_reports.c.id,
)
Index(
    "ix_hyper_reports_by_goal",
    workspace_reports.c.objective_id,
    workspace_reports.c.created_at,
    workspace_reports.c.id,
)
Index("ix_hyper_report_review", workspace_reports.c.review_id)
goal_progress_date = Index(
    "ix_hyper_goal_progress_date",
    workspace_reports.c.objective_id,
    workspace_reports.c.created_at,
    workspace_reports.c.id,
    sqlite_where=workspace_reports.c.kind == "progress",
)
directory_activity_indexes = (
    Index(
        "ix_hyper_directory_result_date",
        workspace_reports.c.created_at,
        sqlite_where=workspace_reports.c.kind == "result",
    ),
    Index(
        "ix_hyper_directory_delivery_date",
        notifications.c.first_received_at,
        sqlite_where=notifications.c.purpose == "stage_result",
    ),
)
Index("ix_hyper_inquiry_jobs", inquiries.c.objective_id, inquiries.c.status, inquiries.c.job_id)
REPORT_TABLES = (inquiries, workspace_reports)
run_grants = Table(
    "zeek_hyper_run_grants",
    metadata,
    Column("run_id", String, ForeignKey("zeek_runs.id", ondelete="CASCADE"), primary_key=True),
    Column("session_id", String, nullable=False),
    Column("development_id", String, nullable=False),
    Column("config_digest", String, nullable=False),
    Column("source_generation", Integer, nullable=False),
    Column("source_checkpoint", JSON(none_as_null=True)),
    Column("issued_limit", JSON, nullable=False),
    CheckConstraint("source_generation > 0"),
)
COORDINATION_TABLES = (
    *INITIAL_COORDINATION_TABLES,
    target_resolutions,
    *PLAN_TABLES,
    *HANDOFF_TABLES,
    source_spans,
    setting_changes,
    *REPORT_TABLES,
    workspace_aliases,
    *PROFILE_TABLES,
    run_grants,
    *CONTEXT_TABLES,
    *CONVERSATION_TABLES,
)
