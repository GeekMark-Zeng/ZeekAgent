-- Coordination has its own opt-in. All execution still uses the global
-- session, run, approval and evidence records behind the same writer.
CREATE TABLE zeek_hyper_config(
    id INTEGER PRIMARY KEY CHECK(id=1),
    version INTEGER NOT NULL CHECK(version>0),
    enabled INTEGER NOT NULL CHECK(enabled IN(0,1)),
    dispatch_enabled INTEGER NOT NULL CHECK(dispatch_enabled IN(0,1)),
    ceiling INTEGER NOT NULL CHECK(ceiling>0),
    model_ref TEXT,
    preferences TEXT NOT NULL CHECK(json_type(preferences)='object')
) STRICT;
INSERT INTO zeek_hyper_config VALUES(1,1,0,0,5,NULL,'{"version":1,"progress_in_conversation":true,"stage_badge":true}');

CREATE TABLE zeek_hyper_intake(
    workspace_id TEXT PRIMARY KEY REFERENCES zeek_workspaces(id),
    version INTEGER NOT NULL CHECK(version>0),
    intake TEXT NOT NULL CHECK(intake IN ('inherit','paused'))
) STRICT;

CREATE TABLE zeek_hyper_conversations(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    topic TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0)
) STRICT;
CREATE INDEX ix_native_conversation_recent ON zeek_hyper_conversations(updated_at DESC,id) WHERE deleted_at IS NULL;

CREATE TABLE zeek_hyper_objectives(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    conversation_id TEXT NOT NULL REFERENCES zeek_hyper_conversations(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version>0),
    title TEXT NOT NULL,
    intent TEXT NOT NULL CHECK(intent IN ('active','paused','stopped')),
    closure TEXT NOT NULL CHECK(closure IN ('open','completed')),
    control_epoch INTEGER NOT NULL CHECK(control_epoch>0),
    context_epoch INTEGER NOT NULL CHECK(context_epoch>=0),
    input_revision INTEGER NOT NULL CHECK(input_revision>=0),
    requirements_revision INTEGER NOT NULL CHECK(requirements_revision>=0),
    review_required INTEGER NOT NULL DEFAULT 0 CHECK(review_required IN(0,1)),
    restore_id TEXT,
    summary_json TEXT CHECK(json_valid(summary_json))
) STRICT;
CREATE INDEX ix_ho_conversation ON zeek_hyper_objectives(conversation_id,updated_at DESC,ordinal DESC);

CREATE TABLE zeek_hyper_turns(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    conversation_id TEXT NOT NULL REFERENCES zeek_hyper_conversations(id),
    objective_id TEXT REFERENCES zeek_hyper_objectives(id),
    job_id TEXT REFERENCES zeek_jobs(id),
    status TEXT NOT NULL CHECK(status IN('pending','reply','clarify','delegated','failed')),
    requested_at TEXT NOT NULL,
    responded_at TEXT,
    request_json TEXT NOT NULL CHECK(json_type(request_json)='object'),
    response_json TEXT CHECK(json_type(response_json)='object'),
    revision INTEGER NOT NULL CHECK(revision>0)
) STRICT;
CREATE INDEX ix_ht_conversation ON zeek_hyper_turns(conversation_id,ordinal DESC);
CREATE UNIQUE INDEX ix_ht_pending ON zeek_hyper_turns(conversation_id) WHERE status='pending';

CREATE TABLE zeek_hyper_activity(
    ordinal INTEGER PRIMARY KEY,
    token TEXT NOT NULL UNIQUE,
    conversation_id TEXT NOT NULL REFERENCES zeek_hyper_conversations(id),
    objective_id TEXT REFERENCES zeek_hyper_objectives(id),
    message_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    changed_at TEXT NOT NULL,
    seen INTEGER NOT NULL DEFAULT 0 CHECK(seen IN(0,1)),
    UNIQUE(conversation_id,message_id,revision)
) STRICT;
CREATE INDEX ix_ha_unread ON zeek_hyper_activity(conversation_id,objective_id,ordinal) WHERE seen=0;

