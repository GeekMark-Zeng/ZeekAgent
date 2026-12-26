//! Profile-owned connections. A dropped or restarted Store cannot transfer a
//! live transport to another profile or inherit a previous worker's authority.
use super::*;
use crate::{effects, execution, providers::McpCredential};
use connections::{context, get, next, save, version};
use std::{
    sync::{Arc, Mutex},
    time::Duration,
};
use zeekagent_kernel::JobLease;
use zeekagent_mcp::{PreparedHttp, Session};
use zeekagent_models::client::Cancellation;
use zeroize::Zeroizing;

#[derive(Default)]
pub(crate) struct McpSessions(
    Mutex<BTreeMap<String, Arc<Live>>>,
    tokio::sync::Notify,
    #[cfg(windows)] pub(in crate::configuration) std::sync::OnceLock<zeekagent_sandbox::Sandbox>,
    std::sync::OnceLock<std::net::SocketAddr>,
);

/// A request header, workspace document or provider response cannot select
/// a callback listener. Only the host can register its own bound endpoint.
pub fn install_address(store: &Store, address: std::net::SocketAddr) -> Result<()> {
    if !address.ip().is_loopback() || address.port() == 0 {
        return Err(forbidden());
    }
    if *store.mcp.address().get_or_init(|| address) != address {
        return Err(conflict());
    }
    Ok(())
}

#[cfg(windows)]
pub fn install_mcp_sandbox(store: &Store, sandbox: zeekagent_sandbox::Sandbox) -> Result<()> {
    let expected = sandbox.fingerprint().map_err(|_| forbidden())?;
    let selected = store.mcp.2.get_or_init(|| sandbox);
    if selected.fingerprint().map_err(|_| forbidden())? != expected {
        return Err(conflict());
    }
    Ok(())
}

pub(super) struct Live {
    installing: std::sync::atomic::AtomicBool,
    isolated: bool,
    listening: bool,
    pub(super) timeout_seconds: u64,
    pub(super) job: String,
    pub(super) closing: Cancellation,
    pub(super) channel: Arc<tokio::sync::Mutex<Session>>,
}

impl McpSessions {
    pub(super) fn address(&self) -> &std::sync::OnceLock<std::net::SocketAddr> {
        #[cfg(windows)]
        {
            &self.3
        }
        #[cfg(not(windows))]
        {
            &self.2
        }
    }
    pub(super) fn find(&self, id: &str, job: &str) -> Result<Arc<Live>> {
        self.0
            .lock()
            .map_err(|_| conflict())?
            .get(id)
            .filter(|item| item.job == job && !item.closing.cancelled())
            .cloned()
            .ok_or_else(conflict)
    }
    fn insert(&self, id: String, actor: Arc<Live>) -> Result<()> {
        let mut items = self.0.lock().map_err(|_| conflict())?;
        if let Some(old) = items.insert(id, actor) {
            old.closing.cancel()
        }
        self.1.notify_one();
        Ok(())
    }
    pub(super) fn remove(&self, id: &str, job: &str) -> Result<Option<Arc<Live>>> {
        let mut items = self.0.lock().map_err(|_| conflict())?;
        let item = items.remove_entry(id);
        if let Some((key, value)) = item {
            if value.job == job {
                value.closing.cancel();
                return Ok(Some(value));
            }
            items.insert(key, value);
        }
        Ok(None)
    }
    pub(crate) fn shutdown(&self) {
        if let Ok(mut map) = self.0.lock() {
            for live in std::mem::take(&mut *map).into_values() {
                live.closing.cancel()
            }
        }
    }
}

