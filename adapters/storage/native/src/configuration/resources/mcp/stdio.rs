//! The broker and all image paths are supplied by the installed service.
//! Neither a workspace declaration nor a model can provide a host binary.
use super::*;
use crate::effects;
use zeekagent_kernel::JobLease;
use zeekagent_mcp::{Channel, Pending};
use zeekagent_security::{AuthorizedAction, ProposedAction};

#[cfg(windows)]
use std::{io, time::Duration};
#[cfg(windows)]
use zeekagent_sandbox::{Access, CommandRequest, PreparedStdio, StdioSession};

pub(super) struct Pipe {
    #[cfg(windows)]
    command: PreparedStdio,
}

impl Pipe {
    pub(super) fn proposal(&self) -> ProposedAction {
        #[cfg(windows)]
        {
            self.command.action().clone()
        }
        #[cfg(not(windows))]
        {
            unreachable!("No native process backend")
        }
    }
}

#[cfg(windows)]
struct Transport(StdioSession);

#[cfg(windows)]
impl Channel for Transport {
    fn discover_first(&self) -> bool {
        true
    }
    fn background(&self) -> bool {
        true
    }
    fn try_receive(&mut self) -> zeekagent_mcp::Result<Option<Value>> {
        let Some(bytes) = self.0.poll().map_err(|_| zeekagent_mcp::Error::Transport)? else {
            return Ok(None);
        };
        let line = std::str::from_utf8(&bytes).map_err(|_| zeekagent_mcp::Error::Protocol)?;
        zeekagent_domain::strict_json(line)
            .map(Some)
            .map_err(|_| zeekagent_mcp::Error::Protocol)
    }
    fn abort(&mut self) -> Pending<'_, ()> {
        Box::pin(async move {
            self.0
                .terminate()
                .map_err(|_| zeekagent_mcp::Error::Transport)?;
            let until = tokio::time::Instant::now() + Duration::from_secs(3);
            while !self
                .0
                .stopped()
                .map_err(|_| zeekagent_mcp::Error::Transport)?
            {
                if tokio::time::Instant::now() >= until {
                    return Err(zeekagent_mcp::Error::Transport);
                }
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            Ok(())
        })
    }
    fn send(&mut self, message: Value) -> Pending<'_, ()> {
        Box::pin(async move {
            let bytes = serde_json::to_vec(&message).map_err(|_| zeekagent_mcp::Error::Protocol)?;
            self.0
                .send(bytes)
                .map_err(|_| zeekagent_mcp::Error::Transport)
        })
    }
    fn receive(&mut self) -> Pending<'_, Value> {
        Box::pin(async move {
            loop {
                if let Some(value) = self.try_receive()? {
                    return Ok(value);
                }
                tokio::time::sleep(Duration::from_millis(4)).await;
            }
        })
    }
}

