use super::*;
use rusqlite::Connection;
use serde_json::json;
use zeekagent_storage::hyper;

#[path = "intake/previous.rs"]
mod previous;

fn request(app: &Store, name: &str, release: Option<i64>) -> Call {
    let operation = if release.is_some() {
        "updateHyperWorkspacePolicy"
    } else {
        "getHyperWorkspacePolicy"
    };
    let mut req = Call::new(operation);
    req.epoch = app.epoch().to_owned();
    req.path.insert("workspace_id".into(), name.into());
    if let Some(version) = release {
        req.version = Some(version);
        req.body = json!({"database_epoch":app.epoch(),"intake":"inherit"});
    }
    req
}

async fn workspace(app: &Store, name: &'static str) -> String {
    app.read(move |db| {
        Ok(db.query_row(
            "SELECT id FROM zeek_workspaces WHERE display_name=?",
            [name],
            |row| row.get(0),
        )?)
    })
    .await
    .unwrap()
}

async fn check(app: &Store, owner: &str, policy: &str, version: i64) {
    let req = request(app, owner, None);
    let current = app
        .read(move |db| Ok(hyper::handle(db, &req, &Value::Null)?.body))
        .await
        .unwrap();
    assert_eq!(current["workspace_id"], owner);
    assert_eq!(current["intake"], policy);
    assert_eq!(current["version"], version);
}

#[tokio::test]
async fn workspace_intake_revisions_survive_cutover_and_fence_stale_release() {
    let e = Exercise::with_source("cutover-intake", None);
    e.activate(&e.prepare());
    let app = Store::open(e.case.target.clone()).await.unwrap();
    let held = workspace(&app, "held").await;
    check(&app, &held, "paused", 2).await;
    check(&app, &workspace(&app, "resumed").await, "inherit", 3).await;
    check(&app, &workspace(&app, "untouched").await, "inherit", 1).await;
    let stale = request(&app, &held, Some(1));
    let conflict = app
        .write(move |db| hyper::handle(db, &stale, &Value::Null))
        .await
        .unwrap_err();
    assert_eq!(conflict.status, 412);
    check(&app, &held, "paused", 2).await;
    let release = request(&app, &held, Some(2));
    app.write(move |db| hyper::handle(db, &release, &Value::Null))
        .await
        .unwrap();
    app.shutdown().await.unwrap();
    let reopened = Store::open(e.case.target.clone()).await.unwrap();
    check(&reopened, &held, "inherit", 3).await;
    reopened.shutdown().await.unwrap();
}

#[test]
fn an_earlier_review_without_intake_never_seals_the_old_writer() {
    let mut e = Exercise::with_source("cutover-intake", None);
    previous::omit_policies(&mut e, None);
    let error = service::prepare(e.request()).unwrap_err();
    assert_eq!(
        history::diagnostic(&error)["check"],
        "workspace_intake_reimport_required"
    );
    assert!(!e.marker().exists());
    assert!(history::activate(&e.case.target, &e.review).is_err());
    let fresh = e.case.source.join("reimported");
    let report = history::import(&e.case.package, &fresh, &e.case.digest).unwrap();
    assert_eq!(report["stage"], "review");
    history::Inspection::open(&fresh, report["review_sha256"].as_str().unwrap()).unwrap();
}

#[test]
fn a_prepared_earlier_candidate_can_only_be_retired() {
    let mut e = Exercise::with_source("cutover-intake", None);
    let hash = e.prepare();
    let old = previous::omit_policies(&mut e, Some(&hash)).unwrap();
    assert!(service::verify(&e.case.target, &old).is_err());
    assert!(e.marker().is_file());
    assert_eq!(
        service::rollback(&e.case.target, &old).unwrap()["stage"],
        "retired"
    );
    assert!(!e.marker().exists());
}

#[test]
fn interrupted_earlier_registration_must_not_install_a_stale_guard() {
    let mut e = Exercise::with_source("cutover-intake", None);
    let hash = e.prepare();
    let old = previous::omit_policies(&mut e, Some(&hash)).unwrap();
    fs::remove_file(e.marker()).unwrap();
    let error = service::prepare(e.request()).unwrap_err();
    assert_eq!(
        history::diagnostic(&error)["check"],
        "workspace_intake_reimport_required"
    );
    assert!(service::verify(&e.case.target, &old).is_err());
    assert!(!e.marker().exists());
}

#[tokio::test]
async fn an_earlier_activation_without_writes_can_roll_back_without_reopening() {
    let mut e = Exercise::with_source("cutover-intake", None);
    let hash = e.prepare();
    e.activate(&hash);
    let old = previous::omit_policies(&mut e, Some(&hash)).unwrap();
    let admitted = Store::open(e.case.target.clone()).await;
    if let Ok(app) = admitted {
        app.shutdown().await.unwrap();
        panic!("An obsolete projection was allowed to start");
    }
    assert!(service::complete(&e.case.target, &old).is_err());
    assert_eq!(
        service::rollback(&e.case.target, &old).unwrap()["stage"],
        "retired"
    );
    assert!(!e.marker().exists());
}

#[test]
fn even_an_inherited_policy_must_retain_its_own_revision() {
    let mut e = Exercise::with_source("cutover-intake", None);
    previous::lose_revision(&mut e);
    let error = history::activate(&e.case.target, &e.review).unwrap_err();
    assert_eq!(
        history::diagnostic(&error)["check"],
        "workspace_intake_reimport_required"
    );
    assert_eq!(history::status(&e.case.target).unwrap()["stage"], "review");
}
