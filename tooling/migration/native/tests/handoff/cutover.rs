use super::*;
use zeekagent_storage::{Call, history::cutover as service};
#[cfg(windows)]
#[path = "cutover/archive.rs"]
mod archive;
#[path = "cutover/events.rs"]
mod events;
#[path = "cutover/intake.rs"]
mod intake;
#[path = "cutover/ownership.rs"]
mod ownership;
#[path = "cutover/previous.rs"]
mod previous;
#[path = "cutover/rebind.rs"]
mod rebind;
#[cfg(windows)]
#[path = "cutover/registration.rs"]
mod registration;
#[path = "cutover/runtime.rs"]
mod runtime;
#[path = "cutover/studio.rs"]
mod studio;

struct Exercise {
    case: Case,
    source: PathBuf,
    backup: PathBuf,
    review: String,
    legacy: PathBuf,
    program: PathBuf,
}

impl Exercise {
    fn new() -> Self {
        Self::layout(None)
    }
    fn layout(studio: Option<(&str, &str)>) -> Self {
        Self::with_source("cutover", studio)
    }
    fn with_source(state: &str, studio: Option<(&str, &str)>) -> Self {
        let mut case = Case::boundary(state);
        let mut source = case.source.join("profile");
        if let Some((name, target)) = studio {
            let studio_root = case.source.join(name);
            fs::rename(source, &studio_root).unwrap();
            source = studio_root;
            case.target = case.source.join(target);
        }
        let backup = case.source.join("cold.db");
        let legacy = case.source.join("prior-writer.exe");
        let program = std::env::current_exe().unwrap();
        let review = case.import()["review_sha256"].as_str().unwrap().to_owned();
        Self {
            case,
            source,
            backup,
            review,
            legacy,
            program,
        }
    }
    fn request(&self) -> service::Request<'_> {
        service::Request {
            source: &self.source,
            target: &self.case.target,
            backup_copy: &self.backup,
            review_sha256: &self.review,
            legacy_program: &self.legacy,
            service_program: &self.program,
            operator: "local_test",
        }
    }
    fn prepare(&self) -> String {
        let result = service::prepare(self.request()).unwrap();
        assert_eq!(result["stage"], "prepared");
        assert!(result["source_position"].as_u64().unwrap() > 0);
        assert_ne!(result["source_epoch_sha256"], result["target_epoch_sha256"]);
        result["binding_sha256"].as_str().unwrap().into()
    }
    fn activate(&self, digest: &str) {
        assert_eq!(
            service::verify(&self.case.target, digest).unwrap()["stage"],
            "verified"
        );
        assert_eq!(
            service::activate(&self.case.target, digest).unwrap()["stage"],
            "active"
        );
    }
    fn old(&self, state: &str) {
        if state == "blocked" {
            let marker: Value = serde_json::from_slice(&fs::read(self.marker()).unwrap()).unwrap();
            assert_eq!(marker["guard"], "zeekagent.retired-writer.v1");
            assert!(marker.get("schema_version").is_none());
            assert_eq!(marker["binding_sha256"].as_str().unwrap().len(), 64);
        } else {
            assert_eq!(state, "open");
            assert!(!self.marker().try_exists().unwrap());
            let db = rusqlite::Connection::open_with_flags(
                self.source.join("zeek.db"),
                rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
            )
            .unwrap();
            assert!(
                db.prepare("SELECT 1 FROM zeek_runs")
                    .unwrap()
                    .exists([])
                    .unwrap()
            );
        }
    }
    fn marker(&self) -> PathBuf {
        self.source.join("restore.pending.json")
    }
}

#[tokio::test]
async fn the_old_writer_is_fenced_until_a_verified_rollback_without_new_work() {
    let e = Exercise::new();
    let digest = e.prepare();
    let target = &e.case.target;
    assert_eq!(e.prepare(), digest);
    assert!(history::activate(target, &e.review).is_err());
    assert!(Store::open(target.clone()).await.is_err());
    assert!(service::activate(target, &digest).is_err());
    e.old("blocked");
    e.activate(&digest);
    let database = Store::open(target.clone()).await.unwrap();
    assert!(service::rollback(target, &digest).is_err());
    database
        .read(|db| {
            let n: i64 = db.query_row("SELECT count(*) FROM zeek_sessions", [], |r| r.get(0))?;
            assert_eq!(n, 1);
            Ok(())
        })
        .await
        .unwrap();
    database.shutdown().await.unwrap();
    assert_eq!(
        service::rollback(target, &digest).unwrap()["stage"],
        "retired"
    );
    assert!(Store::open(target.clone()).await.is_err());
    assert_eq!(
        fs::read(e.source.join("zeek.db")).unwrap(),
        fs::read(&e.backup).unwrap()
    );
    e.old("open");
}

