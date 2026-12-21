use super::*;
use zeekagent_models::client::Cancellation;
use zeekagent_storage::configuration;

async fn config(store: &Store, mut req: Call, token: Option<&str>) -> Result<Value> {
    req.epoch = store.epoch().into();
    let key = token
        .map(|key| RequestKey::new("POST", &req.operation, key, &req))
        .transpose()?;
    Ok(configuration::dispatch(store, req, key).await?.body)
}

async fn install(store: &Arc<Store>, source: &Path) -> Result<Value> {
    std::fs::create_dir(source).unwrap();
    std::fs::write(source.join("workflow.json"), document().to_string()).unwrap();
    std::fs::write(
        source.join("plugin.json"),
        json!({
            "name":"workflow-plugin","version":"1.0.0","components":{"workflows":["workflow.json"]}
        })
        .to_string(),
    )
    .unwrap();
    let plan = config(
        store,
        request(
            "planPluginImport",
            None,
            json!({
                "source_ref":{"kind":"local","path":source},"write_scope":{"scope":"user"},
                "conflict_policy":"reject"
            }),
        ),
        Some("inspect"),
    )
    .await?;
    let mut execute = request(
        "executeInstallationPlan",
        None,
        json!({
            "plan_digest":plan["digest"],"expected_version":plan["version"]
        }),
    );
    execute.version = plan["version"].as_i64();
    execute
        .path
        .insert("plan_id".into(), plan["id"].as_str().unwrap().into());
    let job = config(store, execute, Some("install")).await?;
    let work = call(store, "worker");
    let lease = store
        .write(move |db| execution::claim_job(db, &work, "installer", &["installation"]))
        .await?
        .unwrap();
    assert_eq!(lease.job_id, job["job_id"]);
    let result = configuration::installation_job(store.clone(), lease, Cancellation::new()).await?;
    assert_eq!(result["status"], "succeeded", "{result}");
    let id = result["result"]["installed_resource_id"].as_str().unwrap();
    let mut get = call(store, "getPlugin");
    get.path.insert("plugin_id".into(), id.to_owned());
    config(store, get, None).await
}
async fn switch(store: &Store, plugin: &Value, active: bool) -> Result<Value> {
    let mut req = call(store, "patchPlugin");
    req.path
        .insert("plugin_id".into(), plugin["id"].as_str().unwrap().into());
    req.version = plugin["version"].as_i64();
    req.body = json!({"enabled":active});
    config(store, req, None).await
}

async fn template(store: &Store) -> Result<Value> {
    let result = apply(store, request("listWorkflows", None, Value::Null), "")
        .await?
        .body;
    let entries = result["items"].as_array().unwrap();
    assert_eq!(entries.len(), 1, "{result}");
    Ok(entries[0].clone())
}

#[tokio::test]
async fn a_plugin_workflow_requires_exact_compilation_and_an_explicit_enable_before_the_global_switch()
 {
    let root = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(root.path().join("profile")).await.unwrap());
    configuration::startup(&store).await.unwrap();
    let result = async {
        let plugin = install(&store, &root.path().join("package")).await?;
        let first = template(&store).await?;
        assert_eq!(first["enabled"], false);
        assert_eq!(first["source"]["scope"], "plugin");
        assert_eq!(first["template_document"]["id"], document()["id"]);
        let mut edited = first["template_document"].clone();
        edited["nodes"]["approve"]["prompt"] = json!("Different request");
        let compile = |doc: Value| {
            request(
                "createWorkflowVersion",
                Some(&first),
                json!({"source":{"format":"json","document":doc}}),
            )
        };
        assert_eq!(
            apply(&store, compile(edited), "wrong")
                .await
                .unwrap_err()
                .status,
            403
        );
        let version = apply(
            &store,
            compile(first["template_document"].clone()),
            "reviewed",
        )
        .await?
        .body;
        let compiled = template(&store).await?;
        assert_eq!(compiled["enabled"], false);
        assert_eq!(compiled["current_version_id"], version["id"]);
        let enabled = apply(
            &store,
            request("patchWorkflow", Some(&compiled), json!({"enabled":true})),
            "",
        )
        .await?;
        assert_eq!(enabled.body["enabled"], true);
        let disabled = switch(&store, &plugin, false).await?;
        assert_eq!(template(&store).await?["enabled"], false);
        switch(&store, &disabled, true).await?;
        let restored = template(&store).await?;
        assert_eq!(restored["enabled"], true);
        assert_eq!(restored["current_version_id"], version["id"]);
        Ok::<_, zeekagent_storage::Error>(())
    }
    .await;
    Arc::try_unwrap(store)
        .ok()
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    result.unwrap()
}

async fn replay(store: &Store, run: &Value, checkpoint: &Value) -> Result<Value> {
    let build = |op: &str| {
        let mut req = call(store, op);
        req.path
            .insert("run_id".into(), run["id"].as_str().unwrap().into());
        req.version = run["version"].as_i64();
        req.body = json!({"expected_generation":run["generation"],"checkpoint_ref":checkpoint});
        req
    };
    let req = build("previewResume");
    let token = RequestKey::new("POST", "previewResume", "preview", &req)?;
    let preview = execution::replay_request(store, req, token).await?.body;
    let mut req = build("resumeRun");
    req.body["action"] = json!("replay");
    req.body["preview_id"] = preview["id"].clone();
    req.body["expected_version"] = run["version"].clone();
    req.body["impact_digest"] = preview["impact_digest"].clone();
    let token = RequestKey::new("POST", "resumeRun", "replay", &req)?;
    Ok(execution::replay_request(store, req, token).await?.body)
}

