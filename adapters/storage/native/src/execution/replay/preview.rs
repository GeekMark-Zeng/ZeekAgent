//! Historical replay starts from the reviewed public evidence, on the
//! current files. Old leases, approval decisions and dispatches never move.
use super::{admission, conflict, guard, managed};
use crate::{
    Call, Error, Reply, RequestKey, Result, Store, artifacts,
    conversations::{self, digest},
    execution::{self, Lease, changesets, checkpoints, copies::review, field, runs::Run},
    new_id, settings,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use zeekagent_models::client::Cancellation;

fn changed() -> Error {
    conflict("The source, authority or working copy changed. Review the checkpoint again.")
}

fn rejected() -> Error {
    Error::new(
        413,
        "payload_too_large",
        "The replay exceeds the configured history limit.",
    )
}

fn checked(db: &Connection, req: &Call) -> Result<(Run, Value)> {
    let id = req.parameter("run_id").ok_or_else(Error::missing)?;
    let source = Run::load(db, id)?;
    source.check_version(req)?;
    source.check_generation(
        req.body["expected_generation"]
            .as_i64()
            .ok_or_else(changed)?,
    )?;
    guard(db, &source)?;
    let reference = &req.body["checkpoint_ref"];
    let saved = checkpoints::by_id(db, &source, field(reference, "checkpoint_id")?)?;
    if saved["reference"] != *reference
        || saved["run_id"] != source.id
        || saved["session_id"] != source.session
    {
        return Err(changed());
    }
    let session = conversations::current(db, "session", &source.session)?;
    if source
        .config
        .get("context_epoch")
        .is_some_and(|v| v != &session["context_epoch"])
        || saved["message_boundary"]
            .get("context_epoch")
            .is_some_and(|v| v != &session["context_epoch"])
    {
        return Err(conflict(
            "A context reset separates this checkpoint from the current session.",
        ));
    }
    if managed(&source) && req.operation == "resumeRun" {
        crate::hyper::retry_assignment(db, req, &source.id)?;
    }
    if req.operation == "resumeRun"
        && (req.body["expected_version"] != source.version
            || req.body["action"] != "replay"
            || req
                .body
                .get("resume_values")
                .is_some_and(|v| !v.as_object().is_some_and(|m| m.is_empty())))
    {
        return Err(Error::new(
            422,
            "invalid_request",
            "Replay requires matching versions and no resume values.",
        ));
    }
    Ok((source, saved))
}

/// SQLite's Julian-day comparison rounds timestamps to milliseconds. The
/// legacy framework recorded finer precision, so a coarse candidate can
/// still belong to a later update. Never silently unfreeze a fork version.
fn legacy_message(
    db: &Connection,
    raw: &str,
    pinned: bool,
    until: time::OffsetDateTime,
) -> Result<Option<(Value, usize)>> {
    let item: Value = serde_json::from_str(raw)?;
    let eligible = |row: &Value| -> Result<bool> {
        Ok(conversations::timestamp(field(row, "updated_at")?)? <= until)
    };
    if eligible(&item)? {
        return Ok(Some((item, raw.len())));
    }
    if pinned {
        return Ok(None);
    }
    let mut versions = db.prepare_cached(
        "SELECT snapshot_json FROM zeek_message_versions WHERE message_id=? AND version<? ORDER BY version DESC"
    )?;
    let mut rows = versions.query(params![
        field(&item, "id")?,
        item["version"].as_i64().ok_or_else(changed)?
    ])?;
    while let Some(row) = rows.next()? {
        let data = row.get_ref(0)?.as_str().map_err(|_| changed())?;
        let earlier: Value = serde_json::from_str(data)?;
        if eligible(&earlier)? {
            return Ok(Some((earlier, data.len())));
        }
    }
    Ok(None)
}

/// A live adoption appends a public user instruction to an existing turn.
/// Its receipt is an instruction, not a run input. Never promote the private
/// coordinator envelope or reconstruct text from the current goal.
fn delivered_instruction(
    db: &Connection,
    run: &Run,
    item: &Value,
    id: &str,
) -> Result<Option<Value>> {
    if !managed(run) || item["role"] != "user" || item["source_ids"] != json!([id]) {
        return Ok(None);
    }
    let task = field(&run.snapshot["execution_limit"], "work_item_id")?;
    let valid = db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_instructions h
          JOIN zeek_hyper_inputs u ON u.id=h.input_id AND u.objective_id=h.objective_id AND u.issuer_kind='user'
          JOIN zeek_messages m ON m.id=h.message_id AND m.owner_session_id=h.session_id AND m.role='user'
             AND m.status='completed' AND m.version=h.message_version AND m.content_digest=h.message_digest
             AND m.source_ids=json_array(u.id)
          WHERE h.session_id=? AND h.run_id=? AND h.work_item_id=? AND h.input_id=?
             AND m.turn_id=? AND h.message_id=? AND h.message_version=? AND h.message_digest=?"
    )?.exists(params![run.session,run.id,task,id,run.turn,field(item,"id")?,
        item["version"].as_i64(),field(item,"content_digest")?])?;
    if !valid {
        return Ok(None);
    }
    let blocks = item["content_blocks"].as_array().ok_or_else(changed)?;
    if blocks.is_empty()
        || blocks
            .iter()
            .any(|b| b["type"] != "text" || !b["text"].is_string())
    {
        return Err(changed());
    }
    let text = blocks
        .iter()
        .map(|b| json!({"type":"text","text":b["text"]}))
        .collect::<Vec<_>>();
    Ok(Some(json!({"content_blocks":text})))
}

