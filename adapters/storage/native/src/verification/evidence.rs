//! Bind only already-settled operations of this run, never a model-supplied
//! set of process ids. Unsuccessful executions remain relevant as blockers.
use super::{conflict, digest, field, input_revision};
use crate::{
    Call, Result, artifacts, effects,
    execution::{self, Lease},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_security::PermissionLevel;
use zeekagent_verification::{Actor, Role};

pub(super) const INDEPENDENT: &str = "zeekagent:independent-review";
pub(super) const CLOSING: &str = "zeekagent:closing-review";

pub(super) fn actor(db: &Connection, lease: &Lease, id: &str, read_only: bool) -> Result<Actor> {
    let invocation = execution::get_invocation(db, id)?;
    if invocation["generation"]!=lease.generation || invocation["run_id"]!=lease.run_id
        || !matches!(invocation["status"].as_str(),Some("running"|"succeeded"))
        || !db.prepare_cached(
            "SELECT 1 FROM zeek_invocations WHERE id=? AND run_id=? AND generation=?
             AND json_extract(snapshot_json,'$.status')=status AND json_extract(snapshot_json,'$.parent_id') IS parent_id
             AND json_extract(snapshot_json,'$.version')=version"
        )?.exists(params![id,lease.run_id,lease.generation])? {return Err(conflict())}
    if invocation["agent_ref"] == crate::delegations::pipeline::REVIEWER
        || super::workflow::is_reviewer(&invocation)
    {
        if super::workflow::is_reviewer(&invocation) {
            super::workflow::identity(db, lease, id)?;
        } else {
            crate::delegations::pipeline::review_identity(db, lease, id)?;
        }
        return Ok(Actor {
            actor_id: id.into(),
            invocation_id: id.into(),
            role: Role::Reviewer,
            read_only: true,
        });
    }
    let role = match (
        invocation["kind"].as_str(),
        invocation["agent_ref"].as_str(),
    ) {
        (Some("main_agent"), _) if invocation["parent_id"].is_null() => Role::Developer,
        (Some("command_check"), Some(INDEPENDENT)) => Role::Reviewer,
        (Some("command_check"), Some(CLOSING)) => Role::FinalReviewer,
        _ => return Err(conflict()),
    };
    if role!=Role::Developer && !db.prepare_cached(
        "SELECT 1 FROM zeek_verification_admissions WHERE run_id=? AND generation=? AND invocation_id=?
         AND input_revision=? AND (action=? OR
           (? AND action IN ('collect_references','check_missing','correct_harness')))"
    )?.exists(params![lease.run_id,lease.generation,id,input_revision(db,&lease.run_id)?,
             if role==Role::FinalReviewer{"final_read_only_review"}else{"independent_review"},role==Role::Reviewer])?{
        return Err(conflict())
    }
    Ok(Actor {
        actor_id: id.into(),
        invocation_id: id.into(),
        role,
        read_only: read_only || role != Role::Developer,
    })
}

pub(super) struct Trusted {
    pub sequence: u64,
    pub operation: Value,
    pub actor: Actor,
    pub hash: String,
    pub artifacts: BTreeMap<String, Value>,
}

pub(super) fn artifact_ids(result: &Value, tool: &str) -> Result<BTreeSet<String>> {
    let mut ids = BTreeSet::new();
    match tool {
        "read_file" => {
            if let Some(id) = result["artifact_id"].as_str() {
                ids.insert(id.into());
            }
        }
        "run_browser" => {
            if let Some(id) = result["report_artifact_id"].as_str() {
                ids.insert(id.into());
            }
            for entry in result["artifacts"].as_array().into_iter().flatten() {
                let key = entry
                    .as_str()
                    .or_else(|| entry["artifact_id"].as_str())
                    .ok_or_else(conflict)?;
                if !ids.insert(key.into()) {
                    return Err(conflict());
                }
            }
        }
        _ => {
            for field in ["stdout_artifact_id", "stderr_artifact_id"] {
                if let Some(id) = result[field].as_str()
                    && !ids.insert(id.into())
                {
                    return Err(conflict());
                }
            }
        }
    }
    Ok(ids)
}

pub(super) fn trusted(
    db: &Connection,
    lease: &Lease,
    id: &str,
    rev: u64,
    read_only: bool,
) -> Result<Trusted> {
    let op = effects::get(db, id)?;
    let context = &op["execution_context"];
    let action = &op["normalized_action"];
    let result = &op["result"];
    if op["run_id"] != lease.run_id
        || op["generation"] != lease.generation
        || !op["job_id"].is_null()
        || !matches!(op["status"].as_str(), Some("succeeded" | "failed"))
        || context["working_copy_id"] != json!(lease.working_copy_id)
        || lease.working_copy_id.is_none()
        || op["permission_epoch"].as_u64().unwrap_or(0) != rev
        || op["target"]
            .get("workspace_id")
            .is_some_and(|v| *v != json!(lease.workspace_id))
        || op["action_digest"]
            != effects::digest(
                &json!({"action":action,"target":op["target"],"execution_context":context}),
            )?
    {
        return Err(conflict());
    }
    let actor = actor(db, lease, field(&op, "invocation_id")?, read_only)?;
    let tool = field(action, "tool")?;
    if !db.prepare_cached(
       "SELECT 1 FROM zeek_effect_permits p JOIN zeek_attempts t
          ON t.id=p.attempt_id AND t.invocation_id=p.invocation_id
         WHERE p.operation_id=? AND p.invocation_id=? AND p.native_digest=? AND p.permission_revision=?
           AND t.run_id=? AND t.kind='tool' AND (? OR p.read_only=1)"
    )?.exists(params![id,actor.invocation_id,field(action,"request_digest")?,rev,lease.run_id,
           actor.role==Role::Developer])? {return Err(conflict())}
    let process = if matches!(tool, "run_command" | "run_browser") {
        let pid = field(result, "process_id")?;
        let row:String=db.prepare_cached(
            "SELECT snapshot_json FROM zeek_processes WHERE id=? AND operation_id=? AND run_id=? AND job_id IS NULL
              AND working_copy_id=? AND status IN ('exited','failed') AND json_extract(snapshot_json,'$.id')=id
              AND json_extract(snapshot_json,'$.operation_id')=operation_id AND json_extract(snapshot_json,'$.status')=status"
        )?.query_row(params![pid,id,lease.run_id,lease.working_copy_id],|r|r.get(0)).optional()?.ok_or_else(conflict)?;
        let snapshot: Value = serde_json::from_str(&row)?;
        if snapshot["run_id"] != lease.run_id
            || snapshot["generation"] != lease.generation
            || snapshot["invocation_id"] != op["invocation_id"]
            || snapshot["command_digest"] != op["action_digest"]
            || snapshot["exit_code"] != result["exit_code"]
        {
            return Err(conflict());
        }
        snapshot
    } else if tool == "read_file"
        && op["status"] == "succeeded"
        && result["path"] == action["arguments"]["path"]
        && result["path"].is_string()
    {
        Value::Null
    } else {
        return Err(conflict());
    };
    let mut attached = BTreeMap::new();
    for artifact in artifact_ids(result, tool)? {
        let meta = artifacts::get(db, &artifact)?;
        let origin = &meta["origin"];
        if meta["status"] != "ready"
            || origin["run_id"] != op["run_id"]
            || origin["session_id"] != lease.session_id
            || origin["generation"] != op["generation"]
            || origin["operation_id"] != id
            || origin
                .get("process_id")
                .is_some_and(|v| *v != result["process_id"])
            || origin["kind"] == "upload"
        {
            return Err(conflict());
        }
        attached.insert(artifact, meta);
    }
    let hash = digest(&json!(["observed/1", op, process, actor, attached]));
    Ok(Trusted {
        sequence: 0,
        operation: op,
        actor,
        hash,
        artifacts: attached,
    })
}

fn bind(db: &Connection, req: &Call, lease: &Lease, op: &Value, read: bool) -> Result<()> {
    effects::Owner::Run(lease).validate(db, req, true)?;
    let tool = field(&op["normalized_action"], "tool")?;
    if (read && tool != "read_file") || (!read && !matches!(tool, "run_command" | "run_browser")) {
        return Err(conflict());
    }
    if read && op["status"] != "succeeded" || !read && !op["result"]["process_id"].is_string() {
        return Ok(());
    }
    let inv = execution::get_invocation(db, field(op, "invocation_id")?)?;
    if matches!(inv["kind"].as_str(), Some("subagent" | "workflow")) {
        // Child results have their own ownership and delivery records. They
        // cannot silently become the primary reviewer's observations.
        return Ok(());
    }
    let rev = execution::permission_revision(db, &lease.session_id)?;
    let input = input_revision(db, &lease.run_id)?;
    let id = field(op, "id")?;
    let only =
        execution::effective_permission(db, req, lease)? == PermissionLevel::WorkspaceReadonly;
    let proof = trusted(db, lease, id, rev, only)?;
    if proof.operation != *op {
        return Err(conflict());
    }
    if inv["agent_ref"] == crate::delegations::pipeline::REVIEWER {
        return super::module::bind(db, &proof);
    }
    let pid = op["result"]["process_id"].as_str();
    let args = params![
        id,
        pid,
        lease.run_id,
        lease.generation,
        proof.actor.invocation_id,
        rev,
        input,
        proof.hash,
        req.now
    ];
    if db.execute(
        "INSERT INTO zeek_verification_evidence(operation_id,process_id,run_id,generation,invocation_id,
            permission_revision,input_revision,record_digest,created_at) VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(operation_id) DO NOTHING",args)?==0 {
        if !db.prepare_cached(
           "SELECT 1 FROM zeek_verification_evidence WHERE operation_id=? AND record_digest=?
              AND run_id=? AND generation=? AND input_revision=? AND permission_revision=?"
        )?.exists(params![id,proof.hash,lease.run_id,lease.generation,input,rev])?{return Err(conflict())}
        return Ok(())
    }
    for key in proof.artifacts.keys() {
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES('artifact',?,'operation',?,'Verification evidence')",
            [key, id],
        )?;
    }
    Ok(())
}

