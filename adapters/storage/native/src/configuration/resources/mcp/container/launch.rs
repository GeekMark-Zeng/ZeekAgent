//! The image, session-owned input snapshot and read/write ceiling are part
//! of the startup proposal. No host program or workspace is mounted.
use super::*;
use crate::{artifacts, effects, execution, store::ReadView};
use std::sync::Arc;
use zeekagent_kernel::JobLease;
use zeekagent_mcp::{
    Channel, Pending,
    container::{Access, Engine, File, Identity, Inputs, Pipe, Plan, Settings, Target},
};
use zeekagent_security::{AuthorizedAction, Effect, ProposedAction, Targets};
use zeroize::Zeroizing;

pub(in super::super) fn proposal(job: &JobLease) -> Result<ProposedAction> {
    let scope = &job.payload["container"];
    let read_only = scope["read_only"].as_bool().ok_or_else(forbidden)?;
    let session = field(&job.payload, "session_id")?;
    let hash = digest(&json!(["isolated-mcp/1", job.payload]))?;
    Ok(ProposedAction {
        workspace_id: job
            .workspace_id
            .clone()
            .unwrap_or_else(|| format!("session:{session}")),
        tool: "mcp_connection".into(),
        high_risk: true,
        effect: Effect::Mcp {
            read_only,
            target_authorized: false,
        },
        targets: if job.workspace_id.is_some() {
            Targets::AllInside
        } else {
            Targets::None
        },
        fingerprint: hex::decode(&hash[7..])
            .map_err(|_| conflict())?
            .try_into()
            .map_err(|_| conflict())?,
    })
}

fn identity(epoch: &str, payload: &Value, operation: &str) -> Result<Identity> {
    let environment = field(&payload["execution_context"], "environment_id")?;
    let owner = digest(&json!(["zeek-mcp-owner/1", epoch, payload["session_id"]]))?;
    Ok(Identity {
        owner: owner[7..].into(),
        operation: operation.into(),
        environment: environment.into(),
        image: field(&payload["container"], "image")?.into(),
    })
}

fn launch_record(owner: &Identity) -> Value {
    json!({"kind":"linux_container","operation_id":owner.operation,
        "environment_id":owner.environment,"owner":owner.owner,"image":owner.image})
}

/// A process restart can leave an environment between create and attach.
/// Verify both the local launch and the Engine labels before addressing it by ID.
pub(in super::super) async fn recover(store: &Store) -> Result<BTreeSet<String>> {
    let rows = store
        .read(|db| {
            let mut stmt = db.prepare_cached(
                "SELECT c.id,l.operation_id,l.identity_json,j.payload_json
             FROM zeek_mcp_launches l JOIN zeek_jobs j ON j.id=l.job_id
             JOIN zeek_mcp_connections c ON c.id=l.connection_id AND c.job_id=j.id
             JOIN zeek_operations o ON o.id=l.operation_id AND o.job_id=j.id
             WHERE json_extract(l.identity_json,'$.kind')='linux_container'
               AND c.status IN ('connecting','ready','idle','closing')
               AND j.kind='mcp_connection' AND o.logical_key='connect' AND o.run_id IS NULL
               AND c.session_id=json_extract(j.payload_json,'$.session_id')
               AND c.id=json_extract(j.payload_json,'$.connection_id')
               AND NOT EXISTS(SELECT 1 FROM zeek_history_jobs WHERE job_id=j.id AND held=1)",
            )?;
            Ok(stmt
                .query_map([], |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, String>(2)?,
                        row.get::<_, String>(3)?,
                    ))
                })?
                .collect::<rusqlite::Result<Vec<_>>>()?)
        })
        .await?;
    let mut outstanding = BTreeSet::new();
    let engine = super::engine();
    for (id, operation, record, raw) in rows {
        let payload: Value = serde_json::from_str(&raw)?;
        let owner = identity(store.epoch(), &payload, &operation)?;
        if serde_json::from_str::<Value>(&record)? != launch_record(&owner)
            || engine.remove(&owner).await.is_err()
        {
            outstanding.insert(id);
        }
    }
    Ok(outstanding)
}

struct Policy {
    view: ReadView,
    job: Arc<JobLease>,
    operation: String,
}

