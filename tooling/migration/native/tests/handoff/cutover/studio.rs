//! The desktop always supplies its existing logical profile. Only an
//! independently verified candidate may own that entry point.
use super::*;

#[tokio::test]
async fn studio_profile_switches_only_on_activation_and_retires_on_clean_rollback() {
    let e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    let hash = e.prepare();
    assert!(Store::open(e.source.clone()).await.is_err());
    service::verify(&e.case.target, &hash).unwrap();
    assert!(Store::open(e.source.clone()).await.is_err());
    service::activate(&e.case.target, &hash).unwrap();
    let app = Store::open(e.source.clone()).await.unwrap();
    assert_eq!(app.directory(), e.case.target.canonicalize().unwrap());
    app.read(|db| {
        let n: usize = db.query_row("SELECT count(*) FROM zeek_sessions", [], |row| row.get(0))?;
        assert_eq!(n, 1);
        Ok(())
    })
    .await
    .unwrap();
    assert!(Store::open(e.case.target.clone()).await.is_err());
    app.shutdown().await.unwrap();
    service::rollback(&e.case.target, &hash).unwrap();
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(!e.marker().exists());
    assert!(!e.source.join("native.sqlite3").exists());
    assert_eq!(
        fs::read(e.source.join("zeek.db")).unwrap(),
        fs::read(e.backup).unwrap()
    );
}

#[tokio::test]
async fn a_missing_studio_source_cannot_hide_a_candidate_with_a_fresh_profile() {
    let tmp = tempfile::tempdir().unwrap();
    let source = tmp.path().join("core");
    let target = tmp.path().join("core.native");
    fs::create_dir(&target).unwrap();
    fs::write(target.join("native.sqlite3"), b"unverified").unwrap();
    assert!(Store::open(source.clone()).await.is_err());
    assert!(!source.exists());
    assert_eq!(
        fs::read(target.join("native.sqlite3")).unwrap(),
        b"unverified"
    );
}

#[test]
fn prepare_rejects_a_studio_target_outside_the_reserved_sibling_without_fencing_the_old_owner() {
    let e = Exercise::layout(Some(("core", "core-dev.native")));
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
    assert!(service::status(&e.case.target).is_err());
}

#[test]
fn prepare_does_not_bind_a_reserved_studio_sibling_to_an_unrelated_owner() {
    let e = Exercise::layout(Some(("other-service", "core-dev.native")));
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
    assert!(service::status(&e.case.target).is_err());
}