pub fn bind_read(db: &Connection, req: &Call, lease: &Lease, operation: &Value) -> Result<()> {
    bind(db, req, lease, operation, true)
}
pub fn bind_process(db: &Connection, req: &Call, lease: &Lease, operation: &Value) -> Result<()> {
    bind(db, req, lease, operation, false)?;
    if operation["normalized_action"]["tool"] == "run_browser" {
        crate::hyper::handoffs::record_browser(db, req, lease, operation)?;
    }
    Ok(())
}

pub(super) fn load(
    db: &Connection,
    lease: &Lease,
    input: u64,
    rev: u64,
    read_only: bool,
    reviewer: Option<&str>,
) -> Result<Vec<Trusted>> {
    let mut out = vec![];
    for (seq, id, expected) in
        identities(db, &lease.run_id, lease.generation, input, rev, reviewer)?
    {
        let mut proof = trusted(db, lease, &id, rev, read_only)?;
        if expected != proof.hash || reviewer.is_some_and(|id| id != proof.actor.invocation_id) {
            return Err(conflict());
        }
        proof.sequence = seq;
        out.push(proof);
    }
    Ok(out)
}

type Identity = (u64, String, String);

/// Include each admitted identity and its completed tool attempt. A missing
/// join must reject, rather than silently reducing the set being checked.
fn identities(
    db: &Connection,
    run: &str,
    generation: i64,
    input: u64,
    rev: u64,
    reviewer: Option<&str>,
) -> Result<Vec<Identity>> {
    let mut query=db.prepare_cached(
        "SELECT v.ordinal,v.operation_id,v.record_digest,
            CASE WHEN o.status IN ('succeeded','failed') AND a.kind='tool'
               AND a.status IN ('succeeded','failed') AND (o.status='failed' OR a.status='succeeded')
               AND json_extract(o.snapshot_json,'$.invocation_id')=v.invocation_id
               AND json_extract(a.snapshot_json,'$.status')=a.status
               AND json_extract(o.snapshot_json,'$.normalized_action.request_digest')=p.native_digest
               THEN 1 ELSE 0 END
         FROM zeek_verification_evidence v
         LEFT JOIN zeek_operations o ON o.id=v.operation_id AND o.run_id=v.run_id AND o.generation=v.generation
         LEFT JOIN zeek_effect_permits p ON p.operation_id=o.id AND p.invocation_id=v.invocation_id
            AND p.permission_revision=v.permission_revision
         LEFT JOIN zeek_attempts a ON a.id=p.attempt_id AND a.run_id=v.run_id AND a.invocation_id=p.invocation_id
         WHERE v.run_id=?1 AND v.generation=?2 AND v.input_revision=?3 AND v.permission_revision=?4
           AND ((?5 IS NOT NULL AND v.invocation_id=?5)
                OR (?5 IS NULL AND NOT EXISTS (SELECT 1 FROM zeek_invocations i WHERE i.id=v.invocation_id
                    AND json_extract(i.snapshot_json,'$.agent_ref')=?6)))
         ORDER BY v.ordinal"
    )?;
    let mut identities = vec![];
    let mut rows = query.query(params![
        run,
        generation,
        input,
        rev,
        reviewer,
        super::workflow::REVIEWER
    ])?;
    while let Some(row) = rows.next()? {
        if !row.get::<_, bool>(3)? {
            return Err(conflict());
        }
        identities.push((
            row.get::<_, u64>(0)?,
            row.get::<_, String>(1)?,
            row.get::<_, String>(2)?,
        ));
    }
    Ok(identities)
}

