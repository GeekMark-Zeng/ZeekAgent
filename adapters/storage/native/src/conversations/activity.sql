-- Only small ownership facts are selected. Large message and model journals
-- must never be materialized while checking whether a conversation is idle.
WITH selected AS MATERIALIZED (SELECT value AS id FROM json_each(?1)),
runs AS MATERIALIZED (SELECT r.id FROM zeek_runs r JOIN selected s ON r.session_id=s.id),
owned AS MATERIALIZED (SELECT id FROM zeek_developments WHERE session_id IN selected),
jobs AS MATERIALIZED (
    SELECT j.id,j.status,j.kind,json_extract(j.payload_json,'$.session_id') AS session_id FROM zeek_jobs j
      WHERE (j.run_id IN runs OR json_extract(j.payload_json,'$.session_id') IN selected
       OR json_extract(j.payload_json,'$.source_session_id') IN selected
       OR j.id IN (SELECT job_id FROM zeek_working_copies WHERE session_id IN selected)
       OR j.id IN (SELECT job_id FROM zeek_mcp_connections WHERE session_id IN selected)
       OR json_extract(j.payload_json,'$.working_copy_id') IN (
         SELECT id FROM zeek_working_copies WHERE session_id IN selected
       ) OR (?2 IS NOT NULL AND json_extract(j.payload_json,'$.workspace_id')=?2))
), facts AS (
    SELECT 'development' AS kind,development_id AS id,'reserved_files' AS status
     FROM zeek_write_owners WHERE development_id IN owned
    UNION SELECT 'development',d.development_id,r.status FROM zeek_development_executions d
       JOIN zeek_runs r ON d.run_id=r.id WHERE d.development_id IN owned AND d.status IN ('queued','active')
    UNION SELECT 'agent_task',id,status FROM zeek_delegations WHERE session_id IN selected
       AND status NOT IN ('accepted','succeeded','cancelled','failed')
    UNION SELECT 'agent_task',id,'active_worker' FROM zeek_delegations WHERE session_id IN selected
       AND lease_token IS NOT NULL
    UNION SELECT 'run',id,status FROM zeek_runs WHERE id IN runs AND status NOT IN ('succeeded','failed','cancelled')
    UNION SELECT 'job',id,status FROM jobs WHERE status NOT IN ('succeeded','failed','cancelled') AND id IS NOT ?3
       AND NOT (?2 IS NOT NULL AND kind='session_delete' AND session_id IN (
            SELECT id FROM zeek_sessions WHERE workspace_id=?2 AND deleted_at IS NOT NULL))
    UNION SELECT 'operation',id,status FROM zeek_operations WHERE (run_id IN runs OR job_id IN (SELECT id FROM jobs))
       AND status IN ('running','unknown')
    UNION SELECT 'processes',id,status FROM zeek_processes WHERE (run_id IN runs OR job_id IN (SELECT id FROM jobs))
       AND status NOT IN ('exited','failed')
    UNION SELECT 'mcp_connections',id,status FROM zeek_mcp_connections WHERE session_id IN selected
       AND status NOT IN ('disconnected','failed')
    UNION SELECT 'approval',id,status FROM zeek_approvals WHERE status='pending'
       AND (run_id IN runs OR job_id IN (SELECT id FROM jobs))
)
SELECT kind,id,status FROM facts ORDER BY kind,id,status
