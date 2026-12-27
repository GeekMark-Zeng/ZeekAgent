//! Disclosure for the read-only verifier of a managed work item. The caller
//! validates the active mandate and frozen review in the same read transaction.
use super::reports;
use crate::{Result, conversations::digest, execution::Lease};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

/// The delivery row proves this binding. Its filtered cardinality says
/// nothing about other work, including assignments paused before delivery.
pub(crate) fn dispatch_receipt(
    db: &Connection,
    lease: &Lease,
    developer: &str,
) -> Result<Option<Value>> {
    let task = &lease.configuration["mandate"];
    let row = db.prepare_cached(
        "SELECT w.display_name,
            (json_array_length(i.delivery_json,'$.deliveries')=1
             AND json_extract(i.delivery_json,'$.delivery_state')='delivered'
             AND NOT EXISTS (SELECT 1 FROM zeek_hyper_work_items other
                  WHERE other.objective_id=i.objective_id AND other.source_input_id=i.id AND other.id<>t.id)
             AND NOT EXISTS (SELECT 1 FROM zeek_hyper_instructions other
                  WHERE other.objective_id=i.objective_id AND other.input_id=i.id AND other.work_item_id<>t.id))
         FROM zeek_hyper_inputs i JOIN zeek_hyper_work_items t
           ON t.objective_id=i.objective_id AND t.id=?1 AND t.run_id=?2 AND t.session_id=?3
          AND t.source_input_id=i.id AND t.input_revision=i.input_revision AND t.management_state='managed'
         JOIN zeek_hyper_instructions h ON h.run_id=t.run_id AND h.work_item_id=t.id AND h.input_id=i.id
          AND h.objective_id=i.objective_id AND h.session_id=t.session_id
         JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.id=?4 AND w.deleted_at IS NULL
          AND w.archived_at IS NULL AND w.location_epoch=?7
         JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id AND s.working_copy_id=?8
          AND s.archived_at IS NULL AND s.deleted_at IS NULL
         JOIN json_each(i.delivery_json,'$.deliveries') d
           ON json_extract(d.value,'$.work_item_id')=t.id
          AND json_extract(d.value,'$.workspace_id')=t.workspace_id
          AND json_extract(d.value,'$.session_id')=t.session_id
          AND json_extract(d.value,'$.state')='delivered'
          AND json_extract(d.value,'$.workspace_name')=w.display_name
         WHERE i.id=?5 AND i.objective_id=?6 GROUP BY t.id HAVING count(*)=1",
    )?.query_row(params![
        task["task_id"].as_str(),lease.run_id,lease.session_id,lease.workspace_id,task["input_id"].as_str(),
        task["objective_id"].as_str(),task["location_epoch"].as_i64(),lease.working_copy_id,
    ], |r| Ok((r.get::<_,String>(0)?,r.get::<_,Option<bool>>(1)?))).optional()?;
    let Some((name, sole)) = row else {
        return Ok(None);
    };
    Ok(Some(json!({
        "name":name,
        "work_item_id":task["task_id"],
        "dispatch_receipt":{"state":"delivered","session_bound":true,"sole_work_item_for_input":sole},
        "reports_to_coordinator":acknowledged(db, lease, developer, &name)?,
        "scope":concat!(
            "Host records for this input and this workspace run only. Reports list confirmed handoff kinds, ",
            "not their accuracy or a future user-facing conclusion. The coordinator publishes closure after ",
            "the workspace finishes. For execution claims cite an actual assertion from this run as well."
        )
    })))
}

/// Only return categories present both in the developer's committed tool
/// reports and in the matching notification. Never forward the report body.
fn acknowledged(
    db: &Connection,
    lease: &Lease,
    developer: &str,
    name: &str,
) -> Result<Vec<String>> {
    let task = &lease.configuration["mandate"];
    let mut stmt = db.prepare_cached(
        "SELECT r.id,r.kind,r.summary,r.detail_json,n.sources_json
         FROM zeek_hyper_workspace_reports r
         JOIN zeek_hyper_notifications n ON n.objective_id=r.objective_id AND n.subject_id=r.id
          AND n.purpose=CASE r.kind WHEN 'progress' THEN 'stage' ELSE 'workspace_report' END
         WHERE r.run_id=?1 AND r.generation=?2 AND r.work_item_id=?3 AND r.objective_id=?4
           AND r.kind IN ('progress','needs_decision','result')
           AND substr(r.logical_key,1,length(?5))=?5
         ORDER BY r.ordinal DESC LIMIT 64",
    )?;
    let mut rows = stmt.query(params![
        lease.run_id,
        lease.generation,
        task["task_id"].as_str(),
        task["objective_id"].as_str(),
        format!("tool/{developer}/")
    ])?;
    let mut seen = Vec::new();
    while let Some(row) = rows.next()? {
        let kind: String = row.get(1)?;
        if seen.contains(&kind) {
            continue;
        }
        let detail: Value = serde_json::from_str(&row.get::<_, String>(3)?)?;
        let sources: Value = serde_json::from_str(&row.get::<_, String>(4)?)?;
        let summary: String = row.get(2)?;
        if detail["id"] == row.get::<_, String>(0)?
            && detail["version"] == 1
            && detail["kind"] == kind
            && detail["summary"] == summary
            && !summary.trim().is_empty()
            && detail["workspace_id"] == task["workspace_id"]
            && detail["workspace_name"] == name
            && detail["session_id"] == lease.session_id
            && detail["run_id"] == lease.run_id
            && detail["generation"] == lease.generation
            && detail["task_id"] == task["task_id"]
            && detail["digest"]
                == digest(&json!([
                    task["task_id"],
                    lease.run_id,
                    lease.generation,
                    kind,
                    summary,
                    detail["workspace_purpose"]
                ]))?
            && sources == json!([reports::notification_source(&detail)])
        {
            seen.push(kind);
        }
    }
    seen.reverse();
    Ok(seen)
}
