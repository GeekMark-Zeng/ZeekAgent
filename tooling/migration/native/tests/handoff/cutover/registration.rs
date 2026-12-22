//! Register through HyperAgent after activating a real legacy profile. No
//! model is needed for an explicit, single directory management request.
use super::*;
use serde_json::json;
use zeekagent_storage::{RequestKey, conversations, execution, hyper};

fn request(app: &Store, op: &str) -> Call {
    let mut req = Call::new(op);
    req.epoch = app.epoch().to_owned();
    req
}

async fn enable(app: &Store) {
    let read = request(app, "getHyperAgent");
    let mut update = request(app, "updateHyperAgent");
    app.write(move |db| {
        let limits = json!({"concurrent_runs":1});
        let state = hyper::handle(db, &read, &limits)?.body;
        update.version = state["config_revision"].as_i64();
        update.body =
            json!({"database_epoch":update.epoch,"enabled":true,"dispatch_enabled":false});
        hyper::handle(db, &update, &limits)
    })
    .await
    .unwrap();
}

async fn register(app: &Store, path: &Path, key: &str) -> Value {
    let dir = app.directory().to_path_buf();
    let mut create = request(app, "createHyperObjective");
    create.body = json!({"database_epoch":app.epoch(),
        "text":format!("Create an empty workspace at \"{}\".",path.display())});
    let key = RequestKey::new("POST", "createHyperObjective", key, &create).unwrap();
    let receipt = app
        .mutate(
            create,
            key,
            move |db, req| hyper::prepare_registration(db, req, &dir),
            |db, req| hyper::handle(db, req, &Value::Null),
        )
        .await
        .unwrap()
        .body;
    let claim = request(app, "claim");
    let pending = app
        .write(move |db| {
            execution::claim_job(db, &claim, "registration", &["workspace_registration"])
        })
        .await
        .unwrap();
    if let Some(job) = pending {
        assert_eq!(job.payload["scope"]["source_input_id"], receipt["input_id"]);
        conversations::run_job(app, request(app, "run"), job, &Default::default())
            .await
            .unwrap();
    }
    let mut list = request(app, "listHyperObjectiveInputs");
    list.path.insert(
        "objective_id".into(),
        receipt["objective_id"].as_str().unwrap().into(),
    );
    let page = app
        .read(move |db| hyper::handle(db, &list, &Value::Null))
        .await
        .unwrap();
    page.body["items"][0]["workspace_registrations"][0].clone()
}

#[tokio::test]
async fn a_new_project_next_to_a_migrated_studio_profile_is_still_creatable() {
    let e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    e.activate(&e.prepare());
    let app = Store::open(e.source.clone()).await.unwrap();
    enable(&app).await;
    let project = e.case.source.join("Hello");
    let entry = register(&app, &project, "new").await;
    assert_eq!(entry["outcome"], "created", "{entry}");
    assert!(project.is_dir());
    assert_eq!(
        std::fs::canonicalize(entry["root_path"].as_str().unwrap()).unwrap(),
        project.canonicalize().unwrap()
    );
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_new_leaf_inside_the_retired_profile_is_rejected_before_mkdir() {
    let e = Exercise::new();
    e.activate(&e.prepare());
    let app = Store::open(e.case.target.clone()).await.unwrap();
    enable(&app).await;
    let project = e.source.join("NotAProject");
    let entry = register(&app, &project, "protected").await;
    assert_eq!(entry["status"], "failed", "{entry}");
    assert!(!project.exists());
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_manual_migration_target_named_core_is_not_a_studio_binding() {
    let e = Exercise::layout(Some(("manual-source", "core")));
    e.activate(&e.prepare());
    let app = Store::open(e.case.target.clone()).await.unwrap();
    enable(&app).await;
    let parent = e.case.source.join("tmp/browser-previews");
    fs::create_dir_all(&parent).unwrap();
    let entry = register(&app, &parent.join("electron"), "unrelated").await;
    assert_eq!(entry["outcome"], "created", "{entry}");
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn launching_the_physical_pair_preserves_the_logical_studio_boundary() {
    let e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    e.activate(&e.prepare());
    let app = Store::open(e.case.target.clone()).await.unwrap();
    enable(&app).await;
    let parent = e.case.source.join("tmp/browser-previews");
    fs::create_dir_all(&parent).unwrap();
    let path = parent.join("electron-dev");
    let entry = register(&app, &path, "protected").await;
    assert_eq!(entry["reason"], "service_storage", "{entry}");
    assert!(!path.exists());
    app.shutdown().await.unwrap();
}
