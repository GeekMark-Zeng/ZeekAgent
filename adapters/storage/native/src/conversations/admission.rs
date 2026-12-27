//! Atomic first-message admission and later turns. No model or filesystem
//! operation runs while a write transaction is held.

use std::collections::HashSet;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{
    NewMessage, append_message, conflict, current, development, digest, fields, invalid, nonempty,
    parameter, require_session, sessions, workspaces,
};
use crate::{Call, Error, Reply, Result, artifacts, emit, new_id, settings};

pub(crate) fn input(body: &Value, first: bool) -> Result<Value> {
    let mut data = body["input"].clone();
    fields(
        &data,
        &[
            "content_blocks",
            "attachments",
            "mentioned_agents",
            "selected_skill_ids",
        ],
    )?;
    for name in ["attachments", "mentioned_agents", "selected_skill_ids"] {
        if let Some(raw) = data.get(name) {
            let ids = raw
                .as_array()
                .ok_or_else(|| invalid("Resource references must be arrays."))?;
            let mut seen = HashSet::new();
            for item in ids {
                let id = item
                    .as_str()
                    .filter(|s| !s.is_empty())
                    .ok_or_else(|| invalid("Invalid resource ID."))?;
                if !seen.insert(id) {
                    return Err(invalid("Repeated input reference."));
                }
            }
            if name == "selected_skill_ids" && ids.is_empty() {
                data.as_object_mut()
                    .ok_or_else(Error::unavailable)?
                    .remove(name);
            }
        } else if name != "selected_skill_ids" {
            data[name] = json!([]);
        }
    }
    let mut meaningful = data["attachments"]
        .as_array()
        .is_some_and(|values| !values.is_empty());
    for block in data["content_blocks"]
        .as_array_mut()
        .filter(|v| !v.is_empty())
        .ok_or_else(|| invalid("Supply at least one content block."))?
    {
        match block["type"].as_str() {
            Some("text") => {
                fields(block, &["type", "text"])?;
                meaningful |= !nonempty(block, "text")?.trim().is_empty();
            }
            Some("image") => {
                fields(block, &["type", "artifact_id", "detail"])?;
                nonempty(block, "artifact_id")?;
                if block.get("detail").is_none() {
                    block["detail"] = json!("auto");
                }
                if !matches!(block["detail"].as_str(), Some("auto" | "low" | "high")) {
                    return Err(invalid("Invalid image detail."));
                }
                meaningful = true;
            }
            _ => return Err(invalid("Unknown input block.")),
        }
    }
    if first && !meaningful {
        return Err(invalid(
            "The first message must contain text or an attachment.",
        ));
    }
    Ok(data)
}

fn check_artifact(conn: &Connection, id: &str, session: Option<&str>, image: bool) -> Result<()> {
    let item = artifacts::get(conn, id)?;
    let origin = &item["origin"];
    if item["status"] != "ready"
        || origin["purpose"] != "message"
        || origin["kind"] != "upload"
        || (!origin["session_id"].is_null() && origin["session_id"].as_str() != session)
    {
        return Err(Error::new(
            403,
            "permission_denied",
            "The attachment is not available to this message.",
        ));
    }
    if image
        && !item["media_type"]
            .as_str()
            .is_some_and(|v| v.starts_with("image/"))
    {
        return Err(invalid("An image block requires an image attachment."));
    }
    Ok(())
}

pub(crate) fn check_references(
    conn: &Connection,
    data: &Value,
    session: Option<&str>,
) -> Result<()> {
    for block in data["content_blocks"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        if block["type"] == "image" {
            check_artifact(conn, nonempty(block, "artifact_id")?, session, true)?;
        }
    }
    for id in data["attachments"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        check_artifact(
            conn,
            id.as_str().ok_or_else(Error::unavailable)?,
            session,
            false,
        )?;
    }
    Ok(())
}