fn additional(db: &Connection, run: &Run, item: &Value, generation: i64) -> Result<Option<Value>> {
    let Some(id) = item["source_ids"][0].as_str() else {
        return Ok(None);
    };
    let applied:Option<String>=db.prepare_cached(
        "SELECT snapshot_json FROM zeek_run_inputs WHERE id=? AND run_id=? AND status='applied'"
    )?.query_row([id,&run.id],|r|r.get(0)).optional()?;
    let Some(raw) = applied else {
        // The previous generation can have the same coarse timestamp as
        // the transfer. A fresh mandate cannot apply to a private cursor.
        if generation != run.generation {
            return Ok(None);
        }
        return delivered_instruction(db, run, item, id);
    };
    let extra: Value = serde_json::from_str(&raw)?;
    if extra["applied_generation"]
        .as_i64()
        .is_none_or(|g| g <= 0 || g > generation)
    {
        return Ok(None);
    }
    if managed(run) {
        if item["role"] != "user"
            || item["source_ids"] != json!([id])
            || extra["id"] != id
            || extra["run_id"] != run.id
            || extra["status"] != "applied"
            || !matches!(extra["kind"].as_str(), Some("answer" | "steer"))
        {
            return Err(changed());
        }
        let added = extra["input"]["content_blocks"]
            .as_array()
            .ok_or_else(changed)?;
        let shown = item["content_blocks"].as_array().ok_or_else(changed)?;
        if added.len() > shown.len()
            || added.iter().zip(shown).any(|(a, b)| {
                ["type", "text", "artifact_id"]
                    .iter()
                    .any(|key| a[*key] != b[*key])
            })
        {
            return Err(changed());
        }
    }
    Ok(Some(extra["input"].clone()))
}

