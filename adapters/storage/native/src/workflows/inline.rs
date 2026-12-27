//! A tool call borrows the main run's queue slot. Its sealed control state
//! never overwrites the main cursor and its receipt cannot start another run.
use super::*;
use crate::{
    artifacts, delegations,
    effects::{self, Owner},
    seal, unseal,
};
use std::sync::Arc;
use zeekagent_security::PermissionLevel;

fn invokes_agent(db: &Connection, version: &str) -> Result<bool> {
    Ok(db.prepare_cached(
       "WITH RECURSIVE dependencies(id) AS (
            SELECT ?1 UNION
            SELECT json_extract(node.value,'$.version_id')
              FROM dependencies d JOIN zeek_workflow_versions v ON d.id=v.id,
                   json_each(v.dependency_json,'$.bindings') node
             WHERE json_extract(node.value,'$.node_type')='subgraph'
        ) SELECT 1 FROM dependencies d JOIN zeek_workflow_versions v ON v.id=d.id,
            json_each(v.dependency_json,'$.bindings') b WHERE json_extract(b.value,'$.node_type')='agent' LIMIT 1"
    )?.exists([version])?)
}

pub(crate) fn catalog_for_turn(
    db: &Connection,
    workspace: Option<&str>,
    single: bool,
) -> Result<Value> {
    let mut query=db.prepare_cached(
        "SELECT w.id,v.id,w.snapshot_json,v.graph_digest,json_extract(v.snapshot_json,'$.document.input_schema')
          FROM zeek_workflows w JOIN zeek_workflow_versions v ON w.id=v.workflow_id
            AND json_extract(w.snapshot_json,'$.current_version_id')=v.id
         WHERE w.owner IN ('',?) AND w.deleted=0 AND json_extract(w.snapshot_json,'$.enabled')=1
           AND w.plugin_active=1 AND v.native_digest IS NOT NULL ORDER BY w.owner,w.id")?;
    let mut rows = query.query([workspace])?;
    let mut items = vec![];
    let mut total = 0usize;
    while let Some(row) = rows.next()? {
        let version: String = row.get(1)?;
        if single && invokes_agent(db, &version)? {
            continue;
        }
        let workflow: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let inputs: Value = serde_json::from_str(&row.get::<_, String>(4)?)?;
        let item = json!({"workflow_id":row.get::<_,String>(0)?,"version_id":version,"name":workflow["name"],
            "description":workflow["description"],"compiled_graph_digest":row.get::<_,String>(3)?,"input_schema":inputs});
        total = total
            .checked_add(item.to_string().len() + 1)
            .ok_or_else(invalid)?;
        if total >= 16 * 1024 * 1024 {
            return Err(Error::new(
                413,
                "payload_too_large",
                "Too many workflow definitions to advertise.",
            ));
        }
        items.push(item);
    }
    Ok(Value::Array(items))
}

fn scope(db: &Connection, lease: &Lease, parent: &str, version: &str) -> Result<()> {
    if lease.configuration["workflow"].is_object()
        || execution::live_permission(db, lease)? == PermissionLevel::WorkspaceReadonly
        || !lease.configuration["workflow_tools"]
            .as_array()
            .is_some_and(|items| items.iter().any(|v| v["version_id"] == version))
        || !configuration::allowed_tools(db, &lease.configuration)?.contains("run_workflow")
        || lease.configuration["harness"]["mode"] == "sim" && invokes_agent(db, version)?
    {
        return Err(forbidden());
    }
    let actor = execution::get_invocation(db, parent)?;
    if actor["run_id"] != lease.run_id
        || actor["generation"] != lease.generation
        || actor["kind"] != "main_agent"
        || actor["status"] != "running"
        || !actor["parent_id"].is_null()
    {
        return Err(forbidden());
    }
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_sessions s JOIN zeek_workflows w ON w.owner IN ('',s.workspace_id)
           JOIN zeek_workflow_versions v ON v.workflow_id=w.id
         WHERE s.id=? AND s.permission_level<>'workspace_readonly' AND s.archived_at IS NULL AND s.deleted_at IS NULL
           AND v.id=? AND w.deleted=0 AND w.plugin_active=1 AND json_extract(w.snapshot_json,'$.enabled')=1"
    )?.exists([&lease.session_id,version])?{return Err(forbidden())}
    Ok(())
}

pub(super) fn stamp(
    db: &Connection,
    run: &str,
    generation: i64,
    revision: i64,
    state: &Value,
) -> Result<Option<String>> {
    if !state["inline"].is_object() {
        return Ok(None);
    }
    Ok(Some(seal(
        db,
        "workflow:tool",
        &json!([run, generation, revision, digest(state)]),
    )?))
}