fn configuration(
    conn: &Connection,
    req: &Call,
    session: &Value,
    workspace: Option<&str>,
) -> Result<(Value, Option<zeekagent_models::Binding>)> {
    let agent = crate::configuration::bind_agent(conn, workspace, "zeekagent")?;
    let bindings = crate::configuration::attach(conn, workspace, &agent, &req.body["input"])?;
    let (web, sandbox_digest) = crate::configuration::admission_runtime(conn)?;
    if req.operation == "runWorkflowTurn" && req.prepared["workflow"]["primary_model"].is_null() {
        // Branches, explicit approval and directly bound tools can run without
        // a provider. Keep all workspace, identity and permission ceilings.
        let global = settings::read(conn)?;
        let level: zeekagent_security::PermissionLevel = serde_json::from_value(json!(
            sessions::permission(session.get("permission_level"))?
        ))?;
        let level = level.min(serde_json::from_value(
            agent["definition"]["permission"].clone(),
        )?);
        let mode = nonempty(session, "execution_mode")?;
        if !matches!(mode, "trusted_local" | "isolated") {
            return Err(invalid("Invalid execution mode."));
        }
        return Ok((
            json!({
               "format":"zeek.native-run/1","model_ref":null,"model_scope":null,"model_revision":null,
               "model_source_id":null,"model_binding_digest":null,"agent_binding":agent,
               "workspace_id":workspace,"permission_level":level,"execution_mode":mode,
               "selected_skills":bindings.selected,"available_skills":bindings.available,
               "template_bindings":bindings.templates,"settings_revision":global["version"],
               "context_epoch":session["context_epoch"].as_u64().unwrap_or(0),"limits":global["limits"],
               "working_copies":global["working_copies"],"context":global["context"],"pipeline":global["pipeline"],
               "memory":global["memory"],"search":global["search"],"web":web,"sandbox_digest":sandbox_digest,
               "search_binding":crate::effects::web::freeze(conn,workspace,&global["search"])?,
               "available_harness_modes":global["available_harness_modes"],
               "harness":{"mode":"standard","version":1,"source":"user"}
            }),
            None,
        ));
    }
    let requested = req
        .body
        .get("model_ref")
        .unwrap_or(&session["model_ref"])
        .as_str()
        .or_else(|| agent["definition"]["model_ref"].as_str());
    let model = settings::resolve_model(conn, workspace, requested)?;
    let key = crate::providers::model_index(conn, workspace, &model)?;
    let (scope, revision, binding): (String, i64, String) = conn.query_row(
        "SELECT scope,version,binding_json FROM zeek_model_bindings
         WHERE model_ref=?1 AND scope IN ('',?2) ORDER BY scope<>'' DESC LIMIT 1",
        params![key.as_ref(), workspace],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )?;
    let index: Value = serde_json::from_str(&binding)?;
    let selected = crate::providers::load_binding(conn, workspace, &model)?;
    if req.operation == "createTurn"
        && let Some(id) = session["id"].as_str()
    {
        crate::inference::direct::history::require_route(
            conn,
            id,
            session["context_epoch"].as_u64().unwrap_or(0),
            &selected,
        )?;
    }
    let provider = selected.source();
    if index["provider_resource_id"] != provider.id
        || index["model_ref"] != key.as_ref()
        || index["version"] != provider.version
        || u64::try_from(revision).ok() != Some(provider.version)
        || provider.workspace_id.as_deref().unwrap_or_default() != scope
    {
        return Err(conflict(
            "The selected model binding changed. Refresh and retry.",
        ));
    }
    let fingerprint = format!("sha256:{}", hex::encode(selected.fingerprint()));
    let local: Option<(i64, String)> = conn
        .query_row(
            "SELECT version,body FROM zeek_workspace_settings WHERE workspace_id=?",
            [workspace],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()?;
    let local_version = local.as_ref().map(|(version, _)| *version);
    let ws: Value = local
        .map(|(_, raw)| serde_json::from_str(&raw))
        .transpose()?
        .unwrap_or(Value::Null);
    let mut global = settings::read(conn)?;
    settings::launch().advertise(&mut global);
    for key in ["memory", "search", "context"] {
        if let Some(override_value) = ws.get(key) {
            settings::merge(&mut global[key], override_value);
        }
    }
    let (mode, source) = if let Some(v) = req.body["harness_mode"].as_str() {
        (v, "draft")
    } else if let Some(v) = ws["harness_mode"].as_str() {
        (v, "workspace")
    } else if let Some(v) = global["harness_mode"].as_str() {
        (v, "user")
    } else {
        ("standard", "default")
    };
    if !matches!(mode, "sim" | "standard") {
        return Err(invalid("Unknown harness mode."));
    }
    // Select the standard catalog before freezing a new Goal's tools.
    let mode = if req.body["verification_strategy"] == "goal" {
        "standard"
    } else {
        mode
    };
    let harness = settings::launch().select(mode, source)?;
    let mode = nonempty(&harness, "mode")?;
    let level: zeekagent_security::PermissionLevel = serde_json::from_value(json!(
        sessions::permission(session.get("permission_level"))?
    ))?;
    let level = level.min(serde_json::from_value(
        agent["definition"]["permission"].clone(),
    )?);
    let execution = nonempty(session, "execution_mode")?;
    if !matches!(execution, "trusted_local" | "isolated") {
        return Err(invalid("Invalid execution mode."));
    }
    // Freeze the binding's identity and version. The credential contents are
    // resolved by the authorized model transport at execution time.
    let extraction =
        crate::memory::extraction::target(conn, workspace, &global["memory"], &selected)?;
    let workflows = if req.operation != "runWorkflowTurn"
        && level >= zeekagent_security::PermissionLevel::WorkspaceFull
        && agent["effective_tools"]
            .as_array()
            .is_some_and(|items| items.iter().any(|v| v == "run_workflow"))
    {
        crate::workflows::catalog_for_turn(conn, workspace, mode == "sim")?
    } else {
        json!([])
    };
    let mut configuration = json!({
        "format":"zeek.native-run/1", "model_ref":model,"model_scope":scope,
        "extraction_target":extraction,"workflow_tools":workflows,
        "agent_binding":agent,"selected_skills":bindings.selected,"available_skills":bindings.available,
        "template_bindings":bindings.templates,
        "memory":global["memory"],"search":global["search"],"web":web,"sandbox_digest":sandbox_digest,
        "search_binding":crate::effects::web::freeze(conn,workspace,&global["search"])?,
        "model_revision":revision,"model_source_id":provider.id,"model_binding_digest":fingerprint,
        "workspace_id":workspace,"workspace_revision":local_version,"settings_revision":global["version"],
        "permission_level":level,"execution_mode":execution,"reasoning_effort":session["reasoning_effort"],
        "context_epoch":session["context_epoch"].as_u64().unwrap_or(0),"limits":global["limits"],
        "working_copies":global["working_copies"],"context":global["context"],"pipeline":global["pipeline"],
        "available_harness_modes":global["available_harness_modes"],
        "harness":harness
    });
    crate::verification::configured::templates::freeze(conn, &mut configuration)?;
    if req.operation != "runWorkflowTurn" {
        crate::configuration::freeze_mcp_catalog(conn, &mut configuration)?;
    }
    crate::inference::run::freeze_fallbacks(conn, workspace, &selected, &mut configuration)?;
    Ok((configuration, Some(selected)))
}

fn admission_request<'a>(conn: &Connection, req: &'a Call) -> Result<(Option<&'a str>, Value)> {
    if req.operation == "createSessionFromMessage" {
        fields(
            &req.body,
            &[
                "workspace_id",
                "input",
                "verification_strategy",
                "harness_mode",
                "execution_mode",
                "model_ref",
                "reasoning_effort",
                "permission_level",
            ],
        )?;
        if req.body.get("workspace_id").is_none()
            || !matches!(req.body["workspace_id"], Value::String(_) | Value::Null)
        {
            return Err(invalid("Supply the workspace ID or explicit null."));
        }
        Ok((None, req.body.clone()))
    } else {
        fields(
            &req.body,
            &[
                "input",
                "model_ref",
                "busy_action",
                "development_action",
                "development_id",
                "verification_policy_target",
                "verification_strategy",
                "harness_mode",
            ],
        )?;
        let id = parameter(req, "session_id")?;
        require_session(conn, id, true)?;
        Ok((Some(id), current(conn, "session", id)?))
    }
}

