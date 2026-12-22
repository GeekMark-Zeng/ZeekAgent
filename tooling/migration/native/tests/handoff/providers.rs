use super::*;
use rusqlite::{Connection, OpenFlags};
use zeekagent_storage::providers::load_binding;

fn staged(case: &Case) -> Connection {
    Connection::open_with_flags(
        case.target.join("native.sqlite3"),
        OpenFlags::SQLITE_OPEN_READ_ONLY,
    )
    .unwrap()
}

fn owner(db: &Connection) -> String {
    db.query_row("SELECT id FROM zeek_workspaces", [], |row| row.get(0))
        .unwrap()
}

#[test]
fn workspace_versions_do_not_hide_an_uncached_user_model_during_review() {
    let case = Case::boundary("catalog-workspace");
    let report = case.import();
    assert_eq!(report["stage"], "review");
    let db = staged(&case);
    let workspace = owner(&db);
    let user = load_binding(&db, None, "test/test-model").unwrap();
    let local = load_binding(&db, Some(&workspace), "test/test-model").unwrap();
    assert!(user.source().workspace_id.is_none());
    assert_eq!(
        local.source().workspace_id.as_deref(),
        Some(workspace.as_str())
    );
    assert_ne!(local.source().id, user.source().id);
    drop(db);
    assert_eq!(case.import(), report);
}

#[test]
fn an_inactive_workspace_override_neither_inherits_a_user_grant_nor_falls_through() {
    let case = Case::boundary("catalog-inactive");
    case.import();
    let db = staged(&case);
    let workspace = owner(&db);
    let user = load_binding(&db, None, "test/test-model").unwrap();
    let denied = load_binding(&db, Some(&workspace), "test/test-model")
        .err()
        .unwrap();
    assert_eq!(denied.status, 403);
    let explicit = format!("{}/test-model", user.source().id);
    let selected = load_binding(&db, Some(&workspace), &explicit).unwrap();
    assert_eq!(selected.source().id, user.source().id);
}

#[test]
fn a_retained_user_tombstone_cannot_be_reconstituted_from_old_yaml() {
    let case = Case::boundary("catalog-deleted");
    let report = case.import();
    let db = staged(&case);
    assert_eq!(
        load_binding(&db, None, "test/test-model")
            .err()
            .unwrap()
            .status,
        404
    );
    assert!(
        db.query_row(
            "SELECT deleted FROM zeek_providers WHERE workspace_id IS NULL",
            [],
            |r| r.get::<_, bool>(0)
        )
        .unwrap()
    );
    drop(db);
    let digest = report["review_sha256"].as_str().unwrap();
    assert_eq!(
        report["review"]["blockers"],
        serde_json::json!(["provider_source_conflict"])
    );
    history::Inspection::open(&case.target, digest).unwrap();
    assert!(history::activate(&case.target, digest).is_err());
}

#[test]
fn a_stale_user_file_cannot_reenable_a_disabled_endpoint_at_startup() {
    let case = Case::boundary("catalog-disabled");
    let report = case.import();
    let db = staged(&case);
    assert_eq!(
        load_binding(&db, None, "test/test-model")
            .err()
            .unwrap()
            .status,
        503
    );
    drop(db);
    assert_eq!(
        report["review"]["blockers"],
        serde_json::json!(["provider_source_conflict"])
    );
    assert!(history::activate(&case.target, report["review_sha256"].as_str().unwrap()).is_err());
}

#[test]
fn a_name_without_its_deleted_source_identity_cannot_implicitly_create_a_replacement() {
    let case = Case::boundary("catalog-replaced");
    let report = case.import();
    assert_eq!(
        report["review"]["blockers"],
        serde_json::json!(["provider_source_conflict"])
    );
}

#[test]
fn an_explicit_replacement_keeps_its_new_identity_without_reviving_the_tombstone() {
    let case = Case::boundary("catalog-recreated");
    let report = case.import();
    assert_eq!(report["review"]["blockers"], serde_json::json!([]));
    let db = staged(&case);
    let selected = load_binding(&db, None, "test/test-model").unwrap();
    let retired: String = db
        .query_row(
            "SELECT id FROM zeek_providers WHERE workspace_id IS NULL AND deleted=1",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_ne!(retired, selected.source().id);
    assert!(load_binding(&db, None, &format!("{retired}/test-model")).is_err());
    drop(db);
    history::activate(&case.target, report["review_sha256"].as_str().unwrap()).unwrap();
}

#[test]
fn a_revoked_credential_on_an_uncached_user_model_blocks_activation() {
    let case = Case::boundary("catalog-revoked");
    let report = case.import();
    assert!(
        report["review"]["blockers"]
            .as_array()
            .unwrap()
            .contains(&serde_json::json!("unresolved_credentials"))
    );
    assert!(history::activate(&case.target, report["review_sha256"].as_str().unwrap()).is_err());
}