fn validate_stamp(
    db: &Connection,
    run: &str,
    generation: i64,
    revision: i64,
    state: &Value,
    mac: &str,
) -> Result<()> {
    if !state["inline"].is_object()
        || unseal(db, "workflow:tool", mac)? != json!([run, generation, revision, digest(state)])
    {
        return Err(conflict());
    }
    Ok(())
}

pub(super) fn checked(db: &Connection, lease: &Lease) -> Result<Value> {
    let (revision, raw, mac): (i64, String, String) = db
        .prepare_cached(
            "SELECT revision,control_json,inline_seal FROM zeek_workflow_runs WHERE run_id=?
          AND generation=? AND inline_seal IS NOT NULL",
        )?
        .query_row(params![lease.run_id, lease.generation], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })
        .optional()?
        .ok_or_else(forbidden)?;
    let state: Value = serde_json::from_str(&raw)?;
    validate_stamp(db, &lease.run_id, lease.generation, revision, &state, &mac)?;
    let source = &state["inline"];
    scope(
        db,
        lease,
        field(source, "parent")?,
        field(source, "version_id")?,
    )?;
    if source["permission_revision"] != execution::permission_revision(db, &lease.session_id)? {
        return Err(forbidden());
    }
    Ok(state)
}

/// A model-free inline graph needs journal identities for the root and
/// tool nodes. Only the exact step in the signed control state can use one.
pub(crate) fn owns_control_step(
    db: &Connection,
    lease: &Lease,
    spec: &execution::InvocationSpec,
) -> Result<bool> {
    if spec.kind != "workflow"
        || spec.model_ref.is_some()
        || spec.agent_ref.is_some()
        || spec.task_id.is_some()
    {
        return Ok(false);
    }
    // Rechecks the frozen workflow catalog, parent, permission revision and
    // the ban on agent nodes throughout the dependency graph.
    let state = checked(db, lease)?;
    let source = &state["inline"];
    if state["root"].is_null() {
        return Ok(source["root_key"] == spec.execution_key
            && spec.parent_id.as_deref() == Some(field(source, "parent")?)
            && spec.title.as_deref() == Some(field(source, "name")?));
    }
    let pending = &state["pending"];
    Ok(spec.parent_id.is_none()
        && pending["key"] == spec.execution_key
        && spec.title.as_deref() == Some(field(pending, "node_id")?)
        && super::expected_model(db, lease, &spec.execution_key)?.is_none())
}

pub(crate) fn waiting_tool(db: &Connection, run: &str, generation: i64) -> Result<bool> {
    let row: Option<(i64, String, String)> = db
        .prepare_cached(
            "SELECT w.revision,w.control_json,w.inline_seal FROM zeek_workflow_runs w
          JOIN zeek_runs r ON w.run_id=r.id AND w.generation=r.generation
          JOIN zeek_sessions s ON s.id=r.session_id AND s.permission_level<>'workspace_readonly'
          JOIN zeek_invocations i ON i.run_id=r.id AND i.generation=w.generation
             AND i.id=json_extract(w.control_json,'$.inline.parent') AND i.status='running'
        WHERE w.run_id=? AND w.generation=? AND w.inline_seal IS NOT NULL
          AND json_type(w.control_json,'$.waiting')='object'
          AND json_extract(w.control_json,'$.inline.permission_revision')=s.permission_revision",
        )?
        .query_row(params![run, generation], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })
        .optional()?;
    let Some((revision, raw, mac)) = row else {
        return Ok(false);
    };
    validate_stamp(
        db,
        run,
        generation,
        revision,
        &serde_json::from_str(&raw)?,
        &mac,
    )?;
    Ok(true)
}