pub(crate) fn prepare(conn: &Connection, req: &Call) -> Result<Value> {
    let (session_id, session) = admission_request(conn, req)?;
    let data = input(&req.body, session_id.is_none())?;
    let workspace = session["workspace_id"].as_str();
    let probe = workspace
        .map(|id| workspaces::probe(conn, id, true))
        .transpose()?;
    check_references(conn, &data, session_id)?;
    let (frozen, _) = configuration(conn, req, &session, workspace)?;
    Ok(json!({
        "workspace":probe, "session_version":session["version"], "config":frozen
    }))
}

pub(super) fn check_busy(conn: &Connection, req: &Call, session: &Value) -> Result<()> {
    match req.body["busy_action"].as_str().unwrap_or("queue") {
        "queue" => return Ok(()),
        "reject" => {}
        _ => return Err(invalid("Invalid busy action.")),
    }
    let id = nonempty(session, "id")?;
    let queued:Option<String>=conn.query_row(
        "SELECT id FROM zeek_runs WHERE session_id=? AND status='queued' ORDER BY created_at,id LIMIT 1",
        [id],|r|r.get(0)
    ).optional()?;
    if queued.is_some() || !session["active_run_id"].is_null() {
        return Err(Error::new(
            409,
            "session_busy",
            "The session already has active or queued work.",
        )
        .details(json!({"active_run_id":session["active_run_id"],"queued_run_id":queued})));
    }
    Ok(())
}