CREATE TABLE zeek_hyper_inputs(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    input_revision INTEGER NOT NULL CHECK(input_revision>0),
    issuer_kind TEXT NOT NULL CHECK(issuer_kind IN ('user','coordinator')),
    text TEXT NOT NULL,
    request_json TEXT NOT NULL CHECK(json_type(request_json)='object'),
    created_at TEXT NOT NULL,
    planning_json TEXT CHECK(json_type(planning_json)='object'),
    delivery_json TEXT NOT NULL CHECK(json_type(delivery_json)='object'),
    UNIQUE(objective_id,input_revision)
) STRICT;

CREATE TABLE zeek_hyper_work_items(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id),
    source_input_id TEXT NOT NULL REFERENCES zeek_hyper_inputs(id),
    input_revision INTEGER NOT NULL,
    proposal_index INTEGER NOT NULL CHECK(proposal_index>=0),
    version INTEGER NOT NULL CHECK(version>0),
    state TEXT NOT NULL,
    management_state TEXT NOT NULL CHECK(management_state IN('managed','detached','source_retired')),
    intent TEXT NOT NULL CHECK(intent IN('active','paused','stopped')),
    priority TEXT NOT NULL CHECK(priority IN('normal','urgent')),
    created_at TEXT NOT NULL,
    ready_since TEXT,
    session_id TEXT REFERENCES zeek_sessions(id),
    development_id TEXT,
    run_id TEXT,
    detail_json TEXT NOT NULL CHECK(json_type(detail_json)='object'),
    UNIQUE(source_input_id,proposal_index)
) STRICT;
CREATE INDEX ix_hw_dispatch ON zeek_hyper_work_items(state,priority,ordinal) WHERE management_state='managed';
CREATE INDEX ix_hw_goal ON zeek_hyper_work_items(objective_id,input_revision,ordinal);
CREATE INDEX ix_hw_workspace ON zeek_hyper_work_items(workspace_id,ordinal);
CREATE UNIQUE INDEX ix_hw_run ON zeek_hyper_work_items(run_id) WHERE run_id IS NOT NULL;
CREATE UNIQUE INDEX ix_hw_session ON zeek_hyper_work_items(session_id)
    WHERE management_state='managed' AND session_id IS NOT NULL;

CREATE TABLE zeek_hyper_requirements(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    input_revision INTEGER NOT NULL,
    source_input_id TEXT NOT NULL REFERENCES zeek_hyper_inputs(id),
    start INTEGER NOT NULL CHECK(start>=0),
    end INTEGER NOT NULL CHECK(end>start),
    required INTEGER NOT NULL CHECK(required IN(0,1)),
    state TEXT NOT NULL,
    owner_task_id TEXT REFERENCES zeek_hyper_work_items(id),
    detail_json TEXT NOT NULL CHECK(json_type(detail_json)='object'),
    UNIQUE(source_input_id,start,end)
) STRICT;
CREATE INDEX ix_hr_goal ON zeek_hyper_requirements(objective_id,input_revision,ordinal);
CREATE INDEX ix_hr_owner ON zeek_hyper_requirements(owner_task_id,state);

CREATE TABLE zeek_hyper_targets(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    input_id TEXT NOT NULL REFERENCES zeek_hyper_inputs(id),
    proposal_index INTEGER NOT NULL,
    work_item_id TEXT REFERENCES zeek_hyper_work_items(id),
    detail_json TEXT NOT NULL CHECK(json_type(detail_json)='object'),
    UNIQUE(input_id,proposal_index)
) STRICT;
CREATE INDEX ix_htar_goal ON zeek_hyper_targets(objective_id,ordinal);

CREATE TABLE zeek_hyper_dependencies(
    id TEXT PRIMARY KEY,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    upstream TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    downstream TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    required_result TEXT NOT NULL,
    evidence_json TEXT CHECK(json_valid(evidence_json)),
    UNIQUE(upstream,downstream,required_result),
    CHECK(upstream<>downstream)
) STRICT;
CREATE INDEX ix_hd_consumer ON zeek_hyper_dependencies(downstream);