/// An empty profile does not poll SQLite. The active case coalesces any
/// burst of commits into at most one sweep per interval.
pub async fn watch_mcp(
    store: Arc<Store>,
    mut shutdown: tokio::sync::watch::Receiver<bool>,
) -> Result<()> {
    let mut changes = store.subscribe();
    let mut readers = tokio::task::JoinSet::new();
    let mut lease = tokio::time::interval(Duration::from_secs(2));
    lease.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    loop {
        if *shutdown.borrow() {
            return Ok(());
        }
        let (idle, leased, listening) = {
            let live = store.mcp.0.lock().map_err(|_| conflict())?;
            (
                live.is_empty(),
                live.values().any(|item| item.isolated),
                live.values().any(|item| item.listening),
            )
        };
        let inspect = tokio::select! {
            biased;
            done=shutdown.changed()=>{if done.is_err()||*shutdown.borrow(){return Ok(())} true},
            _=store.mcp.1.notified()=>true,
            _=lease.tick(),if leased=>true,
            event=changes.changed(),if !idle=>{if event.is_err(){return Ok(())} true},
            _=tokio::time::sleep(Duration::from_millis(150)),if listening=>false,
        };
        if inspect {
            tokio::time::sleep(Duration::from_millis(150)).await;
            if *shutdown.borrow() {
                return Ok(());
            }
            prune(&store, None).await?;
        }
        while readers.try_join_next().is_some() {}
        let live = store.mcp.0.lock().map_err(|_| conflict())?;
        for (id, actor) in live.iter() {
            if !actor.installing.load(std::sync::atomic::Ordering::Acquire)
                && !actor.closing.cancelled()
                && let Ok(mut channel) = actor.channel.clone().try_lock_owned()
                && channel.pending_notice()
            {
                readers.spawn(notifications::observe(
                    store.clone(),
                    id.clone(),
                    actor.clone(),
                    channel,
                ));
            }
        }
    }
}

/// Only explicit client requests contact a remote endpoint on close. Revoked
/// connections are discarded without sending another bearer token.
pub(in crate::configuration) async fn prune(
    store: &Store,
    explicit: Option<(String, String)>,
) -> Result<()> {
    let entries: Vec<_> = store
        .mcp
        .0
        .lock()
        .map_err(|_| conflict())?
        .iter()
        .filter(|(_, item)| !item.installing.load(std::sync::atomic::Ordering::Acquire))
        .map(|(id, item)| {
            (
                id.clone(),
                item.job.clone(),
                item.isolated
                    && item
                        .channel
                        .try_lock()
                        .is_ok_and(|session| !session.available()),
            )
        })
        .collect();
    if entries.is_empty() {
        return Ok(());
    }
    let stale=store.read(move|db|{
        let mut keys=vec![];
        let mut stmt=db.prepare_cached("SELECT 1 FROM zeek_mcp_connections c
            JOIN zeek_sessions s ON s.id=c.session_id JOIN zeek_config_resources r ON r.id=c.server_id
            JOIN zeek_jobs j ON j.id=c.job_id WHERE c.id=? AND c.job_id=? AND c.status='ready'
            AND r.version=c.server_version AND r.deleted=0 AND r.blocked=0
            AND s.permission_revision=json_extract(j.payload_json,'$.permission_revision')
            AND s.archived_at IS NULL AND s.deleted_at IS NULL
            AND (s.workspace_id IS NULL OR EXISTS(SELECT 1 FROM zeek_workspaces w
                WHERE w.id=s.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL))
            AND (json_extract(j.payload_json,'$.credential_revision') IS NULL OR EXISTS(
                SELECT 1 FROM zeek_credentials k WHERE k.id=json_extract(j.payload_json,'$.credential_id')
                AND k.version=json_extract(j.payload_json,'$.credential_revision') AND k.revoked_at IS NULL))")?;
        for (id,job,expired) in entries{
            if expired||!stmt.exists(params![id,job])?{keys.push((id,job))}
        }
        Ok(keys)
    }).await?;
    for (id, job) in stale {
        let Some(live) = store.mcp.remove(&id, &job)? else {
            continue;
        };
        let mut guard = live.channel.lock().await;
        let notify = explicit.as_ref().is_some_and(|v| v.0 == id && v.1 == job);
        if notify {
            let _ = tokio::time::timeout(Duration::from_secs(2), guard.close()).await;
        }
        let unconfirmed = guard.abort().await.is_err();
        if unconfirmed && !live.isolated {
            return Err(Error::outstanding());
        }
        drop(guard);
        let req = request(store);
        store.write(move|db|{
            let current:Option<(String,i64)>=db.query_row(
                "SELECT snapshot_json,server_version FROM zeek_mcp_connections WHERE id=? AND job_id=?
                AND status IN ('closing','ready','idle')",params![id,job],
                |r|Ok((r.get(0)?,r.get(1)?))).optional()?;
            if let Some((raw,revision))=current{
                let mut row:Value=serde_json::from_str(&raw)?;
                next(&req,&mut row)?;
                mark_closed(&mut row, unconfirmed);
                save(db,&req,revision,&row,None)?;
            }
            Ok(())
        }).await?;
        if notify && unconfirmed {
            return Err(Error::outstanding());
        }
    }
    Ok(())
}

fn mark_closed(row: &mut Value, unconfirmed: bool) {
    row["protocol_version"] = Value::Null;
    if unconfirmed {
        row["status"] = json!("failed");
        row["last_error"] = diagnostic(
            "operation_result_unknown",
            "error",
            "The previous isolated MCP container could not be verified or removed.",
            json!({}),
        );
    } else {
        row["status"] = json!("disconnected");
    }
}

pub(in crate::configuration) async fn recover(store: &Store) -> Result<()> {
    let pending=store.read(|db|Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_mcp_connections WHERE status IN ('connecting','ready','idle','closing')")?.exists([])?)).await?;
    if !pending {
        return Ok(());
    }
    let outstanding = container::recover(store).await?;
    let req = request(store);
    store
        .write(move |db| {
            let records = db
                .prepare_cached(
                    "SELECT snapshot_json,server_version FROM zeek_mcp_connections
            WHERE status IN ('connecting','ready','idle','closing')",
                )?
                .query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?)))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            for (raw, revision) in records {
                let mut value: Value = serde_json::from_str(&raw)?;
                next(&req, &mut value)?;
                let unconfirmed = outstanding.contains(field(&value, "id")?);
                mark_closed(&mut value, unconfirmed);
                save(db, &req, revision, &value, None)?;
            }
            Ok(())
        })
        .await
}