fn transcript(db: &Connection, run: &Run, saved: &Value) -> Result<Value> {
    let mut input = conversations::current(db, "turn", &run.turn)?["input"].clone();
    let previous = run
        .config
        .get("replay_input_parts")
        .map(|layout| admission::replay_parts(&input, layout))
        .transpose()?
        .unwrap_or_default();
    let boundary = |data: &Value| -> Result<Value> {
        let n = data["content_blocks"].as_array().ok_or_else(changed)?.len();
        Ok(
            json!({"count":n,"attachments":data["attachments"].as_array().map(Vec::as_slice).unwrap_or_default()}),
        )
    };
    let mut parts = Vec::new();
    let settings = &settings::read(db)?["forks"];
    let mut bytes = settings["max_preview_bytes"]
        .as_u64()
        .ok_or_else(rejected)?;
    let count = settings["max_preview_messages"]
        .as_u64()
        .ok_or_else(rejected)?;
    let cut = &saved["message_boundary"];
    let at = field(saved, "created_at")?;
    let generation = saved["generation"].as_i64().ok_or_else(changed)?;
    let until = cut["version"]
        .is_null()
        .then(|| conversations::timestamp(at))
        .transpose()?;
    let mut selected=db.prepare_cached(
        "SELECT v.snapshot_json,m.turn_id,l.frozen_version IS NOT NULL FROM zeek_session_messages l
          JOIN zeek_messages m ON m.id=l.message_id
          JOIN zeek_message_versions v ON v.message_id=l.message_id AND v.version=coalesce(l.frozen_version,(
            SELECT max(p.version) FROM zeek_message_versions p WHERE p.message_id=l.message_id
              AND ((?4 IS NOT NULL AND p.search_id<=?4) OR
                  (?4 IS NULL AND julianday(json_extract(p.snapshot_json,'$.updated_at'))<=julianday(?5)))
          ))
          LEFT JOIN zeek_turns t ON m.turn_id=t.id AND t.session_id=l.session_id
          JOIN zeek_turns anchor ON anchor.id=?2 AND anchor.session_id=l.session_id
          WHERE l.session_id=?1 AND l.context_epoch=?3 AND l.context_visible=1
            AND (l.inherited_from IS NOT NULL OR t.ordinal<=anchor.ordinal)
            AND (?6 IS NULL OR l.link_seq<=?6)
            AND (t.id IS NOT ?2 OR m.invocation_id IS NULL OR EXISTS(
                SELECT 1 FROM zeek_invocations WHERE id=m.invocation_id AND run_id=?7))
            AND NOT EXISTS(SELECT 1 FROM zeek_invocations WHERE id=m.invocation_id AND parent_id IS NOT NULL)
            AND (?4 IS NULL OR json_extract(v.snapshot_json,'$.status')='completed')
          ORDER BY l.ordinal")?;
    let epoch = run.config["context_epoch"].as_i64().unwrap_or(0);
    let mut rows = selected.query(params![
        run.session,
        run.turn,
        epoch,
        cut["version"].as_i64(),
        at,
        cut["membership"].as_i64(),
        run.id
    ])?;
    let mut refs = Vec::new();
    let mut files = BTreeSet::new();
    let mut original = false;
    let mut support = Vec::new();
    while let Some(row) = rows.next()? {
        let raw = row.get_ref(0)?.as_str().map_err(|_| changed())?;
        let (item, size) = if let Some(until) = until {
            let Some((eligible, size)) = legacy_message(db, raw, row.get(2)?, until)? else {
                continue;
            };
            if eligible["status"] != "completed" {
                continue;
            }
            (eligible, size)
        } else {
            (serde_json::from_str(raw)?, raw.len())
        };
        bytes = bytes.checked_sub(size as u64).ok_or_else(rejected)?;
        if (refs.len() + support.len()) as u64 >= count {
            return Err(rejected());
        }
        let same = row.get::<_, Option<String>>(1)?.as_deref() == Some(&run.turn);
        if digest(&item["content_blocks"])? != item["content_digest"] {
            return Err(changed());
        }
        for block in item["content_blocks"].as_array().ok_or_else(changed)? {
            if let Some(id) = block["artifact_id"].as_str()
                && files.insert(id.to_owned())
            {
                artifacts::get_for_session(db, id, &run.session)?;
            }
        }
        if same && matches!(item["role"].as_str(), Some("user" | "coordinator")) {
            if !original || support.len() < previous.len() {
                if item["role"] != "user" {
                    return Err(changed());
                }
                if let Some(part) = previous.get(support.len()) {
                    let blocks = part["content_blocks"].as_array().ok_or_else(changed)?;
                    let actual = item["content_blocks"].as_array().ok_or_else(changed)?;
                    if blocks.len() > actual.len()
                        || blocks.iter().zip(actual).any(|(a, b)| {
                            ["type", "text", "artifact_id"]
                                .iter()
                                .any(|k| a[*k] != b[*k])
                        })
                    {
                        return Err(changed());
                    }
                    parts.push(boundary(part)?);
                } else if managed(run) {
                    parts.push(boundary(&input)?);
                }
                original = true;
                support.push(item["id"].clone());
                continue;
            }
            let Some(extra) = additional(db, run, &item, generation)? else {
                continue;
            };
            if managed(run) {
                parts.push(boundary(&extra)?);
            }
            for name in ["content_blocks", "attachments"] {
                let Some(add) = extra[name].as_array() else {
                    continue;
                };
                if input[name].is_null() {
                    input[name] = json!([]);
                }
                let target = input[name].as_array_mut().ok_or_else(changed)?;
                for value in add {
                    if name == "content_blocks" || !target.contains(value) {
                        target.push(value.clone());
                    }
                }
            }
            support.push(item["id"].clone());
            continue;
        }
        if !same && item["role"] == "tool" {
            continue;
        }
        refs.push(
            json!({"id":item["id"],"version":item["version"],"digest":item["content_digest"]}),
        );
    }
    if !original || support.len() < previous.len() {
        return Err(conflict("The original user input is no longer retained."));
    }
    admission::check_references(db, &input, Some(&run.session))?;
    let mut document =
        json!({"input":input,"message_sources":refs,"artifact_ids":files,"source_ids":support});
    if parts.len() > 1 {
        document["input_parts"] = json!(parts);
    }
    Ok(document)
}

fn effects(db: &Connection, id: &str) -> Result<Vec<Value>> {
    let mut rows =
        db.prepare_cached("SELECT snapshot_json FROM zeek_operations WHERE run_id=? ORDER BY id")?;
    let mut queried = rows.query([id])?;
    let mut bytes = settings::read(db)?["forks"]["max_preview_bytes"]
        .as_u64()
        .ok_or_else(rejected)?;
    let mut list = vec![];
    while let Some(row) = queried.next()? {
        let data: String = row.get(0)?;
        bytes = bytes.checked_sub(data.len() as u64).ok_or_else(rejected)?;
        list.push(serde_json::from_str(&data)?);
    }
    Ok(list)
}

fn baseline(db: &Connection, run: &Run) -> Result<Value> {
    let (Some(workspace), Some(copy)) = (&run.workspace, &run.copy) else {
        return Ok(json!({"id":null,"kind":"no_workspace","manifest":null}));
    };
    let raw:Option<String>=db.prepare_cached(
        "SELECT d.snapshot_id FROM zeek_development_baselines d JOIN zeek_snapshots s ON d.snapshot_id=s.id
          JOIN zeek_workspaces w ON w.id=s.workspace_id
          WHERE d.development_id=? AND w.id=? AND d.root_key=w.canonical_root"
    )?.query_row(params![run.config["development_id"].as_str(),workspace],|row|row.get(0)).optional()?;
    let (name, id) = if let Some(id) = raw {
        ("run_baseline", id)
    } else {
        let original:String=db.prepare_cached(
            "SELECT json_extract(snapshot_json,'$.base_snapshot_id') FROM zeek_working_copies WHERE id=? AND status='ready'"
        )?.query_row([copy],|r|r.get(0)).optional()?.ok_or_else(changed)?;
        ("copy_baseline", original)
    };
    let manifest = changesets::baseline(db, &id, workspace)?;
    Ok(json!({"id":id,"kind":name,"manifest":manifest}))
}

fn context(db: &Connection, req: &Call, run: &Run, saved: &Value) -> Result<Value> {
    let session = conversations::current(db, "session", &run.session)?;
    let management = crate::hyper::replay_boundary(db, &run.id)?;
    if management.is_null() == managed(run) {
        return Err(changed());
    }
    Ok(
        json!({"checkpoint_digest":digest(saved)?,"session_version":session["version"],
        "management":management,
        "context_epoch":session["context_epoch"],"permission_revision":execution::permission_revision(db,&run.session)?,
        "epoch":req.epoch,"configuration":run.snapshot["config_digest"],"baseline":baseline(db,run)?,
        "source_version":run.version,"generation":run.generation,"run_id":run.id,"working_copy_id":run.copy}),
    )
}

struct Plan {
    source: Value,
    record: Value,
    context: Value,
    authorization: Value,
    operations: Vec<Value>,
    capture: Option<review::Capture>,
    target: Option<Call>,
}

fn compose(db: &Connection, req: &Call, source: &Run, document: &Value) -> Result<Call> {
    let mut call = Call::new("retryTurn");
    call.path.insert("turn_id".into(), source.turn.clone());
    call.body = json!({"retry_of_run_id":source.id});
    call.epoch = req.epoch.clone();
    call.now = req.now.clone();
    let (_, mut next) = super::retry_request(db, &call)?;
    if next.operation == "createWorkflowRun" {
        crate::workflows::prepare_retry(db, &mut next)?;
    } else {
        next.body["input"] = document["input"].clone();
        next.prepared = admission::prepare(db, &next)?;
    }
    Ok(next)
}

fn load(db: &Connection, id: &str, source: &str) -> Result<(Value, Value)> {
    let (original,data):(String,String)=db.prepare_cached(
        "SELECT snapshot_json,payload_json FROM zeek_replay_previews WHERE id=? AND source_run_id=?"
    )?.query_row([id,source],|r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(Error::missing)?;
    let public: Value = serde_json::from_str(&original)?;
    let mut payload: Value = serde_json::from_str(&data)?;
    let binding = payload
        .as_object_mut()
        .and_then(|d| d.remove("seal"))
        .ok_or_else(changed)?;
    if public["id"] != id
        || public["source_run_id"] != source
        || crate::unseal(db, "replay-preview", binding.as_str().ok_or_else(changed)?)?
            != json!([digest(&public)?, digest(&payload)?])
    {
        return Err(changed());
    }
    Ok((public, payload))
}

fn plan(db: &Connection, req: &Call) -> Result<Plan> {
    let (run, saved) = checked(db, req)?;
    let identity = context(db, req, &run, &saved)?;
    let operations = effects(db, &run.id)?;
    let frozen = transcript(db, &run, &saved)?;
    let (authorization, target) = if req.operation == "resumeRun" {
        let (public, payload) = load(db, field(&req.body, "preview_id")?, &run.id)?;
        conversations::fresh(req, &public)?;
        if public["checkpoint_ref"] != saved["reference"]
            || public["impact_digest"] != req.body["impact_digest"]
            || public["source_version"] != run.version
            || payload["identity"] != identity
            || payload["transcript"] != frozen
            || public["side_effects"] != json!(operations)
        {
            return Err(changed());
        }
        (
            json!({"public":public,"payload":payload}),
            Some(compose(db, req, &run, &frozen)?),
        )
    } else if req.operation == "previewResume" {
        (json!({"transcript":frozen}), None)
    } else {
        return Err(Error::missing());
    };
    let capture = if run.copy.is_some() {
        Some(review::Capture {
            epoch: req.epoch.clone(),
            id: new_id("snapshot"),
            source: review::Source::Replay {
                continuation: false,
                run: run.id.clone(),
                version: run.version,
                generation: run.generation,
                session_revision: identity["session_version"].as_i64().ok_or_else(changed)?,
                scope: new_id("preview_scope"),
            },
        })
    } else {
        None
    };
    Ok(Plan {
        source: run.snapshot,
        record: saved,
        context: identity,
        authorization,
        operations,
        capture,
        target,
    })
}

fn pin(db: &Connection, id: &str, kind: &str, reference: &str) -> Result<()> {
    db.prepare_cached(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
          VALUES(?,?,'replay_preview',?,'Frozen replay input') ON CONFLICT DO NOTHING",
    )?
    .execute([kind, reference, id])?;
    Ok(())
}

fn preview(
    db: &Connection,
    req: &Call,
    plan: Plan,
    files: Option<review::Review>,
    entries: Vec<Value>,
) -> Result<Reply> {
    let id = new_id("replay_preview");
    let mut current = Value::Null;
    let mut manifest = Value::Null;
    if let Some(saved) = files {
        current = json!(saved.capture.id);
        manifest = saved.reference().clone();
        saved.publish(db, req, "replay_preview", &id)?;
    }
    let references = &plan.context["baseline"];
    let mut payload = json!({"identity":plan.context,"transcript":plan.authorization["transcript"],
        "manifest":manifest});
    let checkpoint = &plan.record["reference"];
    let impact =
        digest(&json!({"payload":payload,"checkpoint":checkpoint,"operations":plan.operations}))?;
    let ttl = settings::read(db)?["forks"]["preview_ttl_seconds"]
        .as_i64()
        .ok_or_else(changed)?;
    let source = field(&plan.source, "id")?;
    let public = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "preview_id":id,"side_effects":plan.operations,"file_differences":entries,"source_run_id":source,
        "source_version":plan.source["version"],"session_id":plan.source["session_id"],"checkpoint_ref":checkpoint,
        "checkpoint_generation":plan.record["generation"],"impact_digest":impact,
        "expires_at":conversations::expires(req,ttl)?,"filesystem_action":"keep_current_copy",
        "working_copy_id":plan.context["working_copy_id"],"current_snapshot_id":current,
        "comparison_snapshot_id":references["id"],"comparison_kind":references["kind"],
        "changed_paths":entries.iter().map(|item|&item["path"]).collect::<Vec<_>>(),
        "prior_operation_ids":plan.operations.iter().map(|o|&o["id"]).collect::<Vec<_>>(),
        "warnings":["Replay starts a new run. New actions can have external effects.",
            "Existing tool permits, approvals, reviews and pending questions are not transferred.",
            "The comparison uses the saved baseline and the current files. It does not roll back the directory."]});
    payload["seal"] = json!(crate::seal(
        db,
        "replay-preview",
        &json!([digest(&public)?, digest(&payload)?])
    )?);
    db.execute(
        "INSERT INTO zeek_replay_previews(id,source_run_id,expires_at,snapshot_json,payload_json)
                VALUES(?,?,?,?,?)",
        params![
            id,
            source,
            public["expires_at"].as_str(),
            public.to_string(),
            payload.to_string()
        ],
    )?;
    pin(db, &id, "checkpoint", field(checkpoint, "checkpoint_id")?)?;
    if let Some(base) = references["id"].as_str() {
        pin(db, &id, "snapshot", base)?;
    }
    let transcript = &payload["transcript"];
    let mut insert = db.prepare_cached(
        "INSERT INTO zeek_replay_sources(preview_id,message_id,version,digest)
         VALUES(?,?,?,?)",
    )?;
    for row in transcript["message_sources"]
        .as_array()
        .ok_or_else(changed)?
    {
        let msg = field(row, "id")?;
        let version = row["version"].as_i64().ok_or_else(changed)?;
        insert.execute(params![id, msg, version, field(row, "digest")?])?;
        pin(db, &id, "message_version", &format!("{msg}:{version}"))?;
    }
    for artifact in transcript["artifact_ids"].as_array().ok_or_else(changed)? {
        pin(db, &id, "artifact", artifact.as_str().ok_or_else(changed)?)?;
    }
    Ok(Reply::json(201, public).version(1))
}

