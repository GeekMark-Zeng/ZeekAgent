INSERT INTO zeek_reclamation_members
    SELECT job_id,'session',session_id FROM zeek_reclamations WHERE job_id=?1;
INSERT INTO zeek_reclamation_members
    SELECT ?1,'compression_preview',id FROM zeek_context_previews
       WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'run',id FROM zeek_runs WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'turn',id FROM zeek_turns WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'development',id FROM zeek_developments WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'thread',thread_id FROM zeek_graph_threads WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT DISTINCT ?1,'config',config_snapshot_id FROM zeek_runs WHERE id IN (SELECT id FROM own WHERE kind='run');
INSERT OR IGNORE INTO zeek_reclamation_members
    SELECT ?1,'config',config_id FROM zeek_history_runs WHERE run_id IN (SELECT id FROM own WHERE kind='run');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'working_copy',id FROM zeek_working_copies WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'child',id FROM zeek_delegations WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT OR IGNORE INTO zeek_reclamation_members
    SELECT ?1,'thread','agent-task:'||id FROM own WHERE kind='child';
INSERT INTO zeek_reclamation_members
    SELECT ?1,'job',id FROM zeek_jobs WHERE id<>?1 AND (
        run_id IN (SELECT id FROM own WHERE kind='run')
        OR json_extract(payload_json,'$.session_id') IN (SELECT id FROM own WHERE kind='session')
        OR json_extract(payload_json,'$.working_copy_id') IN (SELECT id FROM own WHERE kind='working_copy')
        OR id IN (SELECT job_id FROM zeek_working_copies WHERE id IN (SELECT id FROM own WHERE kind='working_copy'))
    );
INSERT INTO zeek_reclamation_members
    SELECT ?1,'operation',id FROM zeek_operations
     WHERE run_id IN (SELECT id FROM own WHERE kind='run') OR job_id IN (SELECT id FROM own WHERE kind='job');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'process',id FROM zeek_processes WHERE operation_id IN (SELECT id FROM own WHERE kind='operation');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'approval',id FROM zeek_approvals WHERE operation_id IN (SELECT id FROM own WHERE kind='operation');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'attempt',id FROM zeek_attempts WHERE run_id IN (SELECT id FROM own WHERE kind='run');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'invocation',id FROM zeek_invocations WHERE run_id IN (SELECT id FROM own WHERE kind='run');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'checkpoint',checkpoint_id FROM zeek_run_checkpoints WHERE run_id IN (SELECT id FROM own WHERE kind='run');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'review',id FROM zeek_verification_reviews WHERE run_id IN (SELECT id FROM own WHERE kind='run');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'message',message_id FROM zeek_session_messages WHERE session_id IN (SELECT id FROM own WHERE kind='session')
    UNION SELECT ?1,'message',id FROM zeek_messages WHERE owner_session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'connection',id FROM zeek_mcp_connections WHERE session_id IN (SELECT id FROM own WHERE kind='session');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'snapshot',target_id FROM zeek_retention_pins
       WHERE target_kind='snapshot' AND owner_id IN (SELECT id FROM own WHERE kind NOT IN ('message','snapshot'))
    UNION SELECT ?1,'snapshot',snapshot_id FROM zeek_capture_links
       WHERE working_copy_id IN (SELECT id FROM own WHERE kind='working_copy')
    UNION SELECT ?1,'snapshot',json_extract(snapshot_json,'$.base_snapshot_id') FROM zeek_working_copies
       WHERE id IN (SELECT id FROM own WHERE kind='working_copy')
        AND json_extract(snapshot_json,'$.base_snapshot_id') IS NOT NULL;
INSERT INTO zeek_reclamation_members
    SELECT ?1,'artifact',id FROM zeek_artifacts WHERE
        json_extract(snapshot_json,'$.origin.session_id') IN (SELECT id FROM own WHERE kind='session')
        OR json_extract(snapshot_json,'$.origin.run_id') IN (SELECT id FROM own WHERE kind='run')
        OR json_extract(snapshot_json,'$.origin.job_id') IN (SELECT id FROM own WHERE kind='job')
        OR json_extract(snapshot_json,'$.origin.snapshot_id') IN (SELECT id FROM own WHERE kind='snapshot');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'capture',snapshot_id FROM zeek_capture_links WHERE working_copy_id IN (
        SELECT id FROM own WHERE kind='working_copy');
INSERT INTO zeek_reclamation_members
    SELECT ?1,'fork_anchor',id FROM zeek_fork_anchors WHERE source_session_id IN (SELECT id FROM own WHERE kind='session')
    UNION SELECT ?1,'fork_preview',id FROM zeek_fork_previews WHERE source_session_id IN (
        SELECT id FROM own WHERE kind='session');
INSERT OR IGNORE INTO zeek_reclamation_members
    SELECT ?1,'snapshot',target_id FROM zeek_retention_pins
      WHERE target_kind='snapshot' AND owner_id IN (SELECT id FROM own WHERE kind IN ('fork_anchor','fork_preview'));
INSERT OR IGNORE INTO zeek_reclamation_members
    SELECT ?1,'artifact',target_id FROM zeek_retention_pins
      WHERE target_kind='artifact' AND owner_id IN (SELECT id FROM own WHERE kind IN ('session','fork_preview'));
INSERT INTO zeek_reclamation_members
    SELECT ?1,'changeset',id FROM zeek_changesets WHERE session_id IN (SELECT id FROM own WHERE kind='session')
    UNION SELECT ?1,'replay_preview',id FROM zeek_replay_previews WHERE source_run_id IN (
        SELECT id FROM own WHERE kind='run');
INSERT OR IGNORE INTO zeek_reclamation_members
    SELECT ?1,'snapshot',target_id FROM zeek_retention_pins
      WHERE target_kind='snapshot' AND owner_id IN (SELECT id FROM own WHERE kind IN ('changeset','replay_preview'));
