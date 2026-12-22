//! Force the public registration request to win the race with planning.
use super::*;
use crate::{Store, execution};
use std::path::PathBuf;
use zeekagent_models::client::Cancellation;

async fn pending(db: &Store, root: PathBuf) -> Result<(Call, execution::JobLease)> {
    let mut request = Call::new("createHyperObjective");
    request.epoch = db.epoch().to_owned();
    let mut work = Call::new("register");
    work.epoch = request.epoch.clone();
    let profile = db.directory().to_owned();
    db.write(move|db|{
        db.execute("UPDATE zeek_hyper_config SET enabled=1 WHERE id=1",[])?;
        let text=format!("Create an empty workspace at \"{}\", then review the ledger.",root.display());
        request.body=json!({"text":text,"database_epoch":request.epoch});
        prepare(db,&mut request,&profile)?;
        let receipt=super::super::handle(db,&request,&json!({}))?.body;
        let mut explicit=Call::new("ensureHyperWorkspace");
        explicit.epoch=request.epoch.clone();
        explicit.body=json!({"database_epoch":request.epoch,"source_input_id":receipt["input_id"],"root_path":root,
            "create_directory":true});
        prepare(db,&mut explicit,&profile)?;
        let first=super::super::handle(db,&explicit,&json!({}))?;
        let owner=execution::claim_job(db,&work,"workspace_registration",&["workspace_registration"])?.unwrap();
        assert_eq!(owner.job_id,first.body["job_id"]);
        let payload=json!({"objective_id":receipt["objective_id"],"input_id":receipt["input_id"],"model_ref":"fixture"});
        execution::enqueue_job(db,&work,"hyper_coordination",payload,"restart",None)?;
        let planning_job=execution::claim_job(db,&work,"hyper_coordination",&["hyper_coordination"])?.unwrap();
        let plan=serde_json::from_value(json!({"summary":"Inspect a ledger","proposals":[
             {"outcome":"Review the ledger","workspace_reference":root}],"dependencies":[],
             "source_assignments":[{"input_revision":1,"quote":text,"owner_index":0,"participant_indices":[0]}]}))?;
        planning::record(db,&request,&planning_job,&receipt,plan)?;
        work.path.insert("objective_id".into(),field(&receipt,"objective_id")?.to_owned());
        Ok((work,owner))
    }).await
}

#[tokio::test]
#[cfg(windows)]
async fn an_already_claimed_directory_job_resolves_a_later_plan_exactly_once() -> Result<()> {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().join("Inventory");
    let app = Store::open(dir.path().join("data")).await?;
    let (req, lease) = pending(&app, root.clone()).await?;
    let mut lookup = Call::new("listHyperTargetResolutions");
    lookup.path = req.path.clone();
    lookup.epoch = req.epoch.clone();
    execute(&app, req, lease, &Cancellation::new()).await?;
    let results = app
        .read(move |db| {
            let items = super::super::handle(db, &lookup, &json!({}))?.body;
            let count: i64 = db.query_row(
                "SELECT count(*) FROM zeek_jobs WHERE kind='workspace_registration'",
                [],
                |r| r.get(0),
            )?;
            Ok((items, count))
        })
        .await?;
    app.shutdown().await?;
    assert_eq!(results.1, 1);
    assert_eq!(results.0["items"][0]["state"], "registered");
    let actual = PathBuf::from(
        results.0["items"][0]["workspace"]["root_path"]
            .as_str()
            .unwrap(),
    );
    assert_eq!(actual.canonicalize().unwrap(), root.canonicalize().unwrap());
    assert!(results.0["items"][0]["work_item_id"].is_string());
    Ok(())
}

#[tokio::test]
async fn a_pause_after_the_plan_but_before_creation_withdraws_the_directory_effect() -> Result<()> {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().join("Inventory");
    let app = Store::open(dir.path().join("data")).await?;
    let (req, lease) = pending(&app, root.clone()).await?;
    let mut pause = Call::new("pauseHyperObjective");
    pause.path = req.path.clone();
    pause.epoch = req.epoch.clone();
    pause.body = json!({"database_epoch":pause.epoch});
    app.write(move |db| {
        pause.version = objectives::get(db, path(&pause, "objective_id")?)?["version"].as_i64();
        super::super::handle(db, &pause, &json!({}))?;
        Ok(())
    })
    .await?;
    let job = lease.job_id.clone();
    execute(&app, req, lease, &Cancellation::new()).await?;
    let status = app
        .read(move |db| {
            Ok(
                db.query_row("SELECT status FROM zeek_jobs WHERE id=?", [job], |r| {
                    r.get::<_, String>(0)
                })?,
            )
        })
        .await?;
    app.shutdown().await?;
    assert_eq!(status, "failed");
    assert!(!root.exists());
    Ok(())
}
