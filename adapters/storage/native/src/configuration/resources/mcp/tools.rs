//! An advertised schema does not authorize execution. Re-derive the complete
//! server, connection, job receipt and approved tool binding before each send.
use super::*;
use crate::{configuration, effects, execution};
use connections::{next, save, version};
use std::time::Duration;
use zeekagent_kernel::Lease;
use zeekagent_model_api::{Parameter, ToolDefinition};
use zeekagent_models::client::Cancellation;
use zeekagent_security::{AuthorizedAction, Effect, ProposedAction, Targets};
use zeekagent_tools::Extensions;

#[derive(Clone, PartialEq)]
pub struct McpInvocation {
    pub proposal: ProposedAction,
    pub target: Value,
    pub arguments: Value,
    pub context: Value,
    pub permission_revision: u64,
    pub read_only: bool,
    pub reusable: bool,
    timeout_seconds: u64,
}

struct Candidate {
    tool: Value,
    target: Value,
    context: Value,
    revision: u64,
    timeout: u64,
}

fn candidates(db: &Connection, lease: &Lease, needle: Option<&str>) -> Result<Vec<Candidate>> {
    let workspace = lease.workspace_id.as_deref();
    if lease.configuration["workspace_id"] != json!(workspace)
        || workspace.is_none() && lease.working_copy_id.is_some()
    {
        return Err(conflict());
    }
    if !db
        .prepare_cached("SELECT 1 FROM zeek_mcp_connections WHERE session_id=? AND status='ready'")?
        .exists([&lease.session_id])?
    {
        return Ok(vec![]);
    }
    if execution::live_permission(db, lease)?
        == zeekagent_security::PermissionLevel::WorkspaceReadonly
    {
        return Ok(vec![]);
    }
    let allowed = configuration::allowed_tools(db, &lease.configuration)?;
    if !allowed
        .iter()
        .any(|v| v.starts_with("mcp:") || v.starts_with("mcp_tool_"))
    {
        return Ok(vec![]);
    }
    let revision = execution::permission_revision(db, &lease.session_id)?;
    let servers = catalog::effective(catalog::load(db, "mcp", workspace)?.values())
        .into_iter()
        .filter(|v| {
            v["enabled"] == true
                && (workspace.is_some()
                    || connections::session_server(v, &lease.configuration["execution_mode"]))
        })
        .map(|v| Ok((field(&v, "id")?.to_owned(), v)))
        .collect::<Result<BTreeMap<_, _>>>()?;
    let mut q=db.prepare_cached("SELECT t.id,t.snapshot_json,c.snapshot_json,c.catalog_digest,j.payload_json
      FROM zeek_mcp_connections c JOIN zeek_jobs j ON j.id=c.job_id AND j.status='succeeded'
      JOIN zeek_mcp_tools t ON t.server_id=c.server_id AND t.server_version=c.server_version
      JOIN zeek_config_resources r ON t.server_id=r.id AND t.server_version=r.version
      WHERE c.session_id=?1 AND c.status='ready' AND t.deleted=0 AND (?2 IS NULL OR t.id=?2)
        AND json_extract(t.snapshot_json,'$.enabled')=1 AND json_extract(t.snapshot_json,'$.catalog_approved')=1
        AND json_extract(t.snapshot_json,'$.catalog_digest')=c.catalog_digest
        AND EXISTS(SELECT 1 FROM zeek_operations o JOIN zeek_approvals a ON a.operation_id=o.id
            WHERE o.job_id=c.job_id AND a.job_id=c.job_id AND o.status='succeeded' AND o.logical_key='connect'
             AND a.status='approved' AND json_extract(a.snapshot_json,'$.action_digest')=json_extract(o.snapshot_json,'$.action_digest'))
      ORDER BY t.id")?;
    let mut rows = q.query(params![lease.session_id, needle])?;
    let mut approved = vec![];
    let mut checked = BTreeSet::new();
    while let Some(row) = rows.next()? {
        let name: String = row.get(0)?;
        let tool: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        if !discovery::permits(&allowed, &tool)? {
            continue;
        }
        let connection: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let catalog: String = row.get(3)?;
        let payload: Value = serde_json::from_str(&row.get::<_, String>(4)?)?;
        let server_id = field(&connection, "server_id")?;
        let Some(server) = servers.get(server_id) else {
            continue;
        };
        let context = &connection["execution_context"];
        if payload["permission_revision"] != revision
            || payload["workspace_id"] != json!(workspace)
            || workspace.is_none() && context["trusted_host_mcp"] == true
            || payload["server"] != *server
            || payload["session_id"] != lease.session_id
            || payload["connection_id"] != connection["id"]
            || payload["execution_context"] != *context
            || context["mode"] != lease.configuration["execution_mode"]
            || context["working_copy_id"] != json!(lease.working_copy_id)
            || tool["id"] != name
            || tool["server_id"] != server_id
            || tool["catalog_digest"] != catalog
            // A user can connect and enable a new tool in this session while
            // the run is queued. An existing frozen choice cannot be replaced.
            || lease.configuration["mcp_catalog"].get(&name).is_some()
                && !discovery::pinned(&lease.configuration, server, &tool)?
        {
            continue;
        }
        if !checked.contains(server_id) {
            if container::verify(db, &payload).is_err() {
                continue;
            }
            let Ok(secret) = runtime::credential(db, server) else {
                continue;
            };
            if payload["credential_id"] != json!(oauth::credential_id(db, server)?)
                || json!(secret.map(|s| s.revision())) != payload["credential_revision"]
            {
                continue;
            }
            checked.insert(server_id.to_owned());
        }
        let mut target = json!({"server_id":server_id,"server_version":server["version"],"connection_id":connection["id"],
            "protocol_version":connection["protocol_version"],
            "connection_version":connection["version"],"connection_job_id":connection["job_id"],"workspace_id":workspace,
            "session_id":lease.session_id,"catalog_digest":catalog,"qualified_name":tool["qualified_name"],
            "tool_name":tool["name"],"tool_id":name,"tool_version":tool["version"],
            "credential_id":payload["credential_id"],"credential_revision":payload["credential_revision"]});
        if payload["container"].is_object() {
            target["container"] = payload["container"].clone();
            target["container"]["environment_id"] = context["environment_id"].clone();
        }
        approved.push(Candidate {
            tool,
            target,
            context: context.clone(),
            revision,
            timeout: payload["timeout_seconds"]
                .as_u64()
                .filter(|v| *v > 0)
                .ok_or_else(conflict)?,
        })
    }
    Ok(approved)
}

pub fn mcp_extensions(db: &Connection, lease: &Lease) -> Result<Extensions> {
    let mut set = Extensions::default();
    let ready = candidates(db, lease, None)?
        .into_iter()
        .map(|entry| entry.tool);
    let disconnected = discovery::disconnected(db, lease, None)?
        .into_iter()
        .map(|entry| entry.tool);
    for tool in ready.chain(disconnected) {
        let schema = zeekagent_mcp::model_schema(&tool["input_schema"]).map_err(failure)?;
        let name = field(&tool, "id")?.to_owned();
        let description = format!(
            "{}: {}",
            field(&tool, "qualified_name")?,
            tool["description"].as_str().unwrap_or("")
        );
        set.add(ToolDefinition {
            name,
            description,
            parameters: schema.as_object().cloned().ok_or_else(conflict)?,
            strict: Parameter::Omitted,
        })
        .map_err(|_| conflict())?;
    }
    Ok(set)
}

pub fn prepare_mcp(
    db: &Connection,
    lease: &Lease,
    name: &str,
    args: &Value,
) -> Result<McpInvocation> {
    ready_mcp(db, lease, name, args)?.ok_or_else(forbidden)
}

pub(super) fn ready_mcp(
    db: &Connection,
    lease: &Lease,
    name: &str,
    args: &Value,
) -> Result<Option<McpInvocation>> {
    if !args.is_object() {
        return Err(invalid("Expected MCP arguments."));
    }
    let mut matched = candidates(db, lease, Some(name))?;
    let Some(row) = matched.pop() else {
        return Ok(None);
    };
    if !matched.is_empty() {
        return Err(conflict());
    }
    let fingerprint = effects::mcp::request_digest(&row.target, args, &row.context, row.revision)?;
    let proposal = ProposedAction {
        workspace_id: effects::mcp::subject(db, lease, name)?,
        tool: name.into(),
        effect: Effect::Mcp {
            read_only: false,
            target_authorized: false,
        },
        targets: Targets::None,
        high_risk: true,
        fingerprint: hex::decode(&fingerprint[7..])
            .map_err(|_| conflict())?
            .try_into()
            .map_err(|_| conflict())?,
    };
    Ok(Some(McpInvocation {
        proposal,
        target: row.target,
        arguments: args.clone(),
        context: row.context,
        permission_revision: row.revision,
        read_only: false,
        reusable: false,
        timeout_seconds: row.timeout,
    }))
}

async fn check(
    store: &Store,
    lease: &Lease,
    id: &str,
    invocation: &McpInvocation,
    permit: Option<AuthorizedAction>,
) -> Result<()> {
    refresh(store, lease.workspace_id.as_deref(), None, "mcp").await?;
    let own = lease.clone();
    let mut req = Call::new("mcpCheck");
    req.epoch = lease.epoch.clone();
    let expected = invocation.clone();
    let operation = id.to_owned();
    store
        .write(move |db| {
            if prepare_mcp(db, &own, &expected.proposal.tool, &expected.arguments)? != expected {
                return Err(forbidden());
            }
            let current = effects::authority(db, &req, &own, &operation)?;
            if let Some(grant) = permit {
                grant
                    .consume(&current, &expected.proposal)
                    .map_err(|_| forbidden())?;
            }
            Ok(())
        })
        .await
}

async fn publish_refresh(
    store: &Store,
    lease: &Lease,
    tool: &McpInvocation,
    values: Vec<Value>,
    digest: String,
) -> Result<()> {
    let mut req = Call::new("refreshMcpTools");
    req.epoch = lease.epoch.clone();
    let current = tool.clone();
    let owner = lease.clone();
    store
        .write(move |db| {
            if prepare_mcp(db, &owner, &current.proposal.tool, &current.arguments)? != current {
                return Err(forbidden());
            }
            let target = &current.target;
            let id = field(target, "server_id")?;
            let server = active(db, owner.workspace_id.as_deref(), id)?;
            let mut row = connections::get(db, id, &owner.session_id)?.ok_or_else(conflict)?;
            catalogue::publish(db, &req, &server, &values, &digest)?;
            next(&req, &mut row)?;
            save(db, &req, version(&server)?, &row, Some(&digest))
        })
        .await
}

pub async fn invoke_mcp(
    store: &Store,
    req: &Call,
    lease: &Lease,
    invocation: McpInvocation,
    grant: AuthorizedAction,
    stop: &Cancellation,
) -> Result<Value> {
    invoke(
        store,
        req,
        lease,
        invocation,
        grant,
        stop,
        Interaction::Direct,
    )
    .await
}

pub(super) enum Interaction {
    Direct,
    Round(Option<zeekagent_mcp::elicitation::Answer>),
}

pub(super) async fn invoke(
    store: &Store,
    req: &Call,
    lease: &Lease,
    invocation: McpInvocation,
    grant: AuthorizedAction,
    stop: &Cancellation,
    resumed: Interaction,
) -> Result<Value> {
    if req.epoch != store.epoch() || lease.epoch != store.epoch() || stop.cancelled() {
        return Err(forbidden());
    }
    let target = &invocation.target;
    let name = field(target, "tool_name")?;
    let expected = field(target, "catalog_digest")?;
    let live = store.mcp.find(
        field(target, "connection_id")?,
        field(target, "connection_job_id")?,
    )?;
    let operation = grant.binding().operation_id.clone();
    let deadline = tokio::time::Instant::now() + Duration::from_secs(invocation.timeout_seconds);
    let mut session = tokio::select! {
        biased;
        _=stop.wait()=>return Err(forbidden()),
        _=live.closing.wait()=>return Err(forbidden()),
        guard=tokio::time::timeout_at(deadline,live.channel.lock())=>guard.map_err(|_|conflict())?,
    };
    if session.changed() {
        // A queued notification still permits the authorized metadata refresh
        // below. Invocation revalidates both the digest and the argument schema.
        if session.digest() != expected {
            return Err(conflict());
        }
    } else {
        session
            .accepts(expected, name, &invocation.arguments)
            .map_err(failure)?;
    }
    check(store, lease, &operation, &invocation, Some(grant)).await?;
    if let Some(id) = target["credential_id"].as_str() {
        let server_id = field(target, "server_id")?.to_owned();
        let workspace = lease.workspace_id.clone();
        let server = store
            .read(move |db| active(db, workspace.as_deref(), &server_id))
            .await?;
        if server["connection"]["auth"]["type"] == "oauth2" {
            let token = tokio::select! {
                biased;
                _=stop.wait()=>return Err(forbidden()),
                _=live.closing.wait()=>return Err(forbidden()),
                result=tokio::time::timeout_at(deadline,oauth::refresh_access(store,&server,id))=>result.map_err(|_|conflict())??
            };
            if let Some(key) = token {
                session.rotate_bearer(&key).map_err(failure)?;
            }
            check(store, lease, &operation, &invocation, None).await?;
        }
    }
    // Recheck tools/list even if a transport cannot deliver change notifications.
    // A newly discovered schema revokes the current approval before tools/call.
    let changed = tokio::select! {
        biased;
        _=stop.wait()=>return Err(forbidden()),
        _=live.closing.wait()=>return Err(forbidden()),
        data=tokio::time::timeout_at(deadline,session.refresh())=>data.map_err(|_|conflict())?.map_err(failure)?,
    };
    if changed {
        publish_refresh(
            store,
            lease,
            &invocation,
            session.tools().to_vec(),
            session.digest().to_owned(),
        )
        .await?;
        return Err(conflict());
    }
    check(store, lease, &operation, &invocation, None).await?;
    if stop.cancelled() || live.closing.cancelled() {
        return Err(forbidden());
    }
    let result = tokio::select! {
        biased;
        _=live.closing.wait()=>return Err(Error::outstanding()),
        _=stop.wait()=>{
            tokio::select! {
                biased;
                _=live.closing.wait()=>{},
                _=tokio::time::timeout(Duration::from_secs(2),
                    notifications::cancellation(store,lease,&operation,target,&mut session))=>{},
            }
            return Err(Error::outstanding());
        }
        data=tokio::time::timeout_at(deadline,async {
            if let Interaction::Round(answer)=resumed{
                session.invoke_round(expected,name,invocation.arguments.clone(),answer.as_ref()).await
            }else{
                session.invoke(expected,name,invocation.arguments.clone()).await
            }
        })=>
            data.map_err(|_|Error::outstanding())?,
    };
    let result = match result {
        Ok(value) => value,
        Err(zeekagent_mcp::Error::Rejected) => {
            return Err(Error::new(
                422,
                "tool_execution_failed",
                "The MCP tool rejected the request.",
            ));
        }
        Err(_) => return Err(Error::outstanding()),
    };
    // A revoked result must not be forwarded to the model or retried.
    check(store, lease, &operation, &invocation, None)
        .await
        .map_err(|_| Error::outstanding())?;
    Ok(result)
}