pub(super) fn credential(db: &Connection, server: &Value) -> Result<Option<McpCredential>> {
    let auth = &server["connection"]["auth"];
    if auth.is_null() || auth["type"] == "none" {
        return Ok(None);
    }
    if !matches!(auth["type"].as_str(), Some("bearer" | "oauth2")) {
        return Err(forbidden());
    }
    let id = oauth::credential_id(db, server)?.ok_or_else(forbidden)?;
    let auth = McpCredential::require(
        db,
        &id,
        server["source"]["scope_id"].as_str(),
        auth["type"] == "oauth2",
    )?;
    Ok(Some(auth))
}

pub(super) fn request(store: &Store) -> Call {
    let mut req = Call::new("mcpConnectionWorker");
    req.epoch = store.epoch().into();
    req
}

pub(super) fn approved(db: &Connection, req: &Call, lease: &JobLease) -> Result<Value> {
    execution::validate_job_lease(db, req, lease)?;
    let payload = &lease.payload;
    let server = &payload["server"];
    let session = field(payload, "session_id")?;
    let value = get(db, field(server, "id")?, session)?.ok_or_else(conflict)?;
    container::verify(db, payload)?;
    let mut submitted = value["execution_context"].clone();
    submitted["environment_id"] = Value::Null;
    if value["id"] != payload["connection_id"]
        || value["job_id"] != lease.job_id
        || value["execution_context"] != payload["execution_context"]
        || context(db, server, session, &submitted)? != submitted
        || payload["permission_revision"] != execution::permission_revision(db, session)?
        || payload["credential_id"] != json!(oauth::credential_id(db, server)?)
        || payload["credential_revision"]
            != json!(
                credential(db, server)?
                    .as_ref()
                    .map(McpCredential::revision)
            )
    {
        return Err(conflict());
    }
    Ok(value)
}

fn preflight(server: Value, secret: Option<McpCredential>) -> Result<PreparedHttp> {
    let config = &server["connection"];
    if config["transport"] == "stdio" {
        return Err(forbidden());
    }
    let token = if let Some(secret) = secret {
        let auth = secret.open()?;
        if config["auth"]["type"] == "oauth2" {
            let data = auth.expose();
            if let Some(raw) = data["expires_at"].as_str() {
                let expires = time::OffsetDateTime::parse(
                    raw,
                    &time::format_description::well_known::Rfc3339,
                )
                .map_err(|_| forbidden())?;
                if expires <= time::OffsetDateTime::now_utc() {
                    return Err(forbidden());
                }
            }
            if config["auth"]["scopes"].as_array().is_none_or(|requested| {
                requested.iter().any(|item| {
                    data["scopes"]
                        .as_array()
                        .is_none_or(|granted| !granted.contains(item))
                })
            }) {
                return Err(forbidden());
            }
            Some(Zeroizing::new(field(data, "access_token")?.to_string()))
        } else {
            Some(auth.into_token().map_err(|_| forbidden())?)
        }
    } else {
        None
    };
    let mut vars = BTreeMap::new();
    for var in zeekagent_mcp::references(config) {
        let value = zeekagent_credentials::environment(&var)
            .and_then(|v| v.into_token())
            .map_err(|_| forbidden())?;
        vars.insert(var, value);
    }
    PreparedHttp::new(config.clone(), token, vars).map_err(failure)
}

