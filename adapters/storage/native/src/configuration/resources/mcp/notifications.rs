//! A notification belongs to an existing connection. It may invalidate an
//! approval, but it cannot open another channel or authorize a tool call.
use super::*;
use crate::execution;
use connections::{get, next, save, version};
use runtime::Live;
use std::{sync::Arc, time::Duration};
use tokio::sync::OwnedMutexGuard;
use zeekagent_mcp::Session;

#[derive(Clone)]
struct Owner {
    id: String,
    job: String,
    digest: String,
}

impl Owner {
    fn current(&self, db: &Connection) -> Result<Value> {
        let raw: String = db.prepare_cached(
            "SELECT j.payload_json FROM zeek_mcp_connections c
             JOIN zeek_jobs j ON j.id=c.job_id AND j.status='succeeded' AND j.kind='mcp_connection'
             JOIN zeek_sessions s ON s.id=c.session_id
             JOIN zeek_operations o ON o.job_id=j.id AND o.logical_key='connect' AND o.status='succeeded'
             WHERE c.id=? AND c.job_id=? AND c.catalog_digest=? AND c.status='ready'
               AND c.server_id=json_extract(j.payload_json,'$.server.id')
               AND c.server_version=json_extract(j.payload_json,'$.server.version')
               AND c.id=json_extract(j.payload_json,'$.connection_id')
               AND c.session_id=json_extract(j.payload_json,'$.session_id')
               AND s.workspace_id IS json_extract(j.payload_json,'$.workspace_id')
               AND s.archived_at IS NULL AND s.deleted_at IS NULL
               AND EXISTS(SELECT 1 FROM zeek_approvals a WHERE a.job_id=j.id AND a.operation_id=o.id
                 AND a.status='approved' AND json_extract(a.snapshot_json,'$.action_digest')=
                   json_extract(o.snapshot_json,'$.action_digest'))"
        )?.query_row(params![self.id,self.job,self.digest],|row|row.get(0))
            .optional()?.ok_or_else(forbidden)?;
        let payload: Value = serde_json::from_str(&raw)?;
        let session = field(&payload, "session_id")?;
        let server = &payload["server"];
        let row = get(db, field(server, "id")?, session)?.ok_or_else(forbidden)?;
        let mut submitted = payload["execution_context"].clone();
        submitted["environment_id"] = Value::Null;
        if row["execution_context"] != payload["execution_context"]
            || connections::context(db, server, session, &submitted)? != submitted
            || payload["permission_revision"] != execution::permission_revision(db, session)?
            || payload["credential_id"] != json!(oauth::credential_id(db, server)?)
            || payload["credential_revision"]
                != json!(runtime::credential(db, server)?.map(|v| v.revision()))
        {
            return Err(forbidden());
        }
        container::verify(db, &payload)?;
        Ok(payload)
    }

    fn awaiting_receipt(&self, db: &Connection, payload: &Value) -> Result<bool> {
        Ok(db
            .prepare_cached(
                "SELECT 1 FROM zeek_runs r JOIN zeek_operations o ON o.run_id=r.id
             WHERE r.session_id=? AND o.status='running'
             AND json_extract(o.snapshot_json,'$.target.connection_id')=?",
            )?
            .exists(params![field(payload, "session_id")?, self.id])?)
    }

    async fn update(&self, store: &Store, client: &mut Session) -> Result<()> {
        let owner = self.clone();
        let scope = store
            .read(move |db| {
                let current = owner.current(db)?;
                // A response and its durable receipt are separate steps. Do not
                // invalidate a successful response in that small interval.
                Ok((!owner.awaiting_receipt(db, &current)?).then_some(current))
            })
            .await?;
        let Some(payload) = scope else {
            return Ok(());
        };
        let workspace = payload["workspace_id"].as_str();
        refresh(store, workspace, None, "mcp").await?;
        container::refresh_binding(store, &payload).await?;
        let owner = self.clone();
        let payload = store.read(move |db| owner.current(db)).await?;
        let server = &payload["server"];
        if server["connection"]["auth"]["type"] == "oauth2" {
            let credential = field(&payload, "credential_id")?;
            if let Some(token) = oauth::refresh_access(store, server, credential).await? {
                client.rotate_bearer(&token).map_err(failure)?;
            }
            let owner = self.clone();
            store.read(move |db| owner.current(db)).await?;
        }
        if !client.process_notices().await.map_err(failure)?
            || !client.refresh().await.map_err(failure)?
        {
            return Ok(());
        }
        let tools = client.tools().to_vec();
        let digest = client.digest().to_owned();
        let req = runtime::request(store);
        let owner = self.clone();
        store
            .write(move |db| {
                let payload = owner.current(db)?;
                let server = &payload["server"];
                let mut row = get(db, field(server, "id")?, field(&payload, "session_id")?)?
                    .ok_or_else(conflict)?;
                catalogue::publish(db, &req, server, &tools, &digest)?;
                next(&req, &mut row)?;
                save(db, &req, version(server)?, &row, Some(&digest))
            })
            .await
    }