#[test]
fn a_review_that_omitted_the_user_provider_catalog_must_be_imported_again() {
    let mut e = Exercise::with_source("catalog-workspace", None);
    previous::omit_user_catalog(&mut e, None);
    let error = e.case.prepare_cutover(&e.review).unwrap_err();
    assert_eq!(
        history::diagnostic(&error)["check"],
        "provider_catalog_reimport_required"
    );
    assert_eq!(history::status(&e.case.target).unwrap()["stage"], "review");
}

#[tokio::test]
async fn an_earlier_user_catalog_omission_cannot_start_but_retains_safe_rollback() {
    let mut e = Exercise::with_source("cutover-catalog", None);
    let binding = e.prepare();
    e.activate(&binding);
    let old = previous::omit_user_catalog(&mut e, Some(&binding)).unwrap();
    if let Ok(store) = Store::open(e.case.target.clone()).await {
        store.shutdown().await.unwrap();
        panic!("An activation missing the user catalog was allowed to open");
    }
    assert!(service::complete(&e.case.target, &old).is_err());
    assert_eq!(
        service::rollback(&e.case.target, &old).unwrap()["stage"],
        "retired"
    );
    assert!(!e.marker().exists());
}

#[test]
fn a_lost_coordinator_pin_in_an_earlier_review_requires_reimport() {
    let mut e = Exercise::with_source("pin-intact", None);
    previous::lose_choice(&mut e);
    let error = e.case.prepare_cutover(&e.review).unwrap_err();
    assert_eq!(
        history::diagnostic(&error)["check"],
        "coordinator_selection_reimport_required"
    );
    assert_eq!(history::status(&e.case.target).unwrap()["stage"], "review");
}

#[test]
fn an_earlier_review_cannot_replace_the_coordinator_provider() {
    let mut e = Exercise::with_source("pin-intact", None);
    previous::replace_owner(&mut e);
    let error = e.case.prepare_cutover(&e.review).unwrap_err();
    assert_eq!(
        history::diagnostic(&error)["check"],
        "coordinator_selection_reimport_required"
    );
}

#[tokio::test]
async fn an_earlier_plain_model_reference_is_visible_but_not_active_during_review() {
    let mut e = Exercise::with_source("pin-intact", None);
    previous::plain_reference(&mut e);
    let file = e.case.target.join("native.sqlite3");
    let sealed = fs::read(&file).unwrap();
    let view = history::Inspection::open(&e.case.target, &e.review).unwrap();
    let status = view.read(Call::new("getHyperAgent")).await.unwrap().body;
    assert_eq!(status["coordinator_model_ref"], "second/test-model");
    assert_eq!(status["model_reason"], "read_only_review");
    assert_eq!(status["dispatch_enabled"], false);
    assert!(status["effective_model_ref"].is_null());
    assert!(view.read(Call::new("updateHyperAgent")).await.is_err());
    drop(view);
    assert!(sealed == fs::read(file).unwrap());
    e.case.activate_pair(&e.review);
}