pub(super) fn watermark(
    db: &Connection,
    run: &str,
    generation: i64,
    input: u64,
    rev: u64,
) -> Result<(String, usize)> {
    let ids = identities(db, run, generation, input, rev, None)?;
    Ok((digest(&json!(ids)), ids.len()))
}

/// Verify the full receipt before comparing the operation. Preserve the
/// actor, action, captured range, bytes and all execution constraints.
fn read_key(db: &Connection, doc: &Value, identity: &Identity) -> Result<Option<String>> {
    let (_, id, expected) = identity;
    let mut op = effects::get(db, id)?;
    let scope = &doc["attempt"]["scope"];
    let context = &op["execution_context"];
    let parent = &doc["parent"];
    if op["normalized_action"]["tool"] != "read_file"
        || op["status"] != "succeeded"
        || op["invocation_id"] != parent["invocation_id"]
        || parent["role"] != "developer"
        || op["run_id"] != scope["run_id"]
        || op["generation"] != scope["generation"]
        || op["permission_epoch"] != scope["permission_revision"]
        || op["target"]["workspace_id"] != scope["workspace_id"]
        || context["working_copy_id"] != scope["working_copy_id"]
        || context["environment_digest"] != doc["environment_digest"]
        || context["policy_digest"] != doc["attempt"]["policy_digest"]
        || context["capture_digest"] != doc["attempt"]["capture_digest"]
        || op["result"]["operation_id"] != *id
        || !op["result"]["text"].is_string()
        || !op["result"]["artifact_id"].is_null()
    {
        return Ok(None);
    }
    if digest(&json!(["observed/1", op, null, parent, {}])) != *expected {
        return Err(conflict());
    }
    for key in ["id", "created_at", "updated_at"] {
        op[key] = Value::Null;
    }
    op["result"]["operation_id"] = Value::Null;
    Ok(Some(digest(&op)))
}

