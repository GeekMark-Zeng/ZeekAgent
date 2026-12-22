//! Freeze the same management identity on both sides of a replay preview.
//! This is a comparison value, never an executable grant.
use super::*;

pub(crate) fn replay_boundary(db: &Connection, source_id: &str) -> Result<Value> {
    let (raw, epoch): (String, String) = db
        .query_row(
            "SELECT r.snapshot_json,p.epoch
        FROM zeek_runs r JOIN native_profile p ON p.id=1 WHERE r.id=?",
            [source_id],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    let run: Value = serde_json::from_str(&raw)?;
    let limit = &run["execution_limit"];
    if limit.is_null() {
        return Ok(Value::Null);
    }
    let row:String=db.prepare_cached(
        "SELECT json_object('task',t.id,'source',t.run_id,'version',t.version,
            'state',t.management_state,'intent',t.intent,'revision',t.input_revision,'input',t.source_input_id,
            'settings',json_extract(t.detail_json,'$.settings_revision'),
            'control',json_extract(t.detail_json,'$.control_epoch'),
            'permission',json_extract(t.detail_json,'$.permission_ceiling'),
            'mandate',h.mandate_json,'instruction',h.id,'message',h.message_id,
            'version_at_delivery',h.message_version,'text_digest',h.message_digest,
            'objective',CASE WHEN t.management_state='managed' THEN json_object(
              'id',g.id,'control',g.control_epoch,'intent',g.intent,'review',g.review_required,
              'input',g.input_revision,'requirements',g.requirements_revision) END)
         FROM zeek_runs r JOIN zeek_hyper_work_items t ON t.id=?2 AND t.session_id=r.session_id
          JOIN zeek_hyper_objectives g ON g.id=t.objective_id
          JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id
          LEFT JOIN zeek_detached_executions d ON d.run_id=?1 AND d.task_id=t.id
          JOIN zeek_hyper_instructions h ON h.run_id=t.run_id AND h.work_item_id=t.id
             AND h.session_id=t.session_id AND h.objective_id=g.id
          JOIN zeek_messages m ON m.id=h.message_id AND m.owner_session_id=h.session_id
            AND m.role='user' AND m.status='completed' AND m.content_digest=h.message_digest AND m.version=h.message_version
         WHERE r.id=?1 AND coalesce(d.source_run_id,r.id)=t.run_id
           AND t.management_state IN ('managed','detached')
           AND t.development_id=json_extract(r.snapshot_json,'$.development_id')
           ORDER BY h.ordinal DESC LIMIT 1")?.query_row([source_id,field(limit,"work_item_id")?],|r|r.get(0))
           .optional()?.ok_or_else(||conflict("managed_assignment_superseded"))?;
    let selected: Value = serde_json::from_str(&row)?;
    let identity = json!({"epoch":epoch,"run":source_id,"generation":run["generation"],"limit":limit,
        "selection":selected});
    Ok(json!({"managed":true,"digest":crate::conversations::digest(&identity)?}))
}

/// The preview covers the exact user receipt. No earlier private checkpoint
/// can acquire a later instruction simply because the run id was retained.
pub(super) fn require_instruction(
    db: &Connection,
    source: &str,
    task: &str,
    input: &str,
    transcript: &Value,
) -> Result<Option<usize>> {
    let mut stmt = db.prepare_cached(
        "SELECT h.message_id,h.message_version,h.message_digest,m.turn_id=r.turn_id
           FROM zeek_runs r
           LEFT JOIN zeek_detached_executions d ON d.run_id=r.id AND d.task_id=?2
           JOIN zeek_hyper_instructions h ON h.run_id=coalesce(d.source_run_id,r.id)
              AND h.session_id=r.session_id AND h.work_item_id=?2 AND h.input_id=?3
           JOIN zeek_messages m ON m.id=h.message_id AND m.owner_session_id=r.session_id
              AND m.status='completed' AND m.role='user' AND m.source_ids=json_array(?3)
              AND m.version=h.message_version AND m.content_digest=h.message_digest
          WHERE r.id=?1",
    )?;
    let mut rows = stmt.query(params![source, task, input])?;
    let row = rows
        .next()?
        .ok_or_else(|| conflict("replay_input_changed"))?;
    let id: String = row.get(0)?;
    let version: i64 = row.get(1)?;
    let digest: String = row.get(2)?;
    let position = if row.get::<_, bool>(3)? {
        Some(
            transcript["source_ids"]
                .as_array()
                .and_then(|items| items.iter().position(|value| *value == id))
                .ok_or_else(|| conflict("replay_input_changed"))?,
        )
    } else {
        if !transcript["message_sources"]
            .as_array()
            .is_some_and(|items| {
                items
                    .iter()
                    .any(|r| r["id"] == id && r["version"] == version && r["digest"] == digest)
            })
        {
            return Err(conflict("replay_input_changed"));
        }
        None
    };
    if rows.next()?.is_some() {
        return Err(conflict("replay_input_changed"));
    }
    Ok(position)
}