fn record_turn(
    conn: &Connection,
    req: &Call,
    session: &str,
    turn: &str,
    run: &str,
    data: &Value,
    origin: Option<&str>,
) -> Result<()> {
    conn.execute(
        "INSERT INTO zeek_turns(id,version,created_at,updated_at,session_id,ordinal,status,input_json,effective_run_id)
         SELECT ?1,1,?2,?2,?3,coalesce(max(ordinal),0)+1,'queued',?4,?5 FROM zeek_turns WHERE session_id=?3",
        params![turn,req.now,session,data.to_string(),run]
    )?;
    // Keep the complete turn for retry. Only its authenticated assignment
    // message owns the mandate. Private instructions and answers remain
    // separate user messages with no copied question or tool authority.
    let replay = &req.prepared["replay"];
    let split = replay
        .get("input_parts")
        .map(|layout| replay_parts(data, layout))
        .transpose()?;
    let parts = split
        .as_deref()
        .unwrap_or_else(|| std::slice::from_ref(data));
    let anchor = match replay.get("instruction_index") {
        Some(Value::Null) => None,
        Some(index) => Some(
            index
                .as_u64()
                .filter(|i| *i < parts.len() as u64)
                .ok_or_else(Error::unavailable)?,
        ),
        None => Some(0),
    };
    for (index, part) in parts.iter().enumerate() {
        append_message(
            conn,
            req,
            NewMessage {
                session_id: session,
                turn_id: Some(turn),
                invocation_id: None,
                attempt_id: None,
                role: "user",
                agent_name: None,
                status: "completed",
                blocks: message_blocks(part)?,
                source_ids: origin
                    .filter(|_| anchor == Some(index as u64))
                    .into_iter()
                    .map(String::from)
                    .collect(),
            },
        )?;
    }
    Ok(())
}