fn admit(
    db: &Connection,
    req: &Call,
    run: &Run,
    plan: Plan,
    files: Option<review::Review>,
) -> Result<Reply> {
    let id = field(&req.body, "preview_id")?;
    let (public, payload) = load(db, id, &run.id)?;
    conversations::fresh(req, &public)?;
    if public != plan.authorization["public"] || payload != plan.authorization["payload"] {
        return Err(changed());
    }
    if let Some(saved) = files {
        saved.verify(db)?;
        if *saved.reference() != payload["manifest"] {
            return Err(changed());
        }
    } else if !payload["manifest"].is_null() {
        return Err(changed());
    }
    let mut next = plan.target.ok_or_else(changed)?;
    let limit = run.config["permission_level"]
        .as_str()
        .unwrap_or("workspace_readonly");
    next.prepared["replay"] = json!({"replay_preview_id":id,"replay_source_run_id":run.id,
        "replay_checkpoint_id":req.body["checkpoint_ref"]["checkpoint_id"],
        "replay_source_digest":plan.context["checkpoint_digest"],
        "permission_revision":plan.context["permission_revision"],"permission_limit":limit});
    let reply = if next.operation == "createWorkflowRun" {
        let ack = admission::admit_workflow_replay(db, &next, &run.id)?;
        crate::workflows::admit_replay(
            db,
            &next,
            &run.id,
            field(&ack.body, "run_id")?,
            &plan.record,
        )?;
        ack
    } else if managed(run) {
        let grant = crate::hyper::retry_assignment(db, req, &run.id)?;
        let transcript = &payload["transcript"];
        let index = grant.instruction_index(db, &run.id, transcript)?;
        next.prepared["replay"]["instruction_index"] = json!(index);
        if let Some(parts) = transcript.get("input_parts") {
            next.prepared["replay"]["input_parts"] = parts.clone();
        }
        let ack = admission::admit_managed(db, &next, &grant)?;
        crate::hyper::bind_replay(
            db,
            req,
            &run.id,
            &grant,
            field(&ack.body, "run_id")?,
            &payload["transcript"],
        )?;
        ack
    } else {
        conversations::handle(db, &next)?
    };
    db.execute(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
        VALUES('replay_preview',?,'run',?,'Active historical boundary')",
        [id, field(&reply.body, "run_id")?],
    )?;
    Ok(reply)
}