#[tokio::test]
async fn completed_studio_switch_keeps_the_original_marker_and_both_physical_identities() {
    let e = Exercise::layout(Some(("core", "core.native")));
    let hash = e.prepare();
    e.activate(&hash);
    service::complete(&e.case.target, &hash).unwrap();
    Store::open(e.source.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    let marker = fs::read(e.marker()).unwrap();
    Store::open(e.case.target.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    fs::write(e.marker(), b"unknown guard").unwrap();
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(Store::open(e.case.target.clone()).await.is_err());
    fs::write(e.marker(), &marker).unwrap();
    let original = e.case.source.join("preserved");
    fs::rename(&e.source, &original).unwrap();
    fs::create_dir(&e.source).unwrap();
    fs::write(e.marker(), marker).unwrap();
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(Store::open(e.case.target.clone()).await.is_err());
    assert!(!e.source.join("native.sqlite3").exists());
}

#[tokio::test]
async fn a_changed_target_is_not_replaced_or_opened() {
    let e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    let hash = e.prepare();
    e.activate(&hash);
    let original = e.case.source.join("preserved");
    fs::rename(&e.case.target, &original).unwrap();
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(!e.case.target.exists());
    fs::create_dir(&e.case.target).unwrap();
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(fs::read_dir(&e.case.target).unwrap().next().is_none());
    fs::copy(
        original.join("native.sqlite3"),
        e.case.target.join("native.sqlite3"),
    )
    .unwrap();
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(!e.source.join("native.sqlite3").exists());
}

#[test]
fn runtime_refresh_requires_the_same_program_until_observation_ends() {
    let e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    let owned = e.program.parent().unwrap();
    let independent = e.case.source.parent().unwrap().join("other-runtime");
    fs::create_dir(&independent).unwrap();
    let check = |folder: &Path| service::check_runtime_update(&e.case.source, folder);
    assert!(check(owned).is_ok());
    let hash = e.prepare();
    assert!(check(owned).is_err());
    assert!(check(&independent).is_ok());
    service::verify(&e.case.target, &hash).unwrap();
    assert!(check(owned).is_err());
    service::activate(&e.case.target, &hash).unwrap();
    assert!(check(owned).is_err());
    service::complete(&e.case.target, &hash).unwrap();
    assert_eq!(check(owned).unwrap()["replaceable"], true);
}

#[test]
fn legacy_program_refresh_does_not_discard_the_unmigrated_studio_owner() {
    let tmp = tempfile::tempdir().unwrap();
    let home = tmp.path().join("studio");
    let runtime = tmp.path().join("core-runtime");
    fs::create_dir(&runtime).unwrap();
    fs::write(runtime.join("python.exe"), b"old owner").unwrap();
    assert!(service::check_runtime_update(&home, &runtime).is_ok());
    fs::create_dir_all(home.join("core")).unwrap();
    fs::write(home.join("core/zeek.db"), b"before migration").unwrap();
    assert!(service::check_runtime_update(&home, &runtime).is_err());
    assert_eq!(
        fs::read(home.join("core/zeek.db")).unwrap(),
        b"before migration"
    );
}

#[tokio::test]
async fn an_observation_hold_blocks_studio_and_the_runtime_update_until_resumed() {
    let e = Exercise::layout(Some(("core", "core.native")));
    let hash = e.prepare();
    e.activate(&hash);
    let app = Store::open(e.source.clone()).await.unwrap();
    app.write(|db| {
        db.execute(
            "UPDATE native_profile SET retention_floor=retention_floor+1",
            [],
        )?;
        Ok(())
    })
    .await
    .unwrap();
    app.shutdown().await.unwrap();
    assert!(service::rollback(&e.case.target, &hash).is_err());
    assert!(Store::open(e.source.clone()).await.is_err());
    assert!(service::check_runtime_update(&e.case.source, e.program.parent().unwrap()).is_err());
    service::resume(&e.case.target, &hash).unwrap();
    Store::open(e.source.clone())
        .await
        .unwrap()
        .shutdown()
        .await
        .unwrap();
}

#[test]
fn an_installation_in_progress_cannot_become_a_cutover_owner() {
    let mut e = Exercise::layout(Some(("core-dev", "core-dev.native")));
    let base = e.case.source.parent().unwrap();
    let app = base.join("core-runtime");
    fs::create_dir(&app).unwrap();
    fs::create_dir(base.join("core-runtime.swap")).unwrap();
    let service = app.join("zeekagent-server.exe");
    fs::copy(&e.program, &service).unwrap();
    e.program = service;
    assert!(service::prepare(e.request()).is_err());
    assert!(!e.marker().exists());
}

#[test]
fn update_cannot_race_an_uncommitted_candidate_registration() {
    let e = Exercise::layout(Some(("core", "core.native")));
    let lock = fs::File::open(e.case.target.join("service.lock")).unwrap();
    lock.try_lock().unwrap();
    assert!(service::check_runtime_update(&e.case.source, e.program.parent().unwrap()).is_err());
    drop(lock);
    assert!(service::check_runtime_update(&e.case.source, e.program.parent().unwrap()).is_ok());
}

#[test]
fn preflight_can_check_an_unused_nested_profile_without_creating_any_directory() {
    let tmp = tempfile::tempdir().unwrap();
    let staged = tmp.path().join("core-runtime");
    fs::create_dir(&staged).unwrap();
    let base = tmp.path().join("disposable");
    let profile = base.join("iteration").join("test");
    assert!(service::check_runtime_update(&profile, &staged).is_ok());
    assert!(!base.exists());
    assert!(service::check_runtime_update(&base.join("..").join("unrelated"), &staged).is_err());
}