pub(crate) fn replay_parts(data: &Value, layout: &Value) -> Result<Vec<Value>> {
    let mismatch = || conflict("The reviewed message boundaries changed.");
    let blocks = data["content_blocks"].as_array().ok_or_else(mismatch)?;
    let mut offset = 0usize;
    let mut files = HashSet::new();
    let mut parts = Vec::new();
    for part in layout.as_array().ok_or_else(mismatch)? {
        let count = part["count"]
            .as_u64()
            .and_then(|n| usize::try_from(n).ok())
            .ok_or_else(mismatch)?;
        let end = offset
            .checked_add(count)
            .filter(|end| *end <= blocks.len())
            .ok_or_else(mismatch)?;
        let attachments = part["attachments"].as_array().ok_or_else(mismatch)?;
        if count == 0 && attachments.is_empty() {
            return Err(mismatch());
        }
        for file in attachments {
            files.insert(file.as_str().ok_or_else(mismatch)?);
        }
        parts.push(json!({"content_blocks":blocks[offset..end],"attachments":attachments}));
        offset = end;
    }
    if offset != blocks.len()
        || parts.is_empty()
        || data["attachments"]
            .as_array()
            .ok_or_else(mismatch)?
            .iter()
            .any(|v| !v.as_str().is_some_and(|id| files.remove(id)))
        || !files.is_empty()
    {
        return Err(mismatch());
    }
    Ok(parts)
}

/// Preserve the explicit image representation when the same file also
/// appears in the attachment list. The caller validates access first.
pub(crate) fn message_blocks(data: &Value) -> Result<Vec<Value>> {
    let mut blocks = Vec::new();
    let mut referenced = HashSet::new();
    for source in data["content_blocks"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        let details = if source["type"] == "image" {
            referenced.insert(nonempty(source, "artifact_id")?);
            json!({"detail":source["detail"]})
        } else {
            Value::Null
        };
        blocks.push(json!({
            "type":source["type"],"block_id":new_id("block"),"text":source["text"],
            "artifact_id":source["artifact_id"],"tool_call_id":null,"tool_name":null,"data":details
        }));
    }
    for file in data["attachments"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        let id = file.as_str().ok_or_else(Error::unavailable)?;
        if referenced.insert(id) {
            blocks.push(
                json!({"type":"artifact","block_id":new_id("block"),"text":null,
               "artifact_id":id,"tool_call_id":null,"tool_name":null,"data":null}),
            );
        }
    }
    Ok(blocks)
}

fn enqueue_run(
    conn: &Connection,
    req: &Call,
    session: &str,
    turn: &str,
    run: &str,
    config: &Value,
    retry_of: Option<&str>,
) -> Result<Value> {
    let thread = new_id("thread");
    let config_id = new_id("config");
    let checksum = digest(config)?;
    let graph = "zeek-native-v1";
    let mut snapshot = json!({
        "id":run,"version":1,"created_at":req.now,"updated_at":req.now,"session_id":session,
        "turn_id":turn,"thread_id":thread,"status":"queued","generation":1,"workflow_version_id":config["workflow"]["version_id"],
        "development_id":config["development_id"],"config_digest":checksum,"graph_version":graph,
        "harness_mode":config["harness"]["mode"],"harness_mode_source":config["harness"]["source"],
        "elapsed_ms":0,"checkpoint_ref":null,"checkpoint_sync":"unverified",
        "pending_input_ids":[],"pending_approval_ids":[],"origin_run_id":config["replay_source_run_id"],
        "retry_of_run_id":retry_of,
        "usage":{"estimated":false,"source":"unavailable","input_tokens":null,
            "output_tokens":null,"total_tokens":null,"cost_amount":null,"currency":null},"phases":[]
    });
    if let Some(limit) = config.get("execution_limit") {
        snapshot["execution_limit"] = limit.clone();
    }
    conn.execute(
        "INSERT INTO zeek_config_snapshots(id,digest,snapshot_json,created_at) VALUES(?,?,?,?)",
        params![config_id, checksum, config.to_string(), req.now],
    )?;
    conn.execute(
        "INSERT INTO zeek_graph_threads(thread_id,session_id,graph_version,config_digest,status)
         VALUES(?,?,?,?,'queued')",
        params![thread, session, graph, checksum],
    )?;
    conn.execute(
        "INSERT INTO zeek_runs(id,version,created_at,updated_at,session_id,turn_id,thread_id,config_snapshot_id,
            generation,status,snapshot_json) VALUES(?1,1,?2,?2,?3,?4,?5,?6,1,'queued',?7)",
        params![run,req.now,session,turn,thread,config_id,snapshot.to_string()]
    )?;
    emit(
        conn,
        req,
        "run.created",
        json!({"status":"queued","version":1}),
        json!({"session_id":session,"turn_id":turn,"run_id":run,"generation":1}),
    )?;
    Ok(json!({
        "turn_id":turn,"run_id":run,"status":"queued","generation":1,"version":1,
        "links":{"run":format!("/api/v1/runs/{run}"),"events":format!("/api/v1/events?run_id={run}")}
    }))
}

