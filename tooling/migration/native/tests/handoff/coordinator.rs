use super::*;
use zeekagent_storage::{Call, hyper, settings};

async fn state(app: &Store) -> Value {
    let mut read = Call::new("getHyperAgent");
    read.epoch = app.epoch().into();
    app.read(move |db| Ok(hyper::handle(db, &read, &settings::read(db)?["limits"])?.body))
        .await
        .unwrap()
}

async fn active(case: &Case) -> Store {
    let receipt = case.import();
    history::activate(&case.target, receipt["review_sha256"].as_str().unwrap()).unwrap();
    Store::open(case.target.clone()).await.unwrap()
}

fn reject_selection(name: &str) {
    let case = Case::boundary(name);
    let error = history::import(&case.package, &case.target, &case.digest).unwrap_err();
    assert_eq!(history::diagnostic(&error)["check"], "history_hyper_config");
    assert_eq!(history::status(&case.target).unwrap()["stage"], "loading");
}

#[test]
fn a_non_text_reference_is_not_a_default_selection() {
    reject_selection("pin-reference-type");
}

#[test]
fn a_non_text_owner_is_not_a_missing_owner() {
    reject_selection("pin-owner-type");
}

#[test]
fn a_provider_without_a_model_cannot_become_the_default() {
    reject_selection("pin-owner-only");
}

#[test]
fn an_unrecognized_selection_cannot_trigger_default_routing() {
    reject_selection("pin-unknown");
}

#[test]
fn numeric_activation_cannot_turn_on_the_coordinator() {
    reject_selection("pin-enabled-type");
}

#[test]
fn numeric_dispatch_cannot_start_a_workspace() {
    reject_selection("pin-dispatch-type");
}

#[test]
fn an_invalid_activation_epoch_is_not_a_valid_coordinator_record() {
    reject_selection("pin-activation-epoch");
}

#[test]
fn a_pre_coordination_database_cannot_claim_an_existing_dispatch_grant() {
    reject_selection("unexpected-11");
}

async fn imported_without_new_work(case: &Case) -> Value {
    let app = active(case).await;
    let config = state(&app).await;
    if config["enabled"] == false {
        let mut req = Call::new("createHyperObjective");
        req.epoch = app.epoch().into();
        req.body = serde_json::json!({"database_epoch":req.epoch,"text":"Review an inventory."});
        let denied = app
            .write(move |db| hyper::handle(db, &req, &Value::Null))
            .await
            .unwrap_err();
        assert_eq!(denied.details["reason"], "coordination_disabled");
    }
    let started = app
        .read(|db| {
            Ok(db
                .prepare(
                    "SELECT 1 FROM zeek_jobs UNION ALL SELECT 1 FROM zeek_runs
             UNION ALL SELECT 1 FROM zeek_operations UNION ALL SELECT 1 FROM zeek_grants",
                )?
                .exists([])?)
        })
        .await
        .unwrap();
    assert!(!started);
    app.shutdown().await.unwrap();
    config
}

#[tokio::test]
async fn a_profile_predating_coordination_does_not_enable_it() {
    let state = imported_without_new_work(&Case::boundary("previous-11")).await;
    assert_eq!(state["enabled"], false);
    assert_eq!(state["dispatch_enabled"], false);
}

#[tokio::test]
async fn an_existing_implicit_coordinator_has_no_implicit_dispatch() {
    let state = imported_without_new_work(&Case::boundary("previous-12")).await;
    assert_eq!(state["enabled"], true);
    assert_eq!(state["dispatch_enabled"], false);
    assert_eq!(state["config_revision"], 1);
}

#[tokio::test]
async fn a_record_without_enabled_preserves_the_older_explicit_dispatch_setting() {
    let state = imported_without_new_work(&Case::boundary("pin-implicit")).await;
    assert_eq!(state["enabled"], true);
    assert_eq!(state["dispatch_enabled"], true);
    assert_eq!(state["max_active_work_items"], 3);
    assert_eq!(state["model_source"], "user_default");
}

#[tokio::test]
async fn explicit_disable_wins_over_a_remembered_dispatch_preference() {
    let state = imported_without_new_work(&Case::boundary("pin-disabled")).await;
    assert_eq!(state["enabled"], false);
    assert_eq!(state["dispatch_enabled"], true);
    assert_eq!(state["coordinator_model_ref"], "second/test-model");
}

#[test]
fn duplicate_coordinator_fields_have_no_last_key_winner() {
    reject_selection("pin-duplicate");
}

#[test]
fn a_damaged_coordinator_record_cannot_become_the_default() {
    reject_selection("pin-not-object");
}

#[tokio::test]
async fn a_stale_original_owner_is_not_replaced_by_the_current_default() {
    let case = Case::boundary("pin-stale");
    let app = active(&case).await;
    let saved = state(&app).await;
    assert_eq!(saved["coordinator_model_ref"], "second/test-model");
    assert_eq!(saved["model_source"], "explicit");
    assert_eq!(saved["model_reason"], "coordinator_binding_changed");
    assert!(saved["effective_model_ref"].is_null());
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn an_unattributed_saved_model_still_requires_reselection() {
    let case = Case::boundary("pin-no-owner");
    let app = active(&case).await;
    let saved = state(&app).await;
    assert_eq!(saved["coordinator_model_ref"], "second/test-model");
    assert_eq!(saved["model_reason"], "coordinator_binding_changed");
    assert!(saved["effective_model_ref"].is_null());
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn explicit_coordinator_stays_bound_after_import_and_restart() {
    let case = Case::boundary("managed-pin");
    let app = active(&case).await;
    let expected = state(&app).await;
    assert_eq!(expected["model_source"], "explicit");
    assert_eq!(expected["model_status"], "ready");
    assert_eq!(
        expected["effective_model_ref"],
        expected["coordinator_model_ref"]
    );
    app.shutdown().await.unwrap();
    let app = Store::open(case.target.clone()).await.unwrap();
    let after = state(&app).await;
    assert_eq!(
        after["effective_model_ref"],
        expected["coordinator_model_ref"]
    );
    app.shutdown().await.unwrap();
}

#[tokio::test]
async fn early_projection_can_only_recover_a_matching_original_selection() {
    let case = Case::boundary("managed-pin");
    let app = active(&case).await;
    let expected = state(&app).await;
    let saved = expected["coordinator_model_ref"]
        .as_str()
        .unwrap()
        .to_owned();
    app.write(move |db| {
        db.execute(
            "UPDATE zeek_hyper_config SET model_ref=? WHERE id=1",
            [saved],
        )?;
        Ok(())
    })
    .await
    .unwrap();
    assert_eq!(
        state(&app).await["effective_model_ref"],
        expected["coordinator_model_ref"]
    );
    app.write(move |db| {
        let original: String = db.query_row(
            "SELECT model_ref FROM zeek_hyper_config WHERE id=1",
            [],
            |row| row.get(0),
        )?;
        assert_eq!(
            expected["coordinator_model_ref"], original,
            "A read must leave an old projection untouched"
        );
        db.execute(
            "UPDATE zeek_hyper_config SET version=version+1 WHERE id=1",
            [],
        )?;
        Ok(())
    })
    .await
    .unwrap();
    let stale = state(&app).await;
    assert_eq!(stale["model_reason"], "coordinator_binding_changed");
    assert!(stale["effective_model_ref"].is_null());
    app.shutdown().await.unwrap();
}