async fn execute(store: &Store, lease: &JobLease, stop: &Cancellation) -> Result<()> {
    if stop.cancelled() {
        return Err(conflict());
    }
    refresh(store, lease.workspace_id.as_deref(), None, "mcp").await?;
    container::refresh_binding(store, &lease.payload).await?;
    let isolated = lease.payload["container"].is_object();
    let pipe = if isolated {
        None
    } else {
        stdio::prepare(store, lease).await?
    };
    let proposed = if isolated {
        Some(container::proposal(lease)?)
    } else {
        pipe.as_ref().map(stdio::Pipe::proposal)
    };
    let req = request(store);
    let job = lease.clone();
    let review = store
        .write(move |db| {
            let mut row = approved(db, &req, &job)?;
            match effects::job::review(db, &req, &job, proposed)? {
                effects::job::Review::Pending(id) => {
                    execution::wait_job_approval(db, &req, &job, &[id])?;
                    Ok(None)
                }
                effects::job::Review::Denied => Err(forbidden()),
                effects::job::Review::Reconciled => {
                    // A past success has no surviving channel. The next
                    // connection must own a new reviewed startup operation.
                    if !matches!(row["status"].as_str(), Some("disconnected" | "failed")) {
                        return Err(conflict());
                    }
                    next(&req, &mut row)?;
                    row["status"] = json!("disconnected");
                    row["last_error"] = Value::Null;
                    row["protocol_version"] = Value::Null;
                    save(db, &req, version(&job.payload["server"])?, &row, None)?;
                    let receipt = json!({"kind":"mcp_connection","connection_id":row["id"],
                        "status":"disconnected"});
                    execution::complete_job(db, &req, &job, "succeeded", receipt, vec![])?;
                    Ok(None)
                }
                effects::job::Review::Ready(permit) => {
                    Ok(Some((permit, credential(db, &job.payload["server"])?)))
                }
            }
        })
        .await?;
    let Some((permit, secret)) = review else {
        return Ok(());
    };
    let server = lease.payload["server"].clone();
    let secret = if server["connection"]["auth"]["type"] == "oauth2" {
        let id = field(&lease.payload, "credential_id")?;
        oauth::refresh_access(store, &server, id).await?;
        let current = lease.clone();
        store
            .read(move |db| credential(db, &current.payload["server"]))
            .await?
    } else {
        secret
    };
    let linux = if isolated {
        Some(container::prepare(store, lease).await?)
    } else {
        None
    };
    let prepared = if pipe.is_none() && !isolated {
        Some(
            tokio::task::spawn_blocking(move || preflight(server, secret))
                .await
                .map_err(|_| Error::unavailable())??,
        )
    } else {
        None
    };
    if stop.cancelled() {
        return Err(conflict());
    }
    refresh(store, lease.workspace_id.as_deref(), None, "mcp").await?;
    container::refresh_binding(store, &lease.payload).await?;
    let req = request(store);
    let job = lease.clone();
    let (operation, grant) = store
        .write(move |db| {
            let mut row = approved(db, &req, &job)?;
            if !matches!(row["status"].as_str(), Some("disconnected" | "failed")) {
                return Err(conflict());
            }
            let operation = permit.start(db, &req, &job)?;
            next(&req, &mut row)?;
            row["status"] = json!("connecting");
            save(db, &req, version(&job.payload["server"])?, &row, None)?;
            Ok(operation)
        })
        .await?;
    let timeout = lease.payload["timeout_seconds"]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or_else(conflict)?;
    let transport = async {
        let channel = match (prepared, pipe, linux, grant) {
            (Some(http), None, None, None) => http.open().await.map_err(start_error)?,
            (None, Some(pipe), None, Some(grant)) => {
                stdio::launch(store, lease, pipe, grant).await?
            }
            (None, None, Some(plan), Some(grant)) => {
                container::launch(store, lease, plan, grant).await?
            }
            _ => return Err(conflict()),
        };
        Session::start(channel, 1024).await.map_err(start_error)
    };
    let client = tokio::select! {
        biased;
        _=stop.wait()=>return Err(Error::outstanding()),
        result=tokio::time::timeout(Duration::from_secs(timeout),transport)=>result.map_err(|_|Error::outstanding())??,
    };
    let protocol = client.protocol();
    let digest = client.digest().to_string();
    let tools = client.tools().to_owned();
    let live = Arc::new(Live {
        isolated,
        listening: client.background(),
        timeout_seconds: timeout,
        installing: true.into(),
        channel: Arc::new(tokio::sync::Mutex::new(client)),
        job: lease.job_id.clone(),
        closing: Cancellation::new(),
    });
    refresh(store, lease.workspace_id.as_deref(), None, "mcp").await?;
    let id = field(&lease.payload, "connection_id")?.to_owned();
    store.mcp.insert(id.clone(), live.clone())?;
    let req = request(store);
    let job = lease.clone();
    let done = store
        .write(move |db| {
            let mut row = approved(db, &req, &job)?;
            if row["status"] != "connecting" {
                return Err(conflict());
            }
            let server = &job.payload["server"];
            catalogue::publish(db, &req, server, &tools, &digest)?;
            next(&req, &mut row)?;
            row["status"] = json!("ready");
            row["protocol_version"] = json!(protocol);
            save(db, &req, version(server)?, &row, Some(&digest))?;
            let receipt =
                json!({"kind":"mcp_connection","connection_id":row["id"],"status":"ready"});
            effects::settle(
                db,
                &req,
                effects::Owner::Job(&job),
                field(&operation, "id")?,
                effects::Outcome::Succeeded,
                json!({"connection_id":row["id"],"catalog_digest":digest,
                "protocol_version":protocol,"tool_count":tools.len()}),
            )?;
            execution::complete_job(db, &req, &job, "succeeded", receipt, vec![])?;
            Ok(())
        })
        .await;
    live.installing
        .store(false, std::sync::atomic::Ordering::Release);
    if done.is_err() {
        store.mcp.remove(&id, &lease.job_id)?;
    } else {
        prune(store, None).await?;
    }
    done
}