pub(super) fn prepare_direct(db: &Connection, req: &mut Call) -> Result<Value> {
    let owned = crate::hyper::continuation(db, req)?;
    if let Some(model) = owned["model_ref"].as_str() {
        req.body["model_ref"] = json!(model);
    }
    let mut doc = prepare(db, req)?;
    doc["continued_assignment"] = owned;
    if let Some(mut ticket) = req.prepared.get("relationship").cloned() {
        ticket["body"] = json!(digest(&req.body)?);
        doc["relationship"] = ticket;
    }
    Ok(doc)
}

pub(super) fn admit(conn: &Connection, req: &Call) -> Result<Reply> {
    if req.operation == "createTurn" {
        super::routing::consume(conn, req)?;
        let owned = crate::hyper::continuation(conn, req)?;
        if req.prepared["continued_assignment"] != owned {
            return Err(conflict("The current work assignment changed."));
        }
        if let Some(source) = owned["source"].as_str() {
            let grant = crate::hyper::retry_assignment(conn, req, source)?;
            let reply = admit_turn(conn, req, Some(&grant), None)?;
            crate::hyper::bind_continuation(
                conn,
                req,
                source,
                &grant,
                nonempty(&reply.body, "run_id")?,
            )?;
            return Ok(reply);
        }
    }
    admit_turn(conn, req, None, None)
}

/// Only the coordinator can construct a validated assignment. Public calls
/// cannot supply a mandate through either the request or its prepared data.
pub(crate) fn admit_managed(
    conn: &Connection,
    req: &Call,
    assignment: &crate::hyper::Assignment,
) -> Result<Reply> {
    admit_turn(conn, req, Some(assignment), None)
}

pub(crate) fn retry(
    conn: &Connection,
    req: &Call,
    turn: &str,
    source: &str,
    managed: Option<&crate::hyper::Assignment>,
) -> Result<Reply> {
    admit_turn(conn, req, managed, Some((turn, source)))
}

