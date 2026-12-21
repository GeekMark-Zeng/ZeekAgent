use super::*;
use crate::{Store, configuration, conversations::digest};
use std::fs;
use zeekagent_credentials::{Identity, Kind, Master, Secret};

const STAMP: &str = "2026-11-05T12:33:44Z";
const MASTER: &str = "master_012345678901234567890123456789ab";

#[tokio::test]
async fn relocation_refreshes_the_current_user_layer_only() {
    isolated(async |store| {
        configuration::startup(store).await?;
        let path = store.directory().join("relocated");
        store
            .write(move |db| {
                configuration::relocate_profile(db, &path)?;
                let view: String = db.query_row(
                    "SELECT view_json FROM zeek_configuration_sources WHERE scope=''",
                    [],
                    |r| r.get(0),
                )?;
                let view: Value = serde_json::from_str(&view)?;
                assert_eq!(
                    view["source_layers"][1]["path"],
                    json!(path.join("config.yaml"))
                );
                assert!(view["source_layers"][0].get("path").is_none());
                Ok(())
            })
            .await
    })
    .await;
}

#[test]
fn credential_activation_checks_only_non_revoked_references() {
    let db = Connection::open_in_memory().unwrap();
    db.execute_batch("CREATE TABLE zeek_workspaces(id TEXT PRIMARY KEY)")
        .unwrap();
    db.execute_batch(providers::SCHEMA).unwrap();
    let key = "ZEEKAGENT_TEST_MISSING_HISTORY_CREDENTIAL_9726DA";
    let snapshot = json!({"source":"env","id":"test","version":1,"kind":"mcp_token","env_var":key});
    db.execute("INSERT INTO zeek_credentials(id,version,created_at,updated_at,source,kind,scope,env_var,snapshot_json)
        VALUES('test',1,?1,?1,'env','mcp_token','user',?2,?3)",params![STAMP,key,snapshot.to_string()]).unwrap();
    assert_eq!(
        providers::verify_history_credentials(&db)
            .unwrap_err()
            .status,
        503
    );
    db.execute("UPDATE zeek_credentials SET revoked_at=?", [STAMP])
        .unwrap();
    providers::verify_history_credentials(&db).unwrap();
}

fn start(db: &Connection) -> Result<()> {
    db.execute(
        "INSERT INTO zeek_history_transfer(id,manifest_digest,manifest_json,stage,created_at)
        VALUES(1,?,'{}','loading',?)",
        params!["0".repeat(64), STAMP],
    )?;
    Ok(())
}

fn save(db: &Connection, table: &str, value: Value) -> Result<()> {
    let data = value.to_string();
    let hash = files::hash(Some(data.as_bytes()));
    db.execute(
        "INSERT INTO zeek_history_rows(table_name,ordinal,entity_json,digest)
        SELECT ?1,coalesce(max(ordinal),0)+1,?2,?3 FROM zeek_history_rows WHERE table_name=?1",
        params![table, data, &hash[7..]],
    )?;
    Ok(())
}

async fn isolated(test: impl AsyncFnOnce(&Store) -> Result<()>) {
    let dir = tempfile::tempdir().unwrap();
    let store = Store::open(dir.path().join("native")).await.unwrap();
    let result = test(&store).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

fn save_credential(db: &Connection, bytes: &[u8], initialized: bool) -> Result<()> {
    let snapshot = json!({"id":"credential_source","version":3,"created_at":STAMP,"updated_at":STAMP,
        "source":"system_keyring","kind":"provider_api_key","label":"local","status":"available",
        "env_var":null,"diagnostics":[]});
    save(
        db,
        "zeek_service_meta",
        json!({"key":"credential_master_key_id","value_json":json!(MASTER).to_string()}),
    )?;
    save(
        db,
        "zeek_service_meta",
        json!({"key":"credential_master_key_initialized",
        "value_json":initialized.to_string()}),
    )?;
    save(
        db,
        "zeek_credentials",
        json!({"id":snapshot["id"],"version":3,"created_at":STAMP,"updated_at":STAMP,
        "source":"system_keyring","kind":"provider_api_key","scope":"user","workspace_id":null,
        "env_var":null,"key_id":MASTER,"format_version":1,"ciphertext":{"$bytes":STANDARD.encode(bytes)},
        "snapshot_json":snapshot.to_string(),"revoked_at":null}),
    )
}

#[tokio::test]
async fn isolated_import_preserves_original_wrapped_credentials_without_opening_a_vault() {
    isolated(async |store| {
        let root = store.directory().to_owned();
        store
            .write(move |db| {
                start(db)?;
                let master = Master::from_encoded(&STANDARD.encode([7u8; 32])).unwrap();
                let secret = Secret::new(json!("local-synthetic-token")).unwrap();
                let identity = Identity {
                    credential_id: "credential_source",
                    workspace_id: None,
                    kind: Kind::ProviderApiKey,
                };
                let encrypted = master.seal(identity, &secret).unwrap();
                save_credential(db, &encrypted, true)?;
                assert_eq!(
                    configuration::import_history(db, &root)?,
                    Vec::<String>::new()
                );
                let saved: Vec<u8> = db.query_row(
                    "SELECT ciphertext FROM zeek_credentials WHERE id='credential_source'",
                    [],
                    |r| r.get(0),
                )?;
                assert_eq!(saved, encrypted);
                assert!(
                    master
                        .open(
                            Identity {
                                workspace_id: Some("other"),
                                ..identity
                            },
                            1,
                            &saved
                        )
                        .is_err()
                );
                assert_eq!(
                    master.open(identity, 1, &saved).unwrap().expose(),
                    secret.expose()
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn unconfirmed_master_reference_blocks_the_projection_instead_of_creating_a_key() {
    isolated(async |store| {
        let root = store.directory().to_owned();
        store
            .write(move |db| {
                start(db)?;
                save_credential(db, b"unusable", false)?;
                assert_eq!(
                    configuration::import_history(db, &root)?,
                    ["unresolved_credentials"]
                );
                assert!(
                    !db.prepare("SELECT 1 FROM zeek_credential_vault")?
                        .exists([])?
                );
                assert!(!db.prepare("SELECT 1 FROM zeek_credentials")?.exists([])?);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn same_provider_and_model_retain_their_id_and_version_after_profile_relocation() {
    isolated(async|store|{
        let root=store.directory().to_owned();
        let name="example";
        let entry=json!({"enabled":true,"id":"legacy","definition":{
            "name":name,"base_url":"http://127.0.0.1:1/v1","protocol":"openai_chat",
            "model_profiles":[{"name":"sample","vision":false,"tool_calling":true,
                "structured_output":false,"context_window_tokens":32768,"max_output_tokens":4096}]}});
        let raw=json!({"schema_version":"1.0","providers":{name:entry}}).to_string();
        fs::write(root.join("config.yaml"),&raw).unwrap();
        let source=digest(&json!({"identity":"legacy","workspace_id":null}))?;
        let id=format!("provider_{}",&source[7..39]);
        let expected=id.clone();
        store.write(move|db|{
            start(db)?;
            db.execute("INSERT INTO zeek_history_objects(path,size,sha256) VALUES('config.yaml',?,?)",
                params![raw.len(),&files::hash(Some(raw.as_bytes()))[7..]])?;
            let snapshot=json!({"id":id,"version":7,"created_at":STAMP,"updated_at":STAMP,
                "definition":entry["definition"],"enabled":true,"diagnostics":[],
                "source":{"scope":"user_zeek","scope_id":null,"path":"old/config.yaml","qualified_name":"user:example",
                    "writable":true,"digest":digest(&entry)?}});
            save(db,"zeek_providers",json!({"id":id,"version":7,"created_at":STAMP,"updated_at":STAMP,
                "root":"old","workspace_id":null,"source_key":name,"entry_json":entry.to_string(),
                "snapshot_json":snapshot.to_string(),"deleted":0,"activation_digest":null}))?;
            save(db,"zeek_provider_versions",json!({"provider_id":id,"version":7,
                "snapshot_json":snapshot.to_string()}))?;
            assert!(configuration::import_history(db,&root)?.is_empty());
            Ok(())
        }).await?;
        configuration::startup(store).await?;
        let binding=store.read(|db|providers::load_binding(db,None,"example/sample")).await?;
        assert_eq!(binding.source().id,expected);
        assert_eq!(binding.source().version,7);
        Ok(())
    }).await
}

#[tokio::test]
async fn a_historical_credential_cannot_be_mapped_to_an_unrelated_scope() {
    isolated(async|store|{
        let root=store.directory().to_owned();
        let result=store.write(move|db|{
            start(db)?;
            let snapshot=json!({"id":"credential_ref","version":1,"created_at":STAMP,"updated_at":STAMP,
                "source":"env","kind":"provider_api_key","label":"local","status":"env_missing",
                "env_var":"SYNTHETIC_MISSING_KEY","diagnostics":[]});
            save(db,"zeek_credentials",json!({"id":"credential_ref","version":1,"source":"env",
                "created_at":STAMP,"updated_at":STAMP,"kind":"provider_api_key","scope":"workspace",
                "workspace_id":null,"env_var":"SYNTHETIC_MISSING_KEY","format_version":1,
                "snapshot_json":snapshot.to_string()}))?;
            configuration::import_history(db,&root)
        }).await;
        assert_eq!(result.unwrap_err().status,409);
        Ok(())
    }).await
}