fn start_error(e: zeekagent_mcp::Error) -> Error {
    if matches!(
        e,
        zeekagent_mcp::Error::Rejected | zeekagent_mcp::Error::Authority
    ) {
        failure(e)
    } else {
        Error::outstanding()
    }
}

pub async fn mcp_job(store: &Store, req: Call, lease: JobLease, stop: &Cancellation) -> Result<()> {
    if req.epoch != store.epoch() || lease.epoch != store.epoch() || lease.kind != "mcp_connection"
    {
        return Err(conflict());
    }
    let Err(error) = execute(store, &lease, stop).await else {
        return Ok(());
    };
    let cancelled = stop.cancelled();
    let req = request(store);
    store
        .write(move |db| {
            let owner = effects::Owner::Job(&lease);
            owner.validate(db, &req, true)?;
            let mut uncertain = false;
            let op = effects::registered(db, owner, "connect")?;
            if let Some(ref op) = op {
                if op["status"] == "running" {
                    uncertain = error.code == "operation_result_unknown";
                    let outcome = if uncertain {
                        effects::Outcome::Unknown
                    } else {
                        effects::Outcome::Failed
                    };
                    effects::settle(
                        db,
                        &req,
                        owner,
                        field(op, "id")?,
                        outcome,
                        json!({"code":error.code}),
                    )?;
                } else if op["status"] == "unknown" {
                    uncertain = true
                }
            }
            let reason = if lease.payload["container"].is_object()
                && error.code == "dependency_unavailable"
            {
                "The local Linux engine, installed image or required MCP guard is unavailable."
            } else {
                "The MCP connection could not be established."
            };
            let note = diagnostic(&error.code, "error", reason, json!({}));
            let body = &lease.payload;
            if let Some(mut row) = get(
                db,
                field(&body["server"], "id")?,
                field(body, "session_id")?,
            )? && row["job_id"] == lease.job_id
                && row["id"] == body["connection_id"]
            {
                next(&req, &mut row)?;
                row["last_error"] = note.clone();
                row["status"] = json!("failed");
                save(db, &req, version(&body["server"])?, &row, None)?;
            }
            let status = if uncertain {
                "recovery_required"
            } else if cancelled {
                "cancelled"
            } else {
                "failed"
            };
            execution::complete_job(db, &req, &lease, status, Value::Null, vec![note])?;
            Ok(())
        })
        .await
}