fn admit_turn(
    conn: &Connection,
    req: &Call,
    managed: Option<&crate::hyper::Assignment>,
    retry_of: Option<(&str, &str)>,
) -> Result<Reply> {
    let (existing, seed) = admission_request(conn, req)?;
    let workspace = seed["workspace_id"].as_str();
    let data = input(&req.body, existing.is_none())?;
    if let Some(id) = workspace {
        workspaces::check_probe(conn, id, &req.prepared["workspace"], true)?;
    }
    check_references(conn, &data, existing)?;
    let (mut frozen, selected) = configuration(conn, req, &seed, workspace)?;
    if req.prepared["config"] != frozen || req.prepared["session_version"] != seed["version"] {
        return Err(conflict(
            "The session or execution settings changed during admission.",
        ));
    }
    let text = data["content_blocks"]
        .as_array()
        .ok_or_else(Error::unavailable)?
        .iter()
        .filter_map(|block| block["text"].as_str())
        .collect::<Vec<_>>()
        .join("\n");
    let session = if existing.is_none() {
        let mut title = text
            .split_whitespace()
            .collect::<Vec<_>>()
            .join(" ")
            .chars()
            .take(80)
            .collect::<String>();
        if title.is_empty() {
            title = "Image or attachment conversation".into();
        }
        sessions::insert(conn, req, &title)?
    } else {
        check_busy(conn, req, &seed)?;
        seed
    };
    let id = nonempty(&session, "id")?;
    let run = new_id("run");
    let turn = retry_of
        .map(|(id, _)| id.to_owned())
        .unwrap_or_else(|| new_id("turn"));
    let assignment = development::route(conn, req, id, &run, &frozen, &text)?;
    if assignment.harness["mode"] == "sim"
        && frozen["template_bindings"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
    {
        return Err(
            Error::new(403, "permission_denied", "Sim uses one development agent.")
                .details(json!({"reason":"sim_single_agent"})),
        );
    }
    frozen["development_id"] = json!(assignment.id);
    frozen["development_epoch"] = json!(assignment.epoch);
    frozen["harness"] = assignment.harness;
    frozen["verification_policy"] = assignment.policy;
    frozen["working_copy_id"] = session["working_copy_id"].clone();
    frozen["workspace_identity"] = req.prepared["workspace"]["identity"].clone();
    if let Some(replay) = req.prepared.get("replay") {
        if existing.is_none() || retry_of.is_some() || !replay.is_object() {
            return Err(conflict("The reviewed input does not belong to this turn."));
        }
        for key in [
            "replay_preview_id",
            "replay_source_run_id",
            "replay_checkpoint_id",
            "replay_source_digest",
        ] {
            frozen[key] = json!(nonempty(replay, key)?);
        }
        frozen["replay_permission_revision"] = replay["permission_revision"].clone();
        if let Some(layout) = replay.get("input_parts") {
            frozen["replay_input_parts"] = layout.clone();
        }
        let current: zeekagent_security::PermissionLevel =
            serde_json::from_value(frozen["permission_level"].clone())?;
        let old: zeekagent_security::PermissionLevel =
            serde_json::from_value(replay["permission_limit"].clone())?;
        frozen["permission_level"] = json!(current.min(old));
    }
    if let Some(grant) = managed {
        grant.bind(conn, id, &mut frozen)?;
    }
    // A staged work item can override or reset a session's default effort.
    // Validate the final pair before any run or title request can be committed.
    if let Some(binding) = selected {
        crate::providers::with_effort(binding, &frozen["reasoning_effort"])?;
    }
    if let Some(replay) = req.prepared.get("replay") {
        crate::execution::legacy::restrict_replay(
            conn,
            nonempty(replay, "replay_source_run_id")?,
            id,
            &mut frozen,
        )?;
    } else if let Some((_, previous)) = retry_of {
        // Retrying an imported turn or any of its descendants cannot
        // turn a read-only historical ceiling into today's wider grant.
        crate::execution::legacy::restrict_replay(conn, previous, id, &mut frozen)?;
    }
    if req.operation == "runWorkflowTurn" {
        frozen["workflow"] = req.prepared["workflow"].clone();
        frozen["task_scope_required"] = json!(false);
    }
    if let Some((_, previous)) = retry_of {
        if conn.execute("UPDATE zeek_turns SET effective_run_id=?1,status='queued',version=version+1,updated_at=?2
               WHERE id=?3 AND session_id=?4 AND status IN ('completed','cancelled','failed')
                 AND EXISTS(SELECT 1 FROM zeek_runs WHERE id=?5 AND turn_id=?3 AND session_id=?4
                      AND status IN ('succeeded','failed','cancelled'))",
           params![run,req.now,turn,id,previous])?!=1{return Err(conflict("The original turn cannot be retried."));}
    } else {
        let source = if req.prepared["continued_assignment"].is_object() {
            None
        } else {
            managed.map(|scope| scope.origin()).transpose()?
        };
        record_turn(conn, req, id, &turn, &run, &data, source)?;
    }
    if managed.is_some() {
        crate::inference::direct::history::record(conn, id, &turn, &frozen)?;
    }
    let mut accepted = enqueue_run(
        conn,
        req,
        id,
        &turn,
        &run,
        &frozen,
        retry_of.map(|(_, id)| id),
    )?;
    if assignment.selected {
        accepted["harness_selection_applied"] = json!(true);
    }
    if existing.is_some() {
        return Ok(Reply::json(202, accepted)
            .version(1)
            .location(format!("/api/v1/runs/{run}")));
    }
    if managed.is_some() {
        return Ok(Reply::json(201, json!({"session":session,"run":accepted})));
    }
    let title_job = crate::execution::enqueue_job(
        conn,
        req,
        "session_title",
        json!({
            "request":req.body,"session_id":id,"workspace_id":session["workspace_id"],"configuration":frozen
        }),
        "restart",
        Some(&run),
    )?;
    Ok(Reply::json(
        201,
        json!({"session":session,"run":accepted,"title_job_id":title_job["job_id"]}),
    )
    .version(1)
    .location(format!("/api/v1/sessions/{id}")))
}

fn workflow_turn(req: &Call, binding: &Value) -> Result<Call> {
    let mut call = Call::new("runWorkflowTurn");
    call.epoch = req.epoch.clone();
    call.now = req.now.clone();
    call.path.insert(
        "session_id".into(),
        nonempty(&req.body, "session_id")?.to_string(),
    );
    call.body = json!({"input":{"content_blocks":[{"type":"text","text":format!(
        "Run workflow {} with input {}",nonempty(binding,"name")?,binding["input"])}]},
        "development_action":"new","harness_mode":"standard",
        "busy_action":req.body.get("busy_action").cloned().unwrap_or_else(||json!("queue")),
        "model_ref":binding["primary_model"]["model_ref"]});
    call.prepared = json!({"workflow":binding});
    Ok(call)
}

/// Internal workflow admission shares normal session availability, snapshot
/// identity, generation, live permission and development ownership checks.
pub(crate) fn prepare_workflow(db: &Connection, req: &Call, binding: &Value) -> Result<Value> {
    let turn = workflow_turn(req, binding)?;
    let mut prepared = prepare(db, &turn)?;
    prepared["workflow"] = binding.clone();
    Ok(prepared)
}

pub(crate) fn admit_workflow(db: &Connection, req: &Call) -> Result<Reply> {
    let mut turn = workflow_turn(req, &req.prepared["workflow"])?;
    turn.prepared = req.prepared.clone();
    admit(db, &turn)
}

pub(crate) fn admit_workflow_retry(
    db: &Connection,
    req: &Call,
    turn_id: &str,
    source_id: &str,
) -> Result<Reply> {
    let mut turn = workflow_turn(req, &req.prepared["workflow"])?;
    turn.prepared = req.prepared.clone();
    let dev: String = db.query_row(
        "SELECT development_id FROM zeek_development_executions WHERE run_id=?",
        [source_id],
        |r| r.get(0),
    )?;
    turn.body["development_action"] = json!("continue");
    turn.body["development_id"] = json!(dev);
    retry(db, &turn, turn_id, source_id, None)
}

pub(crate) fn admit_workflow_replay(db: &Connection, req: &Call, source: &str) -> Result<Reply> {
    let mut turn = workflow_turn(req, &req.prepared["workflow"])?;
    turn.prepared = req.prepared.clone();
    let dev: String = db.query_row(
        "SELECT development_id FROM zeek_development_executions WHERE run_id=?",
        [source],
        |r| r.get(0),
    )?;
    turn.body["development_action"] = json!("continue");
    turn.body["development_id"] = json!(dev);
    admit(db, &turn)
}
