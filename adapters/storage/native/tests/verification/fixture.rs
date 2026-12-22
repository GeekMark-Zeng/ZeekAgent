use serde_json::{Value, json};
use std::sync::Arc;
use zeekagent_security::{Effect, ProposedAction, Targets};
use zeekagent_storage::{
    Call, Error, RequestKey, Result, Store, conversations,
    effects::{self, Owner},
    execution::{self, CaptureStage, InvocationSpec, Lease, Limits},
    providers,
    rusqlite::Connection,
};
use zeekagent_verification::{bytes_digest, digest};

const SOURCE: &str = "README.md";
const BODY: &str = "Overview\r\nA review is required.\r\nNo automatic renewal.\r\n";
const QUESTION: &str = "Read README.md and check the review rule.";

struct Trial {
    store: Store,
    lease: Arc<Lease>,
    parent: String,
    snapshot: String,
    capture: String,
    project: std::path::PathBuf,
    _temp: tempfile::TempDir,
}

fn command(store: &Store, op: &str) -> Call {
    let mut req = Call::new(op);
    req.epoch = store.epoch().into();
    req
}

async fn publish(store: &Store, op: &str, body: Value) -> Result<Value> {
    let mut req = command(store, op);
    req.body = body;
    let key = RequestKey::new("POST", op, op, &req)?;
    store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await
        .map(|r| r.body)
}

async fn capture(store: &Store, lease: Option<Arc<Lease>>) -> Result<(String, String)> {
    capture_with_dirs(store, lease, &[]).await
}

async fn capture_with_dirs(
    store: &Store,
    lease: Option<Arc<Lease>>,
    dirs: &[&str],
) -> Result<(String, String)> {
    let req = command(store, "target");
    let grant = lease.clone();
    let (job, target) = store
        .write(move |db| {
            if let Some(owner) = grant {
                let target =
                    execution::capture_target(db, &req, Owner::Run(&owner), CaptureStage::Current)?;
                Ok((None, target))
            } else {
                let job = execution::claim_job(db, &req, "copy", &["working_copy"])?
                    .ok_or_else(Error::missing)?;
                let target = execution::copy_target(db, &req, &job)?;
                Ok((Some(job), target))
            }
        })
        .await?;
    let id = target.snapshot_id.clone();
    let settings = digest(&target.settings);
    let manifest = json!({"schema_version":1,"directories":dirs,"files":[
        {"path":SOURCE,"byte_length":BODY.len(),"executable":false,"digest":bytes_digest(BODY.as_bytes())}
    ]});
    let hash = digest(&manifest);
    let mut copy = execution::prepare_copy(store, target, manifest, &hash)?;
    copy.file(SOURCE, BODY.as_bytes())?;
    let copy = copy.finish()?;
    let req = command(store, "publish");
    store
        .write(move |db| {
            if let Some(lease) = lease {
                execution::complete_capture(db, &req, Owner::Run(&lease), &copy)?;
            } else {
                execution::complete_copy(db, &req, &job.unwrap(), &copy)?;
            }
            Ok(())
        })
        .await?;
    Ok((id, settings))
}

async fn with_workspace(
    goal: bool,
    mode: &str,
    permission: &str,
    check: impl AsyncFnOnce(&Trial) -> Result<()>,
) {
    with_workspace_dirs(goal, mode, permission, &[], check).await
}

async fn with_workspace_dirs(
    goal: bool,
    mode: &str,
    permission: &str,
    dirs: &[&str],
    check: impl AsyncFnOnce(&Trial) -> Result<()>,
) {
    configured_workspace(goal, mode, permission, dirs, async |_| Ok(()), check).await
}

async fn configured_workspace(
    goal: bool,
    mode: &str,
    permission: &str,
    dirs: &[&str],
    configure: impl AsyncFnOnce(&Store) -> Result<()>,
    check: impl AsyncFnOnce(&Trial) -> Result<()>,
) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("profile")).await.unwrap();
    configure(&store).await.unwrap();
    let project = temp.path().join("project");
    std::fs::create_dir(&project).unwrap();
    std::fs::write(project.join(SOURCE), BODY).unwrap();
    for path in dirs {
        std::fs::create_dir_all(project.join(path)).unwrap();
    }
    let mut req = command(&store, "createProvider");
    req.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{"name":"fixture",
         "protocol":"openai_chat","base_url":"http://127.0.0.1:9999/v1",
         "model_profiles":[{"name":"model","vision":false,"tool_calling":true,"structured_output":false,
              "context_window_tokens":32000,"max_output_tokens":4096}]}});
    store.write(move |db|{
        providers::handle(db,&req)?;
        db.execute("UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref','fixture/model')",[])?;
        Ok(())
    }).await.unwrap();
    let workspace = publish(&store, "createWorkspace", json!({"root_path":project}))
        .await
        .unwrap();
    publish(&store,"createSessionFromMessage",json!({
         "workspace_id":workspace["id"],"permission_level":permission,"execution_mode":"trusted_local",
         "verification_strategy":if goal{"goal"}else{"standard"},"harness_mode":mode,
         "input":{"content_blocks":[{"type":"text","text":QUESTION}]}
    })).await.unwrap();
    capture_with_dirs(&store, None, dirs).await.unwrap();
    let req = command(&store, "lease");
    let (lease, parent) = store
        .write(move |db| {
            let owner =
                execution::claim(db, &req, "worker", Limits::new(5))?.ok_or_else(Error::missing)?;
            let main = execution::begin_invocation(
                db,
                &req,
                &owner,
                &InvocationSpec::main("main", "fixture/model"),
            )?;
            Ok((
                Arc::new(owner),
                main.snapshot["id"].as_str().unwrap().to_owned(),
            ))
        })
        .await
        .unwrap();
    let (snapshot, config) = if dirs.is_empty() {
        capture(&store, Some(lease.clone())).await
    } else {
        capture_with_dirs(&store, Some(lease.clone()), dirs).await
    }
    .unwrap();
    let fixture = Trial {
        store,
        lease,
        parent,
        snapshot,
        capture: config,
        project,
        _temp: temp,
    };
    let result = check(&fixture).await;
    fixture.store.shutdown().await.unwrap();
    result.unwrap();
}

impl Trial {
    async fn apply<T: Send + 'static>(
        &self,
        f: impl FnOnce(&Connection, &Call, &Lease) -> Result<T> + Send + 'static,
    ) -> Result<T> {
        let req = command(&self.store, "verify");
        let lease = self.lease.clone();
        self.store.write(move |db| f(db, &req, &lease)).await
    }
}