#[tokio::test]
async fn a_new_business_write_survives_restart_and_blocks_rollback_even_after_compensation() {
    let e = Exercise::new();
    let digest = e.prepare();
    let target = &e.case.target;
    e.activate(&digest);
    let app = Store::open(target.clone()).await.unwrap();
    app.write(|db| {
        db.execute(
            "UPDATE native_profile SET retention_floor=retention_floor+1",
            [],
        )?;
        db.execute(
            "UPDATE native_profile SET retention_floor=retention_floor-1",
            [],
        )?;
        Ok(())
    })
    .await
    .unwrap();
    app.shutdown().await.unwrap();
    let report = service::status(target).unwrap();
    assert_eq!(report["first_write"]["table"], "native_profile");
    assert!(report["first_effect"].is_null());
    assert!(service::rollback(target, &digest).is_err());
    assert_eq!(service::status(target).unwrap()["stage"], "held");
    assert!(Store::open(target.clone()).await.is_err());
    assert!(e.marker().exists());
    service::resume(target, &digest).unwrap();
    Store::open(target.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    service::complete(target, &digest).unwrap();
    assert!(service::rollback(target, &digest).is_err());
    assert!(e.marker().exists());
}

#[cfg(windows)]
#[tokio::test]
async fn an_authorized_external_dispatch_closes_the_rollback_window_in_the_same_transaction() {
    use serde_json::json;
    use std::os::windows::process::CommandExt;
    use zeekagent_storage::{RequestKey, conversations, execution};
    let e = Exercise::new();
    let digest = e.prepare();
    let target = &e.case.target;
    e.activate(&digest);
    let app = Store::open(target.clone()).await.unwrap();
    let project = e.case.source.join("staged");
    fs::create_dir(&project).unwrap();
    fs::write(project.join("note"), b"one").unwrap();
    for args in [&["init", "-q", "-b", "main"][..], &["add", "note"]] {
        let status = Command::new(r"C:\Program Files\Git\mingw64\bin\git.exe")
            .env_clear()
            .env("SystemRoot", r"C:\Windows")
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .env("GIT_CONFIG_GLOBAL", "NUL")
            .current_dir(&project)
            .creation_flags(0x08000000)
            .args(["-c", "core.hooksPath=NUL"])
            .args(args)
            .status()
            .unwrap();
        assert!(status.success());
    }
    let mut add = Call::new("createWorkspace");
    add.body = json!({"root_path":project});
    let key = RequestKey::new("POST", "createWorkspace", "project", &add).unwrap();
    let result = app
        .mutate(add, key, conversations::prepare, conversations::handle)
        .await
        .unwrap()
        .body;
    let workspace = result["id"].as_str().unwrap();
    let mut req = Call::new("createGitOperation");
    req.path.insert("workspace_id".into(), workspace.into());
    req.body = json!({"target":workspace,"action":"commit","expected_head":"unborn",
        "branch":"main","message":"Initial staged file"});
    let k = RequestKey::new("POST", "createGitOperation", "commit", &req).unwrap();
    let job = conversations::transfer(&app, req, k).await.unwrap().body;
    let mut req = Call::new("claim");
    req.epoch = app.epoch().into();
    let lease = app
        .write(move |db| execution::claim_job(db, &req, "owner", &["git"]))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(lease.job_id, job["job_id"]);
    let mut work = Call::new("work");
    work.epoch = app.epoch().into();
    conversations::run_job(&app, work, lease, &Default::default())
        .await
        .unwrap();
    app.shutdown().await.unwrap();
    assert!(project.join(".git/refs/heads/main").is_file());
    assert_eq!(
        service::status(target).unwrap()["first_effect"]["table"],
        "zeek_operations"
    );
    assert!(service::rollback(target, &digest).is_err());
    assert!(e.marker().exists());
}

#[test]
fn a_preexisting_recovery_marker_is_never_replaced_or_removed() {
    let e = Exercise::new();
    fs::write(e.marker(), b"already pending").unwrap();
    assert!(service::prepare(e.request()).is_err());
    assert_eq!(fs::read(e.marker()).unwrap(), b"already pending");
    assert!(service::status(&e.case.target).is_err());
}

#[test]
fn an_interrupted_registration_can_only_recreate_its_own_guard() {
    let e = Exercise::new();
    let hash = e.prepare();
    fs::remove_file(e.marker()).unwrap();
    let mut foreign = e.request();
    foreign.operator = "not_the_confirmed_operator";
    assert!(service::prepare(foreign).is_err());
    assert!(!e.marker().exists());
    assert_eq!(e.prepare(), hash);
    service::rollback(&e.case.target, &hash).unwrap();
    assert!(!e.marker().exists());
}

#[test]
fn the_program_hash_is_rechecked_when_switching_to_the_new_writer() {
    let mut e = Exercise::new();
    let copy = e.case.source.join("verified-service.exe");
    fs::copy(&e.program, &copy).unwrap();
    e.program = copy;
    let digest = e.prepare();
    service::verify(&e.case.target, &digest).unwrap();
    fs::write(&e.program, b"substituted program").unwrap();
    assert!(service::activate(&e.case.target, &digest).is_err());
    assert!(e.marker().exists());
}

#[test]
fn a_workspace_cannot_contain_the_backup_even_when_its_bytes_match_the_original() {
    let mut e = Exercise::new();
    let backup = e.case.source.join("project/recovery.db");
    fs::copy(&e.backup, &backup).unwrap();
    e.backup = backup;
    assert!(
        service::prepare(e.request()).is_err(),
        "a managed root could modify the sole offline backup"
    );
    assert!(!e.marker().exists());
}

#[tokio::test]
async fn the_legacy_owner_is_not_eligible_for_new_workspace_grants() {
    use zeekagent_storage::{RequestKey, conversations};
    let e = Exercise::new();
    let hash = e.prepare();
    e.activate(&hash);
    let app = Store::open(e.case.target.clone()).await.unwrap();
    let mut request = Call::new("createWorkspace");
    request.body = serde_json::json!({"root_path":e.source});
    let key = RequestKey::new("POST", "createWorkspace", "reserved", &request).unwrap();
    let result = app
        .mutate(request, key, conversations::prepare, conversations::handle)
        .await;
    assert!(
        result.is_err(),
        "active agents could open the retired writer's data directory"
    );
    app.shutdown().await.unwrap();
    assert!(service::status(&e.case.target).unwrap()["first_write"].is_null());
}

#[test]
fn a_detached_maintenance_log_cannot_downgrade_activation_to_an_independent_restore() {
    let e = Exercise::new();
    e.prepare();
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute("DELETE FROM zeek_cutover", []).unwrap();
    drop(db);
    assert!(history::activate(&e.case.target, &e.review).is_err());
    assert!(e.marker().exists());
}

#[tokio::test]
async fn truncating_the_activation_record_does_not_enable_the_new_writer() {
    let e = Exercise::new();
    let registered = e.prepare();
    e.activate(&registered);
    let db = rusqlite::Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    db.execute("DELETE FROM zeek_cutover_history WHERE phase='active'", [])
        .unwrap();
    drop(db);
    assert!(Store::open(e.case.target.clone()).await.is_err());
}
