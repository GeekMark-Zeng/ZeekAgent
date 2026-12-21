use super::*;
use zeekagent_models::client::Cancellation;
use zeekagent_storage::artifacts;

async fn destination(svc: &Fixture<'_>, name: &str) -> Result<String> {
    let path = svc.projects.join(name);
    std::fs::create_dir(&path).unwrap();
    let mut req = svc.command("createWorkspace");
    req.body = json!({"root_path":path});
    let row = svc.post(req, name).await?.body;
    Ok(row["id"].as_str().unwrap().to_owned())
}

async fn queue(svc: &Fixture<'_>, id: &str, key: &str, source: Option<Value>) -> Result<String> {
    let mut req = svc.command(if source.is_some() {
        "importWorkspace"
    } else {
        "exportWorkspace"
    });
    req.path.insert("workspace_id".into(), id.into());
    req.body = json!({"selection":["sessions"]});
    if let Some(src) = source {
        req.body["source_ref"] = src;
    }
    let k = RequestKey::new("POST", &req.operation, key, &req)?;
    let ack = conversations::transfer(svc.store, req, k).await?;
    assert_eq!(ack.status, 202);
    Ok(ack.body["job_id"].as_str().unwrap().to_owned())
}

async fn run(svc: &Fixture<'_>, job_id: &str, kind: &'static str) -> Result<Value> {
    let lease = svc
        .write(move |db, req| Ok(execution::claim_job(db, req, "worker", &[kind])?.unwrap()))
        .await?;
    assert_eq!(lease.job_id, job_id);
    conversations::run_job(svc.store, svc.command("run"), lease, &Cancellation::new()).await?;
    let id = job_id.to_owned();
    svc.store
        .read(move |db| {
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
                [id],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str(&raw)?)
        })
        .await
}

async fn export(svc: &Fixture<'_>) -> Result<String> {
    let root = copies::register(svc, "Original").await?;
    let job = queue(svc, root["id"].as_str().unwrap(), "export", None).await?;
    let result = run(svc, &job, "workspace_export").await?;
    assert_eq!(result["status"], "succeeded", "{result}");
    Ok(result["result"]["artifact_id"]
        .as_str()
        .unwrap()
        .to_string())
}

#[tokio::test]
async fn restored_history_has_new_identities_and_no_authority_or_pending_actions() {
    setup(async|svc|{
        let artifact=export(svc).await?;
        let ws=destination(svc,"Target").await?;
        let source=json!({"kind":"artifact","artifact_id":artifact});
        let job=queue(svc,&ws,"restore",Some(source.clone())).await?;
        let result=run(svc,&job,"workspace_import").await?;
        assert_eq!(result["status"],"succeeded","{result}");
        assert_eq!(result["result"]["imported_counts"]["sessions"],1);
        assert_eq!(queue(svc,&ws,"restore",Some(source)).await?,job);
        let mut cmd=svc.command("listMessages");
        let original=svc.store.read(move|db|{
            let (id,root,rid,state,permission,config):(String,String,String,String,String,String)=db.query_row(
                "SELECT s.id,s2.id,r.id,r.status,s.permission_level,c.snapshot_json FROM zeek_sessions s
                JOIN zeek_runs r ON r.session_id=s.id JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
                JOIN zeek_sessions s2 ON s2.workspace_id<>s.workspace_id WHERE s.workspace_id=?",[ws],
                |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?)))?;
            assert_ne!(id,root);
            assert_eq!(permission,"workspace_readonly");
            assert_eq!(state,"cancelled");
            let bound:Value=serde_json::from_str(&config)?;
            assert!(bound["model_ref"].is_null()&&bound["source_digests"]["import_archive"].is_string());
            assert!(!db.prepare("SELECT 1 FROM zeek_workspace_job_owners")?.exists([])?);
            assert!(!db.prepare("SELECT 1 FROM zeek_operations WHERE run_id=?")?.exists([rid])?);
            cmd.path.insert("session_id".into(),id);
            Ok(conversations::handle(db,&cmd)?.body)
        }).await?;
        assert_eq!(original["items"][0]["content_blocks"][0]["text"],"Original");
        Ok(())
    }).await
}