impl Policy {
    async fn current(&self) -> Result<()> {
        let profile = self.view.directory().to_owned();
        let job = self.job.clone();
        let operation = self.operation.clone();
        self.view.read(move|db|{
            let body=&job.payload;
            let session=field(body,"session_id")?;
            let server=&body["server"];
            let id=field(server,"id")?;
            if body["permission_revision"]!=execution::permission_revision(db,session)?
                || active(db,job.workspace_id.as_deref(),id)?!=*server
                || !db.prepare_cached(
                    "SELECT 1 FROM zeek_mcp_connections c JOIN zeek_jobs j ON c.job_id=j.id
                     JOIN zeek_operations o ON o.job_id=j.id JOIN zeek_sessions s ON s.id=c.session_id
                     LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
                     WHERE c.id=? AND c.server_id=? AND c.session_id=? AND j.id=? AND o.id=?
                       AND c.server_version=? AND o.logical_key='connect'
                       AND s.deleted_at IS NULL AND s.archived_at IS NULL
                       AND w.deleted_at IS NULL AND w.archived_at IS NULL
                       AND s.workspace_id IS ? AND s.working_copy_id IS ? AND s.execution_mode='isolated'
                       AND json_extract(c.snapshot_json,'$.execution_context.environment_id')=?
                       AND ((c.status='connecting' AND j.status='running' AND o.status='running'
                           AND j.worker_token=? AND o.claim_token=j.worker_token)
                         OR (c.status='ready' AND j.status='succeeded' AND o.status='succeeded'))
                       AND EXISTS(SELECT 1 FROM zeek_approvals a WHERE a.job_id=j.id AND a.operation_id=o.id
                           AND a.status='approved' AND json_extract(a.decision_json,'$.action_digest')=
                               json_extract(o.snapshot_json,'$.action_digest'))",
                )?.exists(params![body["connection_id"].as_str(),id,session,job.job_id,operation,
                    server["version"].as_i64(),job.workspace_id,body["execution_context"]["working_copy_id"].as_str(),
                    body["execution_context"]["environment_id"].as_str(),job.token])?{
                return Err(forbidden());
            }
            binding::verify(db,body)?;
            let mut user=Scope::load(db,&profile,None,false)?;
            user.pin_identity()?;
            let raw=user.read("config.yaml")?.ok_or_else(forbidden)?;
            let doc=yaml::parse(&raw)?;
            if json!(Settings::parse(&doc["settings"]["sandbox"]).map_err(failure)?)!=body["container"]["settings"]{
                return Err(forbidden());
            }
            let mut source=user;
            let name=field(server,"name")?;
            if let Some(workspace)=job.workspace_id.as_deref(){
                let project=Scope::load(db,&profile,Some(workspace),true)?;
                if server["source"]["scope_id"]==workspace{
                    source=project;
                }else if super::super::read(&project)?.1.contains_key(name){
                    return Err(forbidden());
                }
            }
            let entry=super::super::read(&source)?.1.remove(name).ok_or_else(forbidden)?;
            if !entry.enabled || entry.digest(name).map_err(failure)?!=server["source"]["digest"]{
                return Err(forbidden());
            }
            Ok(())
        }).await
    }
}

impl Access for Policy {
    fn check(&self) -> Pending<'_, ()> {
        Box::pin(async {
            self.current()
                .await
                .map_err(|_| zeekagent_mcp::Error::Authority)
        })
    }
    fn read<'a>(&'a self, file: &'a File) -> Pending<'a, Vec<u8>> {
        Box::pin(async move {
            let root = self.view.directory().to_owned();
            let digest = file.digest.clone();
            let size = file.byte_length;
            tokio::task::spawn_blocking(move || {
                artifacts::load_blob(&root, &digest, size, 64 * 1024 * 1024)
            })
            .await
            .map_err(|_| zeekagent_mcp::Error::Transport)?
            .map_err(|_| zeekagent_mcp::Error::Authority)
        })
    }
    fn connect<'a>(&'a self, target: &'a Target) -> Pending<'a, Box<dyn Pipe>> {
        Box::pin(async move {
            use zeekagent_mcp::Error::{Authority, Transport};
            let approved = &self.job.payload["container"]["network_targets"];
            let targets: Vec<Target> =
                serde_json::from_value(approved.clone()).map_err(|_| Authority)?;
            if !targets.contains(target) {
                return Err(Authority);
            }
            self.check().await?;
            let addresses = zeekagent_network::resolve_endpoint(
                &target.host,
                target.port,
                target.allow_private,
            )
            .await
            .map_err(|_| Authority)?;
            for address in addresses {
                self.check().await?;
                if let Ok(socket) = tokio::net::TcpStream::connect(address).await {
                    self.check().await?;
                    return Ok(Box::new(socket) as Box<dyn Pipe>);
                }
            }
            Err(Transport)
        })
    }
}