CREATE TABLE zeek_hyper_instructions(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    work_item_id TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    input_id TEXT NOT NULL REFERENCES zeek_hyper_inputs(id),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    run_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    message_version INTEGER NOT NULL,
    message_digest TEXT NOT NULL,
    mandate_json TEXT NOT NULL CHECK(json_type(mandate_json)='object'),
    created_at TEXT NOT NULL,
    UNIQUE(work_item_id,input_id,run_id),
    UNIQUE(session_id,message_id)
) STRICT;
CREATE INDEX ix_hi_run ON zeek_hyper_instructions(run_id,ordinal);

-- Local continuations retain the signed instruction and ceiling after
-- detachment without modifying the coordinator's original execution.
CREATE TABLE zeek_detached_executions(
    run_id TEXT PRIMARY KEY REFERENCES zeek_runs(id),
    task_id TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    source_run_id TEXT NOT NULL REFERENCES zeek_runs(id)
) STRICT;

CREATE TABLE zeek_hyper_workspace_reports(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    work_item_id TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    run_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK(generation>0),
    kind TEXT NOT NULL CHECK(kind IN('progress','result','needs_decision','delivery')),
    summary TEXT NOT NULL,
    detail_json TEXT NOT NULL CHECK(json_type(detail_json)='object'),
    logical_key TEXT NOT NULL,
    UNIQUE(run_id,generation,logical_key)
) STRICT;
CREATE INDEX ix_hrep_task ON zeek_hyper_workspace_reports(work_item_id,ordinal DESC);

CREATE TABLE zeek_hyper_local_checks(
    requirement_id TEXT NOT NULL REFERENCES zeek_hyper_requirements(id),
    work_item_id TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    run_id TEXT NOT NULL,
    receipt TEXT NOT NULL CHECK(json_type(receipt)='object'),
    PRIMARY KEY(requirement_id,work_item_id)
) STRICT;

CREATE TABLE zeek_hyper_deliveries(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    input_revision INTEGER NOT NULL,
    requirements_revision INTEGER NOT NULL,
    notice_json TEXT NOT NULL CHECK(json_type(notice_json)='object'),
    results_json TEXT NOT NULL CHECK(json_type(results_json)='array'),
    UNIQUE(objective_id,input_revision,requirements_revision)
) STRICT;

CREATE TABLE zeek_hyper_notifications(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    purpose TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    state TEXT NOT NULL,
    semantic_revision INTEGER NOT NULL CHECK(semantic_revision>0),
    read_revision INTEGER NOT NULL DEFAULT 0 CHECK(read_revision>=0 AND read_revision<=semantic_revision),
    published_at TEXT NOT NULL,
    sources_json TEXT NOT NULL CHECK(json_type(sources_json)='array'),
    extras_json TEXT NOT NULL CHECK(json_type(extras_json)='object'),
    publication TEXT NOT NULL DEFAULT '',
    UNIQUE(objective_id,purpose,subject_id,publication)
) STRICT;
CREATE INDEX ix_hn_goal ON zeek_hyper_notifications(objective_id,ordinal DESC);

CREATE TABLE zeek_hyper_context_resets(
    objective_id TEXT PRIMARY KEY REFERENCES zeek_hyper_objectives(id),
    first_input INTEGER NOT NULL,
    first_turn INTEGER NOT NULL
) STRICT;

CREATE TABLE zeek_hyper_receipts(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    job_id TEXT REFERENCES zeek_jobs(id),
    context_epoch INTEGER NOT NULL,
    input_revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    details_json TEXT NOT NULL CHECK(json_type(details_json)='object'),
    UNIQUE(job_id)
) STRICT;
CREATE INDEX ix_hcontext_owner ON zeek_hyper_receipts(objective_id,ordinal DESC);
