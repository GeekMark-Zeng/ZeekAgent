-- Durable queue predicates, per-owner journals and the projections needed
-- to resume the original execution. No worker or adapter stores a second
-- authoritative copy of the execution state.
CREATE INDEX ix_job_status_kind ON zeek_jobs(status,kind);
CREATE INDEX ix_job_session_owner ON zeek_jobs(json_extract(payload_json,'$.session_id'));
CREATE INDEX ix_run_session_owner ON zeek_runs(session_id);
CREATE INDEX ix_binding_workspace ON zeek_working_copies(workspace_id);
CREATE INDEX ix_active_workspace_owner ON zeek_sessions(workspace_id) WHERE active_run_id IS NOT NULL;
CREATE INDEX ix_active_run_worker ON zeek_runs(status) WHERE worker_owner IS NOT NULL;
CREATE TABLE zeek_workspace_job_owners(
    workspace_id TEXT PRIMARY KEY REFERENCES zeek_workspaces(id),
    job_id TEXT NOT NULL UNIQUE REFERENCES zeek_jobs(id)
) STRICT;
CREATE TABLE zeek_snapshots(
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id),
    created_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE INDEX ix_snapshots_workspace ON zeek_snapshots(workspace_id);

CREATE TABLE zeek_run_inputs(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    status TEXT NOT NULL CHECK(status IN ('pending','applied','superseded','rejected')),
    expected_generation INTEGER NOT NULL CHECK(expected_generation>0),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(run_id,id)
) STRICT;
CREATE INDEX ix_zeek_run_inputs_pending ON zeek_run_inputs(run_id,status);
CREATE TABLE zeek_run_questions(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    status TEXT NOT NULL CHECK(status IN ('pending','answer_received','answered','superseded','cancelled')),
    prompt TEXT NOT NULL,
    input_schema TEXT NOT NULL CHECK(json_type(input_schema)='object'),
    reason TEXT NOT NULL,
    input_id TEXT UNIQUE,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    FOREIGN KEY(run_id,input_id) REFERENCES zeek_run_inputs(run_id,id)
) STRICT;
CREATE INDEX ix_zeek_run_questions_pending ON zeek_run_questions(run_id,generation) WHERE status='pending';
CREATE TABLE zeek_run_continuations(
    run_id TEXT PRIMARY KEY REFERENCES zeek_runs(id),
    status TEXT NOT NULL,
    payload TEXT NOT NULL CHECK(json_type(payload)='object')
) STRICT;
CREATE INDEX ix_zeek_continuations_queued ON zeek_run_continuations(run_id) WHERE status='queued';

CREATE TABLE zeek_invocations(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    parent_id TEXT,
    ordinal INTEGER NOT NULL CHECK(ordinal>0),
    execution_key TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK(generation>0),
    status TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(run_id,id),
    UNIQUE(run_id,execution_key),
    UNIQUE(run_id,ordinal),
    FOREIGN KEY(run_id,parent_id) REFERENCES zeek_invocations(run_id,id)
) STRICT;
CREATE INDEX ix_invocation_parent ON zeek_invocations(run_id,parent_id);
CREATE TABLE zeek_attempts(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    invocation_id TEXT NOT NULL,
    parent_attempt_id TEXT,
    ordinal INTEGER NOT NULL CHECK(ordinal>0),
    execution_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('graph','model','tool')),
    attempt_number INTEGER NOT NULL CHECK(attempt_number>0),
    status TEXT NOT NULL CHECK(status IN ('running','succeeded','failed','cancelled')),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(run_id,id),
    UNIQUE(run_id,id,invocation_id),
    UNIQUE(run_id,execution_key),
    UNIQUE(run_id,ordinal),
    FOREIGN KEY(run_id,invocation_id) REFERENCES zeek_invocations(run_id,id),
    FOREIGN KEY(run_id,parent_attempt_id) REFERENCES zeek_attempts(run_id,id)
) STRICT;
CREATE INDEX ix_attempt_owner ON zeek_attempts(run_id,invocation_id);
CREATE INDEX ix_pending_attempt ON zeek_attempts(run_id) WHERE status='running';
CREATE TABLE zeek_usage_records(
    id TEXT PRIMARY KEY,
    attempt_id TEXT NOT NULL UNIQUE,
    run_id TEXT NOT NULL,
    invocation_id TEXT NOT NULL,
    model_ref TEXT,
    usage_json TEXT NOT NULL CHECK(json_type(usage_json)='object'),
    FOREIGN KEY(run_id,attempt_id,invocation_id) REFERENCES zeek_attempts(run_id,id,invocation_id)
) STRICT;
CREATE INDEX ix_usage_run ON zeek_usage_records(run_id,invocation_id);
CREATE TABLE zeek_message_streams(
    attempt_id TEXT PRIMARY KEY REFERENCES zeek_attempts(id),
    message_id TEXT NOT NULL UNIQUE REFERENCES zeek_messages(id),
    blocks_json TEXT NOT NULL CHECK(json_valid(blocks_json))
) STRICT;
CREATE TABLE zeek_stream_fragments(
    attempt_id TEXT NOT NULL REFERENCES zeek_attempts(id),
    event_key TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY(attempt_id,event_key)
) STRICT;