#[tokio::test]
async fn reloading_a_completed_workflow_checkpoint_emits_the_saved_result_without_reasking() {
    fixture(async|store|{
        let id=start(store,false).await?;
        assert!(matches!(drive(store).await?,workflows::Progress::Suspended));
        answer(store,&id,json!({"approved":true,"text":"recorded response"})).await?;
        assert!(matches!(drive(store).await?,workflows::Progress::Finished));
        let source=snapshot(store,&id).await?["run"].clone();
        let target=replay(store,&source,&source["checkpoint_ref"]).await?;
        let next=target["run_id"].as_str().unwrap();
        assert_ne!(next,id);
        assert!(matches!(drive(store).await?,workflows::Progress::Finished));
        let current=snapshot(store,next).await?["run"].clone();
        assert_eq!(current["origin_run_id"],id);
        assert_eq!(current["workflow_version_id"],source["workflow_version_id"]);
        assert_ne!(current["turn_id"],source["turn_id"]);
        let counts=store.read(move|db|Ok(db.query_row(
            "SELECT (SELECT count(*) FROM zeek_run_questions),
               (SELECT count(*) FROM zeek_messages WHERE agent_name='workflow' AND content_json LIKE '%recorded response%')",
               [],|r|Ok((r.get::<_,u64>(0)?,r.get::<_,u64>(1)?)))?)).await?;
        assert_eq!(counts,(1,2));
        Ok(())
    }).await
}

async fn workspace(store: &Store, base: &Path, name: &str) -> Result<String> {
    let root = base.join(name);
    std::fs::create_dir(&root).unwrap();
    let mut req = call(store, "createWorkspace");
    req.body = json!({"root_path":root});
    let key = RequestKey::new("POST", "createWorkspace", name, &req)?;
    let item = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?
        .body;
    Ok(item["id"].as_str().unwrap().to_owned())
}

async fn package(
    store: &Store,
    scope: &str,
    token: &str,
    artifact: Option<&Value>,
    policy: &str,
) -> Result<Value> {
    let op = if artifact.is_some() {
        "importWorkspace"
    } else {
        "exportWorkspace"
    };
    let mut req = call(store, op);
    req.path.insert("workspace_id".into(), scope.into());
    req.body = json!({"selection":["workflows"]});
    if let Some(id) = artifact {
        req.body["conflict_policy"] = json!(policy);
        req.body["source_ref"] = json!({"kind":"artifact","artifact_id":id})
    }
    let key = RequestKey::new("POST", op, token, &req)?;
    let ack = conversations::transfer(store, req, key).await?.body;
    let req = call(store, "transfer");
    let lease = store
        .write(move |db| {
            execution::claim_job(
                db,
                &req,
                "installer",
                &["workspace_export", "workspace_import"],
            )
        })
        .await?
        .unwrap();
    assert_eq!(lease.job_id, ack["job_id"]);
    let id = lease.job_id.clone();
    conversations::run_job(store, call(store, "transfer"), lease, &Cancellation::new()).await?;
    let data = store
        .read(move |db| {
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
                [id],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str::<Value>(&raw)?)
        })
        .await?;
    assert_eq!(data["status"], "succeeded", "{data}");
    Ok(data["result"].clone())
}

async fn local(store: &Store, workspace: &str) -> Result<Vec<Value>> {
    let mut req = call(store, "listWorkflows");
    req.query.insert("workspace_id".into(), workspace.into());
    Ok(apply(store, req, "").await?.body["items"]
        .as_array()
        .unwrap()
        .clone())
}

#[tokio::test]
async fn a_workspace_archive_renames_conflicts_without_granting_the_original_execution_authority() {
    fixture(async |store| {
        let test = tempfile::tempdir().unwrap();
        let source = workspace(store, test.path(), "source").await?;
        let target = workspace(store, test.path(), "destination").await?;
        let body = json!({"write_scope":{"scope":"workspace","workspace_id":source},
            "name":"Approval","enabled":true,"document":document()});
        let created = apply(store, request("createWorkflow", None, body), "publish")
            .await?
            .body;
        assert!(created["current_version_id"].is_string());
        let output = package(store, &source, "export", None, "").await?;
        let artifact = Some(&output["artifact_id"]);
        package(store, &target, "original", artifact, "reject").await?;
        let copied = local(store, &target).await?;
        assert_eq!(copied.len(), 1);
        assert_ne!(copied[0]["id"], created["id"]);
        assert_eq!(copied[0]["source"]["scope_id"], target);
        assert_eq!(copied[0]["enabled"], false);
        assert!(copied[0]["current_version_id"].is_null());
        assert_eq!(
            package(store, &target, "conflict", artifact, "reject")
                .await
                .unwrap_err()
                .status,
            409
        );
        package(store, &target, "another", artifact, "rename").await?;
        let both = local(store, &target).await?;
        assert_eq!(both.len(), 2);
        assert!(
            both.iter()
                .all(|item| item["enabled"] == false && item["current_version_id"].is_null())
        );
        assert_ne!(both[0]["id"], both[1]["id"]);
        assert_eq!(local(store, &source).await?, [created]);
        Ok(())
    })
    .await
}