pub fn begin_tool(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    parent: &str,
    key: &str,
    args: &Value,
) -> Result<Option<Value>> {
    if db.is_autocommit() || key.trim().is_empty() || key.len() > 1024 {
        return Err(invalid());
    }
    let (permission, steered) = execution::proposal_access(db, req, lease)?;
    if permission < PermissionLevel::WorkspaceFull {
        return Err(forbidden());
    }
    ensure_fields(args, &["workflow_id", "input"])?;
    let wanted = field(args, "workflow_id")?;
    if !args["input"].is_object() {
        return Err(invalid());
    }
    let selection = lease.configuration["workflow_tools"]
        .as_array()
        .ok_or_else(forbidden)?;
    let entries = selection
        .iter()
        .filter(|v| v["workflow_id"] == wanted || v["name"] == wanted)
        .collect::<Vec<_>>();
    let [entry] = entries.as_slice() else {
        return Err(forbidden());
    };
    let version = field(entry, "version_id")?;
    scope(db, lease, parent, version)?;
    let mac = digest(&json!([
        lease.run_id,
        lease.generation,
        parent,
        key,
        args,
        entry
    ]));
    if let Some((bound, raw, auth)) = db
        .prepare_cached(
            "SELECT request_digest,result_json,receipt_seal FROM zeek_workflow_receipts
              WHERE run_id=? AND generation=? AND actor_key=?",
        )?
        .query_row(params![lease.run_id, lease.generation, key], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        })
        .optional()?
    {
        let result: Value = serde_json::from_str(&raw)?;
        if bound != mac || unseal(db, "workflow:receipt", &auth)? != json!([mac, digest(&result)]) {
            return Err(conflict());
        }
        return Ok(Some(result));
    }
    if db
        .prepare_cached("SELECT 1 FROM zeek_workflow_runs WHERE run_id=?")?
        .exists([&lease.run_id])?
    {
        let state = checked(db, lease)?;
        if state["inline"]["request"] != mac {
            return Err(conflict());
        }
        return Ok(None);
    }
    if steered
        || delegations::unsettled(db, &lease.run_id, lease.generation)?
        || delegations::constraints(db, lease)?.pending()
    {
        return Err(conflict());
    }
    let (graph, deps) = dependencies::verified(db, lease.workspace_id.as_deref(), version)?;
    if graph.fingerprint(&deps["digests"]) != entry["compiled_graph_digest"] {
        return Err(conflict());
    }
    let first = run::frame(version, &graph, args["input"].clone(), json!([]))?;
    let state = json!({"stack":[first],"next":1,"step":0,"inline":{
        "parent":parent,"key":key,"request":mac,"name":entry["name"],"version_id":version,
        "permission_revision":execution::permission_revision(db,&lease.session_id)?,
        "root_key":format!("workflow/tool/{mac}")}});
    let auth = stamp(db, &lease.run_id, lease.generation, 1, &state)?;
    db.execute("INSERT INTO zeek_workflow_runs(run_id,version_id,generation,revision,control_json,inline_seal)
         VALUES(?,?,?,1,?,?)",params![lease.run_id,version,lease.generation,state.to_string(),auth])?;
    Ok(None)
}

struct Output {
    root: String,
    step: String,
    operation: Option<String>,
    json: Vec<u8>,
    lease: Arc<Lease>,
}
fn stage(db: &Connection, req: &Call, lease: Arc<Lease>) -> Result<Option<Output>> {
    execution::validate_lease(db, req, &lease)?;
    let state = checked(db, &lease)?;
    let end = &state["result"];
    if end.is_null() {
        return Ok(None);
    }
    let root = field(&state, "root")?.to_owned();
    let operation = if end["status"] == "succeeded" {
        let plan = effects::Plan {
            key: &format!("workflow/output/{root}"),
            invocation: Some(&root),
            action: json!({"tool":"workflow_output","version_id":state["inline"]["version_id"]}),
            target: json!({"digest":digest(end)}),
            permission_epoch: execution::permission_revision(db, &lease.session_id)?,
            context: json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id}),
        };
        let op = effects::register(db, req, Owner::Run(&lease), plan)?;
        if op["status"] != "not_started" {
            return Err(Error::outstanding());
        }
        Some(field(&op, "id")?.to_owned())
    } else {
        None
    };
    Ok(Some(Output {
        root,
        operation,
        step: digest(&state),
        json: serde_json::to_vec(&end["output"])?,
        lease,
    }))
}

fn settle(
    db: &Connection,
    req: &Call,
    plan: Output,
    payload: Option<artifacts::PreparedOutput>,
) -> Result<Value> {
    let lease = &plan.lease;
    execution::validate_lease(db, req, lease)?;
    let state = checked(db, lease)?;
    if plan.step != digest(&state) || state["root"] != plan.root {
        return Err(conflict());
    }
    let owner = Owner::Run(lease);
    let mut artifacts = vec![];
    let msg = if let Some(object) = payload {
        let operation = plan.operation.as_deref().ok_or_else(conflict)?;
        effects::start(db, req, owner, &effects::get(db, operation)?)?;
        let id = object.id().to_owned();
        artifacts::attach(
            db,
            req,
            owner,
            &object,
            json!({"kind":"workflow","invocation_id":plan.root}),
        )?;
        effects::settle(
            db,
            req,
            owner,
            operation,
            effects::Outcome::Succeeded,
            json!({"artifact_id":id}),
        )?;
        artifacts.push(id);
        std::str::from_utf8(&plan.json)
            .map_err(|_| invalid())?
            .chars()
            .take(2000)
            .collect::<String>()
    } else {
        field(&state["result"], "reason")?.into()
    };
    let source = &state["inline"];
    let status = field(&state["result"], "status")?;
    let result = json!({"invocation_id":plan.root,"workflow_version_id":source["version_id"],
        "status":status,"summary":msg,"artifact_ids":artifacts,"invocation_url":format!("/api/v1/invocations/{}",plan.root)});
    execution::finish_invocation(
        db,
        req,
        lease,
        &plan.root,
        status,
        Some(&msg),
        Some(result.clone()),
    )?;
    let signature = seal(
        db,
        "workflow:receipt",
        &json!([source["request"], digest(&result)]),
    )?;
    db.execute("INSERT INTO zeek_workflow_receipts(run_id,generation,actor_key,parent_id,invocation_id,request_digest,
             result_json,receipt_seal) VALUES(?,?,?,?,?,?,?,?)",
        params![lease.run_id,lease.generation,field(source,"key")?,field(source,"parent")?,
            plan.root,field(source,"request")?,result.to_string(),signature])?;
    if db.execute("DELETE FROM zeek_workflow_runs WHERE run_id=? AND generation=? AND inline_seal IS NOT NULL",
        params![lease.run_id,lease.generation])?!=1{return Err(conflict())}
    Ok(result)
}