#[tokio::test]
async fn an_edited_history_is_rejected_before_enqueue() {
    setup(async |svc| {
        let id = export(svc).await?;
        let (_, bytes) = artifacts::download(svc.store, id).await?;
        let mut zip = zip::ZipArchive::new(std::io::Cursor::new(bytes)).unwrap();
        let mut bundle: Value = serde_json::from_reader(zip.by_name("workspace.json").unwrap())?;
        let target = destination(svc, "Destination").await?;
        let path = svc.projects.join("marked");
        std::fs::create_dir(&path).unwrap();
        bundle["sessions"][0]["messages"][0]["content_blocks"][0]["text"] = json!("forged");
        std::fs::write(path.join("workspace.json"), serde_json::to_vec(&bundle)?).unwrap();
        let source = json!({"kind":"local","path":path});
        let error = queue(svc, &target, "import", Some(source))
            .await
            .unwrap_err();
        assert_eq!(error.status, 422);
        assert!(
            !svc.store
                .read(|db| Ok(db
                    .prepare("SELECT 1 FROM zeek_jobs WHERE kind='workspace_import'")?
                    .exists([])?))
                .await?
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn destination_replacement_fences_publication_after_enqueue() {
    setup(async |svc| {
        let id = export(svc).await?;
        let target = destination(svc, "Replaced").await?;
        let job = queue(
            svc,
            &target,
            "guard",
            Some(json!({"kind":"artifact","artifact_id":id})),
        )
        .await?;
        let root = svc.projects.join("Replaced");
        std::fs::rename(&root, svc.projects.join("Other")).unwrap();
        std::fs::create_dir(&root).unwrap();
        let receipt = run(svc, &job, "workspace_import").await?;
        assert_eq!(receipt["status"], "failed", "{receipt}");
        assert!(
            !svc.store
                .read(move |db| Ok(db
                    .prepare("SELECT 1 FROM zeek_sessions WHERE workspace_id=?")?
                    .exists([target])?))
                .await?
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn imported_attempts_preserve_their_owner_without_carrying_a_live_invocation() {
    setup(async |svc| {
        let source = copies::register(svc, "Another").await?;
        let (job, target) = copies::capture(svc).await?;
        let prepared = copies::empty(svc, target).await?;
        copies::close(svc, job, prepared).await?;
        let task = svc.lease().await?;
        let old = svc
            .write(move |db, req| {
                let actor = execution::begin_invocation(
                    db,
                    req,
                    &task,
                    &execution::InvocationSpec::main("owner", "fixture/model"),
                )?;
                let id = actor.snapshot["id"].as_str().unwrap();
                let attempt = execution::begin_attempt(
                    db,
                    req,
                    &task,
                    &execution::AttemptSpec::model(id, "call", "fixture/model"),
                )?;
                Ok(attempt.snapshot["id"].clone())
            })
            .await?;
        let job = queue(svc, source["id"].as_str().unwrap(), "capture", None).await?;
        let output = run(svc, &job, "workspace_export").await?;
        assert_eq!(output["status"], "succeeded", "{output}");
        let input = json!({"kind":"artifact","artifact_id":output["result"]["artifact_id"]});
        let ws = destination(svc, "New").await?;
        let job = queue(svc, &ws, "insert", Some(input)).await?;
        let imported = run(svc, &job, "workspace_import").await?;
        assert_eq!(imported["status"], "succeeded", "{imported}");
        svc.store
            .read(move |db| {
                let (id, actor, state): (String, String, String) = db.query_row(
                    "SELECT a.id,i.status,a.status FROM zeek_attempts a JOIN zeek_invocations i
                 ON i.run_id=a.run_id AND i.id=a.invocation_id JOIN zeek_runs r ON r.id=i.run_id
                 JOIN zeek_sessions s ON s.id=r.session_id WHERE s.workspace_id=?",
                    [ws],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )?;
                assert_ne!(id, old);
                assert_eq!(actor, "cancelled");
                assert_eq!(state, "cancelled");
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn one_archive_receipt_covers_the_exact_six_category_selection() {
    setup(async |svc| {
        let source = copies::register(svc, "Portable").await?;
        let destination = destination(svc, "Clean").await?;
        let selection = json!([
            "sessions",
            "configuration",
            "agents",
            "memories",
            "workflows",
            "skills"
        ]);
        let mut req = svc.command("exportWorkspace");
        req.path
            .insert("workspace_id".into(), source["id"].as_str().unwrap().into());
        req.body = json!({"selection":selection});
        let k = RequestKey::new("POST", &req.operation, "all", &req)?;
        let ack = conversations::transfer(svc.store, req, k).await?;
        let out = run(
            svc,
            ack.body["job_id"].as_str().unwrap(),
            "workspace_export",
        )
        .await?;
        assert_eq!(out["status"], "succeeded", "{out}");
        let id = &out["result"]["artifact_id"];
        let mut req = svc.command("importWorkspace");
        req.path.insert("workspace_id".into(), destination);
        req.body = json!({"source_ref":{"kind":"artifact","artifact_id":id},"selection":selection});
        let key = RequestKey::new("POST", &req.operation, "apply", &req)?;
        let ack = conversations::transfer(svc.store, req, key).await?;
        let result = run(
            svc,
            ack.body["job_id"].as_str().unwrap(),
            "workspace_import",
        )
        .await?;
        assert_eq!(result["status"], "succeeded", "{result}");
        assert_eq!(
            result["result"]["imported_counts"],
            json!({
                "sessions":1,"configuration":1,"agents":0,"memories":0,"workflows":0,"skills":0
            })
        );
        Ok(())
    })
    .await
}