CREATE TABLE zeek_run_dispositions(
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    config_digest TEXT NOT NULL,
    input_revision INTEGER NOT NULL CHECK(input_revision>=0),
    decision TEXT NOT NULL CHECK(decision IN ('verified','not_required','blocked','failed')),
    source_id TEXT NOT NULL CHECK(length(source_id)>0),
    details_json TEXT NOT NULL CHECK(json_type(details_json)='object'),
    created_at TEXT NOT NULL,
    PRIMARY KEY(run_id,generation,config_digest,input_revision)
) STRICT;
CREATE TABLE zeek_run_checkpoints(
    checkpoint_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    thread_id TEXT NOT NULL REFERENCES zeek_graph_threads(thread_id),
    parent_id TEXT REFERENCES zeek_run_checkpoints(checkpoint_id),
    config_digest TEXT NOT NULL,
    digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(run_id,checkpoint_id),
    FOREIGN KEY(run_id,parent_id) REFERENCES zeek_run_checkpoints(run_id,checkpoint_id)
) STRICT;
CREATE INDEX ix_run_checkpoint_parent ON zeek_run_checkpoints(run_id,parent_id);
CREATE TABLE zeek_dispatch_order(
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL UNIQUE REFERENCES zeek_runs(id),
    owner_key TEXT NOT NULL
) STRICT;
CREATE INDEX ix_dispatch_fairness ON zeek_dispatch_order(owner_key,ordinal);