/// Capture current files outside the writer, then recheck the owner,
/// operation ledger, checkpoint, baseline and permission in the same commit.
pub async fn replay_request(store: &Store, mut req: Call, key: RequestKey) -> Result<Reply> {
    if req.epoch.is_empty() {
        req.epoch = store.epoch().to_owned();
    }
    if req.epoch != store.epoch() {
        return Err(changed());
    }
    let result = store
        .read(move |db| {
            if let Some(cached) = key.saved(db)? {
                return Ok(Err(cached));
            }
            let projection = plan(db, &req)?;
            Ok(Ok((req, key, projection)))
        })
        .await?;
    let (req, key, plan) = match result {
        Ok(inputs) => inputs,
        Err(reply) => return Ok(reply),
    };
    let review = if let Some(capture) = plan.capture.clone() {
        Some(review::read(store, capture, &Cancellation::new()).await?)
    } else {
        None
    };
    let (review, entries) = match review {
        Some(saved) if plan.target.is_none() => {
            let directory = store.directory().to_owned();
            let reference = plan.context["baseline"]["manifest"].clone();
            let limits = store
                .read(|db| Ok(settings::read(db)?["working_copies"].clone()))
                .await?;
            tokio::task::spawn_blocking(move || {
                let (files, _) = changesets::tree::changes(
                    &directory,
                    &reference,
                    &saved.manifest,
                    &limits,
                    None,
                    &Cancellation::new(),
                )?;
                Ok::<_, Error>((Some(saved), files))
            })
            .await
            .map_err(|_| Error::unavailable())??
        }
        other => (other, vec![]),
    };
    store
        .write(move |db| {
            if let Some(cached) = key.saved(db)? {
                return Ok(cached);
            }
            let (source, saved) = checked(db, &req)?;
            if context(db, &req, &source, &saved)? != plan.context
                || effects(db, &source.id)? != plan.operations
            {
                return Err(changed());
            }
            let result = if plan.target.is_none() {
                preview(db, &req, plan, review, entries)?
            } else {
                admit(db, &req, &source, plan, review)?
            };
            key.save(db, &result)?;
            Ok(result)
        })
        .await
}

