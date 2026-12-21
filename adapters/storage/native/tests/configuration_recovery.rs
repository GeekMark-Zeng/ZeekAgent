//! Record the real encrypted prepare transaction, then reconstruct a power loss
//! immediately after replacement. No production profile or filesystem hook is used.
use serde_json::json;
use std::{fs, path::Path};
use zeekagent_storage::{Call, Reply, RequestKey, Result, Store, configuration};

async fn update(store: &Store) -> Result<Reply> {
    let mut req = Call::new("patchServiceSettings");
    req.version = Some(1);
    req.body = json!({"default_model_ref":"authorized/model","memory":{"top_k":21}});
    let key = RequestKey::new("PATCH", "/service/settings", "edit-1", &req)?;
    configuration::dispatch(store, req, Some(key)).await
}

async fn interrupted(dir: &Path, replace_envelope: bool) -> Result<(Store, Reply)> {
    let store = Store::open(dir.to_owned()).await?;
    configuration::startup(&store).await?;
    store
        .write(|db| {
            db.execute_batch(
                "
            CREATE TABLE old_sources AS SELECT * FROM zeek_configuration_sources;
            CREATE TABLE old_settings AS SELECT * FROM zeek_settings;
            CREATE TABLE issued AS SELECT * FROM zeek_configuration_pending;
            CREATE TABLE ownership AS SELECT * FROM zeek_configuration_claims;
            CREATE TRIGGER capture_write AFTER INSERT ON zeek_configuration_pending BEGIN
              INSERT INTO issued SELECT * FROM zeek_configuration_pending;
            END;
            CREATE TRIGGER capture_scope AFTER INSERT ON zeek_configuration_claims BEGIN
              INSERT INTO ownership SELECT * FROM zeek_configuration_claims;
            END;
        ",
            )?;
            Ok(())
        })
        .await?;
    let reply = update(&store).await?;
    store.write(move|db|{
        let hidden:bool=db.query_row(
            "SELECT instr(sealed,CAST('authorized/model' AS BLOB))=0 AND instr(sealed,CAST('edit-1' AS BLOB))=0 FROM issued",
            [],|r|r.get(0))?;
        assert!(hidden);
        db.execute_batch("
            DROP TRIGGER capture_scope;
            DROP TRIGGER capture_write;
            DELETE FROM zeek_configuration_sources;
            DELETE FROM zeek_settings;
            DELETE FROM zeek_idempotency;
            INSERT INTO zeek_settings SELECT * FROM old_settings;
            INSERT INTO zeek_configuration_sources SELECT * FROM old_sources;
            INSERT INTO zeek_configuration_pending SELECT * FROM issued;
            INSERT INTO zeek_configuration_claims SELECT * FROM ownership;
            DROP TABLE old_sources;
            DROP TABLE old_settings;
            DROP TABLE issued;
            DROP TABLE ownership;
        ")?;
        if replace_envelope{
            db.execute("UPDATE zeek_configuration_pending SET sealed=zeroblob(length(sealed))",[])?;
        }
        Ok(())
    }).await?;
    store.shutdown().await?;
    Ok((Store::open(dir.to_owned()).await?, reply))
}

#[tokio::test]
async fn restart_finishes_only_the_projection_of_an_already_published_source() {
    let dir = tempfile::tempdir().unwrap();
    let (store, response) = interrupted(dir.path(), false).await.unwrap();
    let path = dir.path().join("config.yaml");
    let modified = path.metadata().unwrap().modified().unwrap();
    configuration::startup(&store).await.unwrap();
    assert_eq!(update(&store).await.unwrap(), response);
    assert_eq!(path.metadata().unwrap().modified().unwrap(), modified);
    let pending = store
        .read(|db| {
            Ok(
                db.query_row("SELECT count(*) FROM zeek_configuration_pending", [], |r| {
                    r.get::<_, i64>(0)
                })?,
            )
        })
        .await
        .unwrap();
    assert_eq!(pending, 0);
    store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_replaced_recovery_envelope_cannot_overwrite_a_source() {
    let dir = tempfile::tempdir().unwrap();
    let (store, _) = interrupted(dir.path(), true).await.unwrap();
    let path = dir.path().join("config.yaml");
    let bytes = fs::read(&path).unwrap();
    assert!(configuration::startup(&store).await.is_err());
    assert_eq!(fs::read(&path).unwrap(), bytes);
    store.shutdown().await.unwrap();
}

#[tokio::test]
async fn recovery_keeps_a_divergent_external_edit() {
    let dir = tempfile::tempdir().unwrap();
    let (store, _) = interrupted(dir.path(), false).await.unwrap();
    let path = dir.path().join("config.yaml");
    let external = b"settings: {memory: {top_k: 13}}\n";
    fs::write(&path, external).unwrap();
    assert_eq!(
        configuration::startup(&store).await.unwrap_err().status,
        409
    );
    assert_eq!(fs::read(&path).unwrap(), external);
    configuration::startup(&store).await.unwrap();
    let now = configuration::dispatch(&store, Call::new("getServiceSettings"), None)
        .await
        .unwrap();
    assert_eq!(now.body["memory"]["top_k"], 13);
    store.shutdown().await.unwrap();
}
