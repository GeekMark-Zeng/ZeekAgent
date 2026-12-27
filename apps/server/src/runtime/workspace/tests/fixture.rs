use super::*;
use zeekagent_storage::{RequestKey, configuration, conversations, providers};

pub(super) async fn run(
    project: Option<&std::path::Path>,
    permission: &str,
    test: impl AsyncFnOnce(&Runs, Arc<Lease>, &str) -> Result<()>,
) {
    run_mode(project, permission, "trusted_local", test).await
}

pub(super) async fn run_mode(
    project: Option<&std::path::Path>,
    permission: &str,
    mode: &str,
    test: impl AsyncFnOnce(&Runs, Arc<Lease>, &str) -> Result<()>,
) {
    run_with_harness(project, permission, mode, None, test).await
}

pub(super) async fn run_with_harness(
    project: Option<&std::path::Path>,
    permission: &str,
    mode: &str,
    harness: Option<&str>,
    test: impl AsyncFnOnce(&Runs, Arc<Lease>, &str) -> Result<()>,
) {
    let tmp = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(tmp.path().join("profile")).await.unwrap());
    if mode == "isolated" {
        std::fs::write(
            store.directory().join("config.yaml"),
            json!({"settings":{"sandbox":{
                "enabled":true,"image":format!("sha256:{}", zeekagent_containers::peer::CONTAINER)
            }}})
            .to_string(),
        )
        .unwrap();
    }
    configuration::startup(&store).await.unwrap();
    let mut provider = call(&store, "createProvider");
    provider.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{"name":"fixture",
        "protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1",
        "model_profiles":[{"name":"model","vision":false,"tool_calling":true,"structured_output":false,
            "context_window_tokens":32000,"max_output_tokens":4096}]}});
    let key = RequestKey::new("POST", "providers", "provider", &provider).unwrap();
    providers::dispatch(&store, provider, Some(key))
        .await
        .unwrap();
    let workspace = if let Some(project) = project {
        let mut registration = call(&store, "createWorkspace");
        registration.body = json!({"root_path":project});
        let key = RequestKey::new("POST", "workspaces", "project", &registration).unwrap();
        store
            .mutate(
                registration,
                key,
                conversations::prepare,
                conversations::handle,
            )
            .await
            .unwrap()
            .body["id"]
            .clone()
    } else {
        Value::Null
    };
    let mut req = call(&store, "createSessionFromMessage");
    req.body = json!({"workspace_id":workspace,"permission_level":permission,
        "execution_mode":mode,"model_ref":"fixture/model",
        "input":{"content_blocks":[{"type":"text","text":"Inspect the local fixture."}]}});
    if let Some(mode) = harness {
        req.body["harness_mode"] = json!(mode);
    }
    let key = RequestKey::new("POST", "sessions", "message", &req).unwrap();
    let (req, key) = conversations::refresh_for_admission(&store, req, key)
        .await
        .unwrap()
        .unwrap();
    store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await
        .unwrap();
    if project.is_some() {
        let req = call(&store, "initialCopy");
        let (job, target) = store
            .write(move |db| {
                let lease = execution::claim_job(db, &req, "copy", &["working_copy"])?
                    .ok_or_else(invalid)?;
                let target = execution::copy_target(db, &req, &lease)?;
                Ok((lease, target))
            })
            .await
            .unwrap();
        let files = json!({"schema_version":1,"directories":[],"files":[]});
        let digest = effects::digest(&files).unwrap();
        let empty = execution::prepare_copy(&store, target, files, &digest)
            .unwrap()
            .finish()
            .unwrap();
        let req = call(&store, "finishCopy");
        store
            .write(move |db| execution::complete_copy(db, &req, &job, &empty))
            .await
            .unwrap();
    }
    let req = call(&store, "start");
    let (lease, actor) = store
        .write(move |db| {
            let lease =
                execution::claim(db, &req, "initial", Limits::new(1))?.ok_or_else(invalid)?;
            let actor = execution::begin_invocation(
                db,
                &req,
                &lease,
                &execution::InvocationSpec::main("main", "fixture/model"),
            )?;
            execution::save_checkpoint(
                db,
                &req,
                &lease,
                json!({"format":"zeekagent.runtime.v1","next":"approval"}),
            )?;
            Ok((Arc::new(lease), id(&actor.snapshot)?.to_owned()))
        })
        .await
        .unwrap();
    let (_send, receive) = watch::channel(0);
    let host = Runs::new(
        store.clone(),
        Arc::new(Semaphore::new(1)),
        1,
        receive,
        BrowserHost::new(None),
    )
    .unwrap();
    let result = test(&host, lease, &actor).await;
    drop(host);
    Arc::into_inner(store)
        .expect("worker leak")
        .shutdown()
        .await
        .unwrap();
    result.unwrap()
}