CREATE TRIGGER zeek_catalog_insert_invocation AFTER INSERT ON zeek_invocations BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('invocation',NEW.id,NEW.run_id,printf('%020d',NEW.ordinal),0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_update_invocation AFTER UPDATE OF snapshot_json ON zeek_invocations BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('invocation',NEW.id,NEW.run_id,printf('%020d',NEW.ordinal),0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_remove_invocation AFTER DELETE ON zeek_invocations BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='invocation' AND id=OLD.id;
END;
CREATE TRIGGER zeek_catalog_insert_attempt AFTER INSERT ON zeek_attempts BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('attempt',NEW.id,NEW.run_id,printf('%020d',NEW.ordinal),0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_update_attempt AFTER UPDATE OF snapshot_json ON zeek_attempts BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('attempt',NEW.id,NEW.run_id,printf('%020d',NEW.ordinal),0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_remove_attempt AFTER DELETE ON zeek_attempts BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='attempt' AND id=OLD.id;
END;
CREATE TRIGGER zeek_catalog_insert_question AFTER INSERT ON zeek_run_questions BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('question',NEW.id,NEW.run_id,NEW.created_at,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_update_question AFTER UPDATE OF snapshot_json ON zeek_run_questions BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('question',NEW.id,NEW.run_id,NEW.created_at,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_remove_question AFTER DELETE ON zeek_run_questions BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='question' AND id=OLD.id;
END;
CREATE TRIGGER zeek_catalog_insert_input AFTER INSERT ON zeek_run_inputs BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('input',NEW.id,NEW.run_id,NEW.created_at,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_update_input AFTER UPDATE OF snapshot_json ON zeek_run_inputs BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
    VALUES('input',NEW.id,NEW.run_id,NEW.created_at,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_catalog_remove_input AFTER DELETE ON zeek_run_inputs BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='input' AND id=OLD.id;
END;

CREATE TABLE zeek_capture_links(
    snapshot_id TEXT PRIMARY KEY REFERENCES zeek_snapshots(id),
    working_copy_id TEXT NOT NULL REFERENCES zeek_working_copies(id),
    run_id TEXT REFERENCES zeek_runs(id),
    job_id TEXT REFERENCES zeek_jobs(id),
    generation INTEGER,
    stage TEXT NOT NULL CHECK(stage IN ('before','after','current')),
    operation_id TEXT REFERENCES zeek_operations(id),
    previous_id TEXT REFERENCES zeek_snapshots(id),
    owner_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK((run_id IS NOT NULL AND job_id IS NULL AND generation>0)
       OR (run_id IS NULL AND job_id IS NOT NULL AND generation IS NULL)),
    CHECK((stage='current')=(operation_id IS NULL)),
    CHECK((stage='after')=(previous_id IS NOT NULL)),
    UNIQUE(operation_id,stage)
) STRICT;
CREATE INDEX ix_capture_run ON zeek_capture_links(run_id,stage);
CREATE TABLE zeek_capture_changes(
    snapshot_id TEXT NOT NULL REFERENCES zeek_capture_links(snapshot_id),
    path TEXT NOT NULL,
    file_json TEXT NOT NULL CHECK(json_type(file_json)='object'),
    PRIMARY KEY(snapshot_id,path)
) STRICT;


-- Keep notification identity independent of the SSE retention window.
CREATE TABLE zeek_file_notifications(
    operation_id TEXT NOT NULL REFERENCES zeek_operations(id),
    status TEXT NOT NULL CHECK(status IN ('succeeded','unknown','failed')),
    PRIMARY KEY(operation_id,status)
) STRICT;

CREATE TABLE zeek_change_revisions(
    revision TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    record_json TEXT NOT NULL CHECK(json_type(record_json)='object')
) STRICT;
CREATE INDEX ix_change_revisions_run ON zeek_change_revisions(run_id);
CREATE INDEX ix_file_snapshots_digest ON zeek_artifacts(
    json_extract(snapshot_json,'$.origin.snapshot_id'),json_extract(snapshot_json,'$.digest')
) WHERE json_extract(snapshot_json,'$.origin.snapshot_id') IS NOT NULL;

CREATE TABLE zeek_contexts(
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    version INTEGER NOT NULL CHECK(version>0),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    invocation_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    attempt_id TEXT NOT NULL UNIQUE REFERENCES zeek_attempts(id),
    context_epoch INTEGER NOT NULL CHECK(context_epoch>=0),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE INDEX ix_zeek_context_session ON zeek_contexts(session_id,context_epoch,ordinal);
CREATE INDEX ix_zeek_context_invocation ON zeek_contexts(invocation_id,ordinal);
CREATE INDEX ix_zeek_context_revision ON zeek_contexts(session_id,version);
CREATE TABLE zeek_context_costs(
    context_id TEXT PRIMARY KEY REFERENCES zeek_contexts(id) ON DELETE CASCADE,
    system_tokens INTEGER NOT NULL CHECK(system_tokens>=0),
    tool_tokens INTEGER NOT NULL CHECK(tool_tokens>=0),
    conversation_tokens INTEGER NOT NULL CHECK(conversation_tokens>=0),
    window_kind TEXT NOT NULL CHECK(window_kind IN ('input','shared'))
) STRICT;
CREATE TABLE zeek_context_summaries(
    artifact_id TEXT PRIMARY KEY REFERENCES zeek_artifacts(id),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    context_epoch INTEGER NOT NULL CHECK(context_epoch>=0),
    kind TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 0 CHECK(active IN(0,1)),
    created_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE INDEX ix_zeek_context_summary_scope ON zeek_context_summaries(session_id,context_epoch);
CREATE INDEX ix_model_delta_clock ON zeek_events(run_id,unixepoch(committed_at,'subsec'),attempt_id)
    WHERE type IN ('message.delta','reasoning.delta','tool_call.delta');
CREATE INDEX ix_model_delta_attempt ON zeek_events(attempt_id,sequence)
    WHERE type IN ('message.delta','reasoning.delta','tool_call.delta');
CREATE INDEX ix_run_artifact_owner ON zeek_artifacts(json_extract(snapshot_json,'$.origin.run_id'),id);
CREATE TRIGGER zeek_artifact_invalidate_page AFTER DELETE ON zeek_artifacts BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
END;