pub(super) async fn prepare(store: &Store, lease: &JobLease) -> Result<Option<Pipe>> {
    let config = &lease.payload["server"]["connection"];
    if config["transport"] != "stdio" {
        return Ok(None);
    }
    if container::required(config, lease.workspace_id.as_deref()) {
        return Err(container::unavailable());
    }
    #[cfg(not(windows))]
    {
        let _ = store;
        Err(forbidden())
    }
    #[cfg(windows)]
    {
        let sandbox = store.mcp.2.get().cloned().ok_or_else(Error::unavailable)?;
        if config["env"].as_object().is_none_or(|v| !v.is_empty())
            || config["network_targets"]
                .as_array()
                .is_some_and(|v| !v.is_empty())
            || config["workspace_access"] == "workspace_full"
        {
            return Err(Error::new(
                403,
                "permission_denied",
                "The configured server requires an unavailable sandbox capability.",
            ));
        }
        let job = lease.clone();
        let profile = store.directory().to_owned();
        let scope=store.read(move|db|{
            let workspace=job.workspace_id.as_deref().ok_or_else(forbidden)?;
            if !db.prepare_cached("SELECT 1 FROM zeek_working_copies c JOIN zeek_workspaces w
                ON c.workspace_id=w.id WHERE c.session_id=? AND c.workspace_id=? AND c.id=?
                AND c.status='ready' AND json_extract(c.snapshot_json,'$.root_path')=w.canonical_root
                AND w.deleted_at IS NULL AND w.archived_at IS NULL")?
                .exists(params![job.session_id,workspace,job.payload["execution_context"]["working_copy_id"].as_str()])?{
                return Err(forbidden())
            }
            Scope::load(db,&profile,Some(workspace),false)
        }).await?;
        let contract = digest(&lease.payload)?;
        let hash: [u8; 32] = hex::decode(&contract[7..])
            .map_err(|_| conflict())?
            .try_into()
            .map_err(|_| conflict())?;
        let request = CommandRequest {
            program: field(config, "command")?.into(),
            arguments: serde_json::from_value(config["args"].clone())?,
            cwd: config["cwd"].as_str().unwrap_or(".").into(),
            access: Access::ReadOnly,
            timeout: Duration::from_secs(6 * 3600),
            output_limit: zeekagent_mcp::LIMIT,
        };
        let denied = store.directory().to_path_buf();
        let command = tokio::task::spawn_blocking(move || {
            let identity = serde_json::from_value(scope.identity)?;
            sandbox
                .workspace(
                    scope.id.as_deref().ok_or_else(forbidden)?,
                    &scope.root,
                    &[denied],
                )
                .and_then(|workspace| workspace.require_identity(identity))
                .and_then(|workspace| workspace.prepare_mcp(request, hash))
                .map_err(|_| forbidden())
        })
        .await
        .map_err(|_| Error::unavailable())??;
        Ok(Some(Pipe { command }))
    }
}

pub(super) async fn launch(
    store: &Store,
    lease: &JobLease,
    pipe: Pipe,
    grant: AuthorizedAction,
) -> Result<Box<dyn Channel>> {
    #[cfg(not(windows))]
    {
        let _ = (store, lease, pipe, grant);
        Err(forbidden())
    }
    #[cfg(windows)]
    {
        let (registered, identity) = tokio::sync::oneshot::channel();
        let (authorize, permission) = std::sync::mpsc::sync_channel(1);
        let opener = tokio::task::spawn_blocking(move || {
            pipe.command.open(
                grant,
                |record| {
                    registered
                        .send(record.clone())
                        .map_err(|_| io::Error::other("Registration cancelled."))
                },
                || {
                    permission
                        .recv_timeout(Duration::from_secs(30))
                        .map_err(|_| io::Error::other("Lease lost."))
                },
            )
        });
        let record = identity.await.map_err(|_| forbidden())?;
        let req = runtime::request(store);
        let job = lease.clone();
        let current=store.write(move|db|{
            let connection=runtime::approved(db,&req,&job)?;
            let op=effects::get(db,&record.operation_id)?;
            let auth=effects::job::authority(db,&req,&job,&record.operation_id)?;
            if op["job_id"]!=job.job_id||op["status"]!="running"||connection["status"]!="connecting"
                ||op["normalized_action"]["request_digest"]!=hex::encode(record.action_fingerprint)
                ||record.workspace_id!=auth.binding.workspace_id||record.session_id!=auth.binding.session_id
                ||record.run_id!=auth.binding.run_id||record.run_generation!=auth.binding.run_generation
                ||record.permission_revision!=auth.binding.permission_revision
                ||record.database_generation!=auth.binding.database_generation{return Err(forbidden())}
            db.execute("INSERT INTO zeek_mcp_launches(operation_id,connection_id,job_id,launched_at,identity_json)
                VALUES(?,?,?,?,?)",params![record.operation_id,field(&connection,"id")?,job.job_id,req.now,
                    serde_json::to_string(&record)?])?;
            Ok(auth)
        }).await?;
        authorize.send(current).map_err(|_| forbidden())?;
        let channel = opener
            .await
            .map_err(|_| Error::outstanding())?
            .map_err(|_| Error::outstanding())?;
        Ok(Box::new(Transport(channel)))
    }
}