    async fn lost(&self, store: &Store) -> Result<()> {
        let req = runtime::request(store);
        let owner = self.clone();
        store
            .write(move |db| {
                let state: Option<(String, i64)> = db
                    .query_row(
                        "SELECT snapshot_json,server_version FROM zeek_mcp_connections
                 WHERE id=? AND job_id=? AND status='ready' AND catalog_digest=?",
                        params![owner.id, owner.job, owner.digest],
                        |r| Ok((r.get(0)?, r.get(1)?)),
                    )
                    .optional()?;
                if let Some((raw, revision)) = state {
                    let mut row: Value = serde_json::from_str(&raw)?;
                    next(&req, &mut row)?;
                    row["status"] = json!("failed");
                    row["protocol_version"] = Value::Null;
                    row["last_error"] = diagnostic(
                        "dependency_unavailable",
                        "error",
                        "The MCP tool catalog could not be refreshed. Reconnect to review it.",
                        json!({}),
                    );
                    save(db, &req, revision, &row, None)?;
                }
                Ok(())
            })
            .await
    }
}

pub(super) async fn observe(
    store: Arc<Store>,
    id: String,
    live: Arc<Live>,
    mut channel: OwnedMutexGuard<Session>,
) {
    let owner = Owner {
        id,
        job: live.job.clone(),
        digest: channel.digest().to_owned(),
    };
    let limit = Duration::from_secs(live.timeout_seconds);
    let result = tokio::select! {
        biased;
        _ = live.closing.wait() => return,
        value = tokio::time::timeout(limit, owner.update(&store, &mut channel)) => value
    };
    if !matches!(result, Ok(Ok(()))) {
        let _ = owner.lost(&store).await;
        let _ = store.mcp.remove(&owner.id, &owner.job);
        let _ = channel.abort().await;
    }
}

/// Only cancellation of the exact running operation can use its existing
/// transport. Shutdown, expiry and revoked bindings never send a new POST.
pub(super) async fn cancellation(
    store: &Store,
    lease: &zeekagent_kernel::Lease,
    operation: &str,
    target: &Value,
    session: &mut Session,
) -> Result<()> {
    if !session.cancellable() {
        return Ok(());
    }
    let owner = Owner {
        id: field(target, "connection_id")?.to_owned(),
        job: field(target, "connection_job_id")?.to_owned(),
        digest: field(target, "catalog_digest")?.to_owned(),
    };
    refresh(store, lease.workspace_id.as_deref(), None, "mcp").await?;
    let operation = operation.to_owned();
    let lease = lease.clone();
    let target = target.clone();
    let req = runtime::request(store);
    store
        .write(move |db| {
            crate::effects::Owner::Run(&lease).validate(db, &req, true)?;
            let payload = owner.current(db)?;
            if payload["server"]["connection"]["transport"] != "sse"
                || payload["session_id"] != lease.session_id
                || !db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_operations o JOIN zeek_runs r ON o.run_id=r.id
                 JOIN zeek_mcp_tools t ON t.id=? AND t.server_id=?
                 WHERE o.id=? AND o.run_id=? AND o.generation=? AND o.claim_token=?
                   AND o.status='running' AND r.status='cancelling'
                   AND t.version=? AND t.deleted=0 AND json_extract(t.snapshot_json,'$.enabled')=1
                   AND json_extract(t.snapshot_json,'$.catalog_approved')=1
                   AND json_extract(t.snapshot_json,'$.catalog_digest')=?",
                    )?
                    .exists(params![
                        target["tool_id"].as_str(),
                        target["server_id"].as_str(),
                        operation,
                        lease.run_id,
                        lease.generation,
                        lease.token,
                        target["tool_version"].as_i64(),
                        owner.digest
                    ])?
                || crate::effects::get(db, &operation)?["target"] != target
            {
                return Err(forbidden());
            }
            Ok(())
        })
        .await?;
    session.cancel_pending().await.map_err(failure)
}
