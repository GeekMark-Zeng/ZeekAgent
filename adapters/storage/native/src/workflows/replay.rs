//! Transfer only authenticated graph state to an explicit replay. Actor IDs,
//! grants, queued questions and attempt identities belong to the original run.
use super::*;
use kernel::Action;

fn state(
    db: &Connection,
    workspace: Option<&str>,
    descriptor: &Value,
    saved: &Value,
) -> Result<Value> {
    let frames = saved["stack"]
        .as_array()
        .filter(|v| !v.is_empty() && v.len() <= 64)
        .ok_or_else(conflict)?;
    let mut version = field(descriptor, "version_id")?.to_owned();
    let mut path = vec![];
    let mut input = descriptor["input"].clone();
    let mut visited = BTreeSet::new();
    for (index, row) in frames.iter().enumerate() {
        if row["version_id"] != version
            || row["path"] != json!(path)
            || !visited.insert(version.clone())
        {
            return Err(conflict());
        }
        let (graph, deps) = dependencies::verified(db, workspace, &version)?;
        let item = graph
            .restore(&row["machine"], field(row, "digest")?)
            .map_err(convert)?;
        if item.values()["input"] != input {
            return Err(conflict());
        }
        let next = graph.next(&item).map_err(convert)?;
        if index + 1 < frames.len() {
            if next.action != Action::Subgraph {
                return Err(conflict());
            }
            version = field(&deps["bindings"][&next.node], "version_id")?.into();
            path.push(next.node);
            input = next.input;
        } else if let Some(receipt) = saved.get("receipt").filter(|v| !v.is_null()) {
            let completed = graph
                .restore(&receipt["state"], field(receipt, "digest")?)
                .map_err(convert)?;
            if receipt["node"] != next.node || completed.values()["input"] != input {
                return Err(conflict());
            }
        }
    }
    let mut state = json!({"stack":frames,"step":saved["step"],"next":saved["next"]});
    if !saved["receipt"].is_null() {
        state["receipt"] = saved["receipt"].clone()
    }
    Ok(state)
}

pub(crate) fn admit_replay(
    db: &Connection,
    req: &Call,
    source: &str,
    target: &str,
    checkpoint: &Value,
) -> Result<()> {
    if db.is_autocommit() || source == target {
        return Err(conflict());
    }
    let reference = field(&checkpoint["reference"], "checkpoint_id")?;
    let saved = execution::read_debug_checkpoint(db, source, Some(reference))?;
    if &saved != checkpoint || saved["state"]["format"] != "zeekagent.runtime.v1" {
        return Err(conflict());
    }
    let selected = &checkpoint["state"]["workflow"];
    if selected["inline"].is_object() || !selected["pending"].is_null() {
        return Err(Error::outstanding());
    }
    let next = selected["next"]
        .as_i64()
        .filter(|n| *n > 0)
        .ok_or_else(conflict)?;
    let descriptor = &req.prepared["workflow"];
    let id = field(descriptor, "version_id")?;
    let (generation,scope,source_cfg,target_cfg):(i64,Option<String>,String,String)=db.prepare_cached(
        "SELECT r.generation,s.workspace_id,c.snapshot_json,d.snapshot_json FROM zeek_runs r
          JOIN zeek_runs t ON t.session_id=r.session_id
          JOIN zeek_sessions s ON s.id=t.session_id JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
          JOIN zeek_config_snapshots d ON d.id=t.config_snapshot_id
          WHERE r.id=? AND t.id=? AND r.status IN ('failed','cancelled','succeeded')
            AND t.status='queued' AND t.generation=1 AND t.worker_owner IS NULL
            AND json_extract(r.snapshot_json,'$.workflow_version_id')=?3
            AND json_extract(t.snapshot_json,'$.workflow_version_id')=?3"
    )?.query_row([source,target,id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))
        .optional()?.ok_or_else(conflict)?;
    for raw in [source_cfg, target_cfg] {
        let cfg: Value = serde_json::from_str(&raw)?;
        if cfg["workspace_id"] != json!(scope)
            || [
                "workflow_id",
                "version_id",
                "input",
                "compiled_graph_digest",
            ]
            .iter()
            .any(|key| cfg["workflow"][key] != descriptor[key])
        {
            return Err(conflict());
        }
    }
    crate::effects::ensure_settled(db, Some(source), None)?;
    // A paused single-step receipt is already committed. Never repeat a
    // provider call, external MCP action, or write newer than this checkpoint.
    let after = next
        .checked_add(i64::from(selected["receipt"].is_object()))
        .ok_or_else(conflict)?;
    let prefix = format!("wf/{generation}/");
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_workflow_nodes WHERE run_id=?1 AND generation=?2
        AND (actor_key NOT LIKE ?3||'%' OR cast(substr(actor_key,length(?3)+1) AS INTEGER)>=?4)",
        )?
        .exists(params![source, generation, prefix, after])?
    {
        return Err(conflict());
    }
    let restored = state(db, scope.as_deref(), descriptor, selected)?;
    if db.execute(
        "INSERT INTO zeek_workflow_runs(run_id,version_id,generation,revision,control_json)
         VALUES(?,?,1,1,?) ON CONFLICT(run_id) DO UPDATE SET control_json=excluded.control_json
         WHERE version_id=excluded.version_id AND generation=1 AND revision=1
           AND json_extract(control_json,'$.root') IS NULL",
        params![target, id, restored.to_string()],
    )? != 1
    {
        return Err(conflict());
    }
    Ok(())
}