pub async fn finish_tool(store: &Arc<Store>, lease: Arc<Lease>) -> Result<Option<Value>> {
    let mut req = Call::new("prepareWorkflowOutput");
    req.epoch = store.epoch().to_owned();
    let Some(plan) = store.write(move |db| stage(db, &req, lease)).await? else {
        return Ok(None);
    };
    let clone = store.clone();
    let (plan, data) = tokio::task::spawn_blocking(move || {
        let data = if let Some(id) = plan.operation.as_ref() {
            Some(artifacts::prepare_output(
                &clone,
                Owner::Run(&plan.lease),
                id,
                "workflow.json",
                "application/json",
                &plan.json,
                16 * 1024 * 1024,
            )?)
        } else {
            None
        };
        Ok::<_, Error>((plan, data))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    let mut req = Call::new("publishWorkflowOutput");
    req.epoch = store.epoch().to_owned();
    store
        .write(move |db| settle(db, &req, plan, data))
        .await
        .map(Some)
}

/// A suspended, synchronous workflow has no separately scheduled worker.
/// Exclude only its authenticated root while reclaiming the parent's slot.
/// A running tool, child or reviewer still keeps the normal resume barrier.
pub(crate) fn only_suspended_root(db: &Connection, run: &str, generation: i64) -> Result<bool> {
    let saved:Option<(i64,String,String)>=db.prepare_cached(
        "SELECT w.revision,w.control_json,w.inline_seal FROM zeek_workflow_runs w
          JOIN zeek_runs r ON r.id=w.run_id AND r.generation=w.generation
          JOIN zeek_sessions s ON s.id=r.session_id AND s.permission_level<>'workspace_readonly'
          JOIN zeek_invocations p ON p.run_id=r.id AND p.generation=w.generation
             AND p.id=json_extract(w.control_json,'$.inline.parent') AND p.status='running' AND p.parent_id IS NULL
          JOIN zeek_invocations i ON i.parent_id=p.id AND i.run_id=r.id AND i.generation=w.generation
             AND i.id=json_extract(w.control_json,'$.root') AND i.status='running'
             AND i.execution_key=json_extract(w.control_json,'$.inline.root_key')
             AND json_extract(i.snapshot_json,'$.kind')='workflow'
         WHERE w.run_id=?1 AND w.generation=?2 AND w.inline_seal IS NOT NULL AND r.worker_owner IS NULL
            AND json_extract(w.control_json,'$.inline.permission_revision')=s.permission_revision
            AND NOT EXISTS(SELECT 1 FROM zeek_invocations other WHERE other.run_id=?1
                AND other.parent_id IS NOT NULL AND other.id<>i.id
                AND other.status NOT IN ('cancelled','failed','succeeded'))
            AND ((r.status='waiting_input' AND json_type(w.control_json,'$.waiting')='object')
              OR (r.status='waiting_approval' AND EXISTS(
                   SELECT 1 FROM zeek_operations o JOIN zeek_approvals a ON a.operation_id=o.id
                     AND a.status IN ('approved','rejected') WHERE o.run_id=?1 AND o.generation=?2
                     AND o.logical_key=json_extract(w.control_json,'$.pending.key')
                     AND o.status='not_started')))"
    )?.query_row(params![run,generation],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
    let Some((revision, raw, mac)) = saved else {
        return Ok(false);
    };
    validate_stamp(
        db,
        run,
        generation,
        revision,
        &serde_json::from_str(&raw)?,
        &mac,
    )?;
    Ok(true)
}