pub(super) fn matches_watermark(db: &Connection, doc: &Value) -> Result<bool> {
    let scope = &doc["attempt"]["scope"];
    let found = identities(
        db,
        field(doc, "run_id")?,
        scope["generation"].as_i64().ok_or_else(conflict)?,
        doc["input_revision"].as_u64().ok_or_else(conflict)?,
        scope["permission_revision"].as_u64().ok_or_else(conflict)?,
        None,
    )?;
    let Some(count) = doc.get("evidence_count") else {
        // Older records do not identify the original prefix.
        return Ok(doc["evidence_watermark"] == digest(&json!(found)));
    };
    let end = count
        .as_u64()
        .and_then(|n| n.try_into().ok())
        .ok_or_else(conflict)?;
    let (original, later) = found.split_at_checked(end).ok_or_else(conflict)?;
    if doc["evidence_watermark"] != digest(&json!(original)) {
        return Err(conflict());
    }
    if later.is_empty() {
        return Ok(true);
    }
    let mut repeats = BTreeSet::new();
    for entry in later {
        let Some(key) = read_key(db, doc, entry)? else {
            return Ok(false);
        };
        repeats.insert(key);
    }
    for entry in original.iter().rev() {
        if let Some(key) = read_key(db, doc, entry)? {
            repeats.remove(&key);
            if repeats.is_empty() {
                return Ok(true);
            }
        }
    }
    Ok(false)
}
