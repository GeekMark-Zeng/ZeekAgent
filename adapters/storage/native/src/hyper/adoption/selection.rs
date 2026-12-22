//! Candidate identity covers the native run, generation, permission and
//! model route. A normal phase transition alone does not invalidate a click.
use super::*;
use crate::conversations::digest;

const ELIGIBLE:&str="
SELECT w.id,w.display_name,s.id,s.title,d.id,substr(json_extract(d.snapshot_json,'$.goal'),1,240),
    r.id,r.status,r.turn_id,w.location_epoch,w.purpose_revision,w.configuration_version,
    s.context_epoch,s.permission_level,s.permission_revision,s.execution_mode,s.working_copy_id,s.model_ref,
    s.reasoning_effort,d.revision,x.epoch,r.version,r.generation,c.digest,c.snapshot_json,w.canonical_root
 FROM zeek_developments d JOIN zeek_sessions s ON s.id=d.session_id AND s.archived_at IS NULL AND s.deleted_at IS NULL
 JOIN zeek_workspaces w ON w.id=s.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL
 JOIN zeek_development_executions x ON x.development_id=d.id AND x.epoch=json_extract(d.snapshot_json,'$.execution_epoch')
 JOIN zeek_runs r ON r.id=x.run_id AND r.session_id=s.id AND json_extract(r.snapshot_json,'$.development_id')=d.id
 JOIN zeek_turns turn ON turn.id=r.turn_id AND turn.effective_run_id=r.id
 JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id AND c.digest=json_extract(r.snapshot_json,'$.config_digest')
 WHERE s.context_epoch=json_extract(c.snapshot_json,'$.context_epoch')
   AND json_extract(r.snapshot_json,'$.execution_limit') IS NULL AND json_extract(c.snapshot_json,'$.execution_limit') IS NULL
   AND json_extract(c.snapshot_json,'$.workflow') IS NULL AND json_extract(c.snapshot_json,'$.replay_preview_id') IS NULL
   AND json_extract(c.snapshot_json,'$.task_binding') IS NULL AND json_extract(r.snapshot_json,'$.workflow_version_id') IS NULL
   AND json_extract(r.snapshot_json,'$.graph_version')='zeek-native-v1'
   AND (?1 IS NULL OR w.id=?1)
   AND (?2 IS NULL OR ?2 IN(r.id,r.turn_id,s.id,d.id))
   AND ((r.status='succeeded' AND s.active_run_id IS NULL AND d.status='completed' AND x.status='settled')
      OR (r.status IN ('queued','running','waiting_input','waiting_approval','paused')
          AND x.status IN('queued','active') AND d.status IN('open','active','waiting','paused')
          AND (s.active_run_id=r.id OR (s.active_run_id IS NULL AND r.status='queued'))))
   AND NOT EXISTS(SELECT 1 FROM zeek_hyper_work_items i WHERE i.session_id=s.id AND i.development_id=d.id)
   AND NOT EXISTS(SELECT 1 FROM zeek_hyper_adoptions a
      JOIN zeek_hyper_objectives g ON g.id=a.objective_id AND g.intent<>'stopped'
      LEFT JOIN zeek_hyper_work_items t ON t.id=a.task_id
      WHERE a.run_id=r.id AND a.state='selected' AND a.resolution_id IS NOT ?3
       AND (a.task_id IS NULL OR (t.intent<>'stopped' AND t.management_state='managed')))
   AND NOT EXISTS(SELECT 1 FROM zeek_runs peer WHERE peer.session_id=s.id AND peer.id<>r.id
                 AND peer.status NOT IN('succeeded','cancelled','failed'))
   AND NOT EXISTS(SELECT 1 FROM zeek_developments other WHERE other.session_id=s.id AND other.id<>d.id
                 AND other.status NOT IN('completed','cancelled'))
   AND NOT EXISTS(SELECT 1 FROM zeek_operations o WHERE o.run_id=r.id AND o.status='unknown')
 ORDER BY d.id";

pub(in crate::hyper) struct Source {
    pub public: Value,
    pub policy: Value,
    pub live: bool,
}
impl Source {
    fn read(row: &rusqlite::Row<'_>) -> Result<Self> {
        let text = |idx| row.get::<_, String>(idx);
        let n = |idx| row.get::<_, i64>(idx);
        let optional = |idx| row.get::<_, Option<String>>(idx);
        let live = text(7)? != "succeeded";
        let frozen: Value = serde_json::from_str(&text(24)?)?;
        if digest(&frozen)? != text(23)?
            || frozen["workspace_id"] != text(0)?
            || frozen["development_id"] != text(4)?
        {
            return Err(changed());
        }
        let selected = preferences::level(&frozen["permission_level"])?
            .min(preferences::level(&json!(text(13)?))?);
        let identity = json!([
            text(0)?,
            text(2)?,
            text(4)?,
            text(6)?,
            text(8)?,
            n(9)?,
            n(10)?,
            n(11)?,
            n(12)?,
            text(13)?,
            n(14)?,
            text(15)?,
            optional(16)?,
            optional(17)?,
            optional(18)?,
            n(20)?,
            n(22)?,
            text(23)?,
            text(25)?
        ]);
        let revision = if live { None } else { Some((n(19)?, n(21)?)) };
        let version = digest(&json!([identity, revision]))?;
        Ok(Self {
            public: json!({"workspace_id":text(0)?,"workspace_name":text(1)?,"session_id":text(2)?,
                "session_title":text(3)?,"development_id":text(4)?,"goal":text(5)?,"run_id":text(6)?,
                "run_status":text(7)?,"source_version":version}),
            policy: json!({"model_ref":frozen["model_ref"],"permission_level":selected,
                "verification_strategy":frozen["verification_policy"]["strategy"],"harness_mode":frozen["harness"]["mode"],
                "reasoning_effort":frozen["reasoning_effort"]}),
            live,
        })
    }
}
pub(super) fn find(
    db: &Connection,
    ws: Option<&str>,
    reference: Option<&str>,
    selected: Option<&str>,
) -> Result<Vec<Source>> {
    let mut stmt = db.prepare_cached(ELIGIBLE)?;
    let mut rows = stmt.query(params![ws, reference, selected])?;
    let mut result = vec![];
    while let Some(row) = rows.next()? {
        let source = Source::read(row)?;
        if source.live
            || crate::effects::ensure_settled(db, source.public["run_id"].as_str(), None).is_ok()
        {
            result.push(source);
        }
    }
    Ok(result)
}
pub(in crate::hyper) fn checked(
    db: &Connection,
    id: &str,
    version: &str,
    selected: Option<&str>,
) -> Result<Source> {
    let mut data = find(db, None, Some(id), selected)?;
    if data.len() != 1 {
        return Err(changed());
    }
    data.pop()
        .filter(|s| s.public["run_id"] == id && s.public["source_version"] == version)
        .ok_or_else(changed)
}