pub(in super::super) struct Prepared {
    plan: Plan,
    engine: Engine,
    inputs: Inputs,
    secrets: Zeroizing<Vec<String>>,
}

pub(in super::super) async fn prepare(store: &Store, job: &JobLease) -> Result<Prepared> {
    let owned = job.clone();
    let op = store
        .read(move |db| {
            effects::registered(db, effects::Owner::Job(&owned), "connect")?.ok_or_else(conflict)
        })
        .await?;
    let scope = &job.payload["container"];
    let config = &job.payload["server"]["connection"];
    let mut arguments = vec![field(config, "command")?.to_string()];
    arguments.extend(serde_json::from_value::<Vec<String>>(
        config["args"].clone(),
    )?);
    let plan = Plan {
        settings: Settings::parse(&scope["settings"]).map_err(failure)?,
        identity: identity(store.epoch(), &job.payload, field(&op, "id")?)?,
        read_only: scope["read_only"].as_bool().ok_or_else(forbidden)?,
        targets: serde_json::from_value(scope["network_targets"].clone())?,
        cwd: field(scope, "cwd")?.to_string(),
        arguments,
    };
    let inputs = if scope["snapshot"].is_null() {
        Inputs {
            schema_version: 1,
            ..Default::default()
        }
    } else {
        let root = store.directory().to_owned();
        let manifest = scope["snapshot"]["manifest"].clone();
        tokio::task::spawn_blocking(move || {
            let digest = field(&manifest, "digest")?;
            let size = manifest["byte_length"].as_u64().ok_or_else(forbidden)?;
            let bytes = artifacts::load_blob(&root, digest, size, 64 * 1024 * 1024)?;
            let mut inputs: Inputs = serde_json::from_slice(&bytes)?;
            inputs.directories.sort();
            Ok::<_, Error>(inputs)
        })
        .await
        .map_err(|_| Error::unavailable())??
    };
    inputs
        .validate(&plan.settings, &plan.cwd)
        .map_err(failure)?;
    let mut secrets = Zeroizing::new(vec![]);
    for (key, value) in config["env"].as_object().ok_or_else(forbidden)? {
        let reference = value
            .as_str()
            .and_then(zeekagent_mcp::reference)
            .ok_or_else(forbidden)?;
        let secret = zeekagent_credentials::environment(reference)
            .and_then(|v| v.into_token())
            .map_err(|_| failure(zeekagent_mcp::Error::Credential))?;
        secrets.push(format!("{key}={}", secret.as_str()));
    }
    let engine = super::engine();
    engine.probe(&plan).await.map_err(|_| unavailable())?;
    Ok(Prepared {
        plan,
        engine,
        inputs,
        secrets,
    })
}

pub(in super::super) async fn launch(
    store: &Store,
    job: &JobLease,
    prepared: Prepared,
    grant: AuthorizedAction,
) -> Result<Box<dyn Channel>> {
    let req = runtime::request(store);
    let owned = job.clone();
    let operation = prepared.plan.identity.operation.clone();
    let subject = operation.clone();
    let identity = launch_record(&prepared.plan.identity);
    store.write(move|db|{
        let record=runtime::approved(db,&req,&owned)?;
        let action=proposal(&owned)?;
        let current=effects::job::authority(db,&req,&owned,&subject)?;
        let op=effects::get(db,&subject)?;
        if op["status"]!="running"||op["job_id"]!=owned.job_id||record["status"]!="connecting"
            ||op["normalized_action"]["request_digest"]!=hex::encode(action.fingerprint){
            return Err(forbidden());
        }
        grant.consume(&current,&action).map_err(|_|forbidden())?;
        db.execute("INSERT INTO zeek_mcp_launches(operation_id,connection_id,job_id,launched_at,identity_json)
            VALUES(?,?,?,?,?)",params![subject,field(&record,"id")?,owned.job_id,req.now,identity.to_string()])?;
        Ok(())
    }).await?;
    let policy = Arc::new(Policy {
        view: store.view.clone(),
        job: Arc::new(job.clone()),
        operation,
    });
    prepared
        .engine
        .start(prepared.plan, prepared.inputs, prepared.secrets, policy)
        .await
        .map_err(|_| Error::outstanding())
}