/// Resolve a replay cursor only for its new live owner. The runtime rebuilds
/// execution state from the public projection and never reuses old permits.
pub fn replay_source(db: &Connection, req: &Call, lease: &Lease) -> Result<Option<Value>> {
    let Some(id) = lease.configuration["replay_preview_id"].as_str() else {
        return Ok(None);
    };
    execution::validate_lease(db, req, lease)?;
    let source = field(&lease.configuration, "replay_source_run_id")?;
    let run = Run::load(db, source)?;
    let (preview, payload) = load(db, id, source)?;
    let digest_expected = field(&lease.configuration, "replay_source_digest")?;
    let saved = checkpoints::by_id(
        db,
        &run,
        field(&lease.configuration, "replay_checkpoint_id")?,
    )?;
    if source == lease.run_id
        || run.session != lease.session_id
        || lease.run["origin_run_id"] != source
        || !run.status.terminal()
        || run.generation != payload["identity"]["generation"]
        || preview["checkpoint_ref"] != saved["reference"]
        || digest(&saved)? != digest_expected
        || payload["identity"]["checkpoint_digest"] != digest_expected
        || payload["identity"]["permission_revision"]
            != execution::permission_revision(db, &run.session)?
        || payload["identity"]["context_epoch"] != lease.configuration["context_epoch"]
    {
        return Err(changed());
    }
    let mut index=db.prepare_cached(
        "SELECT a.message_id,a.version,a.digest,l.ordinal FROM zeek_replay_sources a
         JOIN zeek_session_messages l ON l.message_id=a.message_id AND l.session_id=?1 AND l.context_epoch=?2
         JOIN zeek_message_versions v ON v.message_id=l.message_id AND v.version=a.version
         JOIN zeek_retention_pins p ON p.target_kind='message_version' AND p.owner_kind='replay_preview'
          AND p.owner_id=a.preview_id AND p.target_id=a.message_id||':'||a.version
         WHERE a.preview_id=?3 AND l.context_visible=1 AND (l.frozen_version IS NULL OR l.frozen_version=v.version)
           AND json_extract(v.snapshot_json,'$.content_digest')=a.digest ORDER BY l.ordinal"
    )?;
    let origin = payload["transcript"]["message_sources"]
        .as_array()
        .ok_or_else(changed)?;
    let mut references = index.query(params![
        run.session,
        lease.configuration["context_epoch"].as_i64(),
        id
    ])?;
    let mut last = 0;
    for item in origin {
        let row = references.next()?.ok_or_else(changed)?;
        let ordinal = row.get::<_, i64>(3)?;
        if ordinal <= last
            || item["id"] != row.get::<_, String>(0)?
            || item["version"] != row.get::<_, i64>(1)?
            || item["digest"] != row.get::<_, String>(2)?
        {
            return Err(changed());
        }
        last = ordinal;
    }
    if references.next()?.is_some()
        || origin.len()
            != db
                .prepare_cached("SELECT count(*) FROM zeek_replay_sources WHERE preview_id=?")?
                .query_row([id], |r| r.get::<_, usize>(0))?
    {
        return Err(changed());
    }
    Ok(Some(saved))
}
