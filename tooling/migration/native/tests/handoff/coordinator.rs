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
