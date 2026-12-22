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
    let binding = imported_definition(json!({})).await;
    assert!(binding.get("sdk_runtime_ref").is_none());
}

#[tokio::test]
async fn a_retained_worker_reference_is_immutable_metadata_after_offline_migration() {
    let previous = format!("sdk_{}", "1".repeat(64));
    let binding = imported_definition(
        json!({"integration_id":"chatbedrock","protocol":"bedrock_converse",
        "bedrock":{"region":"us-west-2"},"sdk_runtime_ref":previous}),
    )
    .await;
    assert_eq!(binding["sdk_runtime_ref"], previous);
    assert_eq!(binding["bedrock"]["region"], "us-west-2");
}

async fn imported_definition(overrides: Value) -> Value {
    let mut model = Value::Null;
    isolated(async|store|{
        let root=store.directory().to_owned();
        let name="example";
        let mut entry=json!({"enabled":true,"id":"legacy","definition":{
            "name":name,"base_url":"http://127.0.0.1:1/v1","protocol":"openai_chat",
            "model_profiles":[{"name":"sample","vision":false,"tool_calling":true,
                "structured_output":false,"context_window_tokens":32768,"max_output_tokens":4096}]}});
        entry["definition"].as_object_mut().unwrap().extend(overrides.as_object().unwrap().clone());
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
        assert!(!store.directory().join("provider-runtimes").exists());
        model=binding.definition().as_json().clone();
        Ok(())
    }).await;
    model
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

fn retained_workflow(db: &Connection, root: &Path) -> Result<String> {
    let manifest =
        json!({"name":"retained","version":"1.2.3","components":{"workflows":["workflow.json"]}});
    let flow = json!({"schema_version":"zeek.workflow/1","id":"audit","version":"1",
        "state_schema":{"type":"object","properties":{"note":{"type":"string"}}},"initial_state":{"note":"Audit"},
        "input_schema":{"type":"object","additionalProperties":false},"output_schema":{"type":"object"},
        "entry":"approve","nodes":{"approve":{"type":"approval","prompt":"Allow?",
            "decision_field":"accepted","input_schema":{"type":"object"},"bindings":{},
            "output_schema":{"type":"object","required":["accepted"],"properties":{"accepted":{"type":"boolean"}}}}},
        "edges":[{"from":"approve","to":"END"}],"output_bindings":{}});
    let target = root.join("plugins/user/retained-aabbccdd");
    fs::create_dir_all(&target).unwrap();
    let mut tree = json!({});
    for (file, item) in [("plugin.json", &manifest), ("workflow.json", &flow)] {
        let data = item.to_string();
        fs::write(target.join(file), &data).unwrap();
        tree[file] = json!({"digest":files::hash(Some(data.as_bytes())),"executable":false});
    }
    let hash = digest(&tree)?;
    let plan = "install_aabbccdd";
    let plugin = format!(
        "plugin_{}",
        &digest(&json!({"plan_id":plan,"name":"retained"}))?[7..39]
    );
    let id = format!(
        "workflow_{}",
        &digest(&json!({"plugin":plugin,"kind":"workflow","name":"audit"}))?[7..39]
    );
    let old = root.join("old/plugins/user/retained-aabbccdd");
    let reference = json!({"scope":"plugin","scope_id":null,"path":old.join("workflow.json"),"writable":false,
        "qualified_name":"plugin:user:retained/audit","digest":digest(&flow)?});
    let payload = json!({"target_root":old,"target_name":"retained","package":{"digest":hash,"executable_paths":[]}});
    save(
        db,
        "zeek_installation_plans",
        json!({"id":plan,"kind":"plugin","status":"completed",
        "payload_json":payload.to_string()}),
    )?;
    let package = json!({"id":plugin,"version":1,"name":"retained","created_at":STAMP,"updated_at":STAMP,
        "source":{"scope":"user_zeek","scope_id":null,"qualified_name":"plugin:user:retained",
            "writable":false,"path":old,"digest":hash},"enabled":true,"package_version":"1.2.3","package_digest":hash,
        "status":"installed","diagnostics":[],"components":[reference],"environment_id":null});
    save(
        db,
        "zeek_plugin_installations",
        json!({"id":plugin,"version":1,"name":"retained","root":old,
        "scope_key":"user","workspace_id":null,"deleted":0,"enabled":1,"environment_id":null,
        "plan_id":plan,"snapshot_json":package.to_string()}),
    )?;
    let resource = json!({"id":id,"version":1,"created_at":STAMP,"updated_at":STAMP,"source":reference,
        "name":"audit","description":"","template_document":flow,"node_types":["approval"],
        "enabled":false,"current_version_id":null,"diagnostics":[]});
    save(
        db,
        "zeek_resource_catalog",
        json!({"id":id,"version":1,"kind":"workflow","source_scope":"plugin",
        "source_key":"audit","workspace_id":null,"deleted":0,"source_digest":reference["digest"],
        "relative_path":"workflow.json","root":old,"enabled_override":0,"entry_json":flow.to_string(),
        "snapshot_json":resource.to_string()}),
    )?;
    save(
        db,
        "zeek_plugin_components",
        json!({"plugin_id":plugin,"resource_id":id,"enabled":0}),
    )?;
    Ok(id)
}

#[tokio::test]
async fn retained_plugin_workflow_is_relocated_without_enabling_a_template() {
    isolated(async |store| {
        let root = store.directory().to_owned();
        store
            .write(move |db| {
                start(db)?;
                let id = retained_workflow(db, &root)?;
                assert!(configuration::import_history(db, &root)?.is_empty());
                assert!(crate::workflows::import_history(db, &root)?.is_empty());
                configuration::verify_plugins_at(db, &root)?;
                let relocated = root.join("new");
                configuration::relocate_profile(db, &relocated)?;
                crate::workflows::relocate_profile(db, &relocated)?;
                let (active,enabled,path):(bool,bool,String)=db.query_row(
                "SELECT plugin_active,enabled_override,json_extract(snapshot_json,'$.source.path')
                 FROM zeek_workflows WHERE id=?",[id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
                assert!(!active && !enabled);
                let prefix = relocated.to_str().unwrap().trim_start_matches(r"\\?\");
                assert_eq!(
                    Path::new(&path),
                    Path::new(prefix).join("plugins/user/retained-aabbccdd/workflow.json")
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn altered_retained_plugin_is_inert_even_if_an_older_snapshot_was_enabled() {
    isolated(async |store| {
        let root = store.directory().to_owned();
        store
            .write(move |db| {
                start(db)?;
                retained_workflow(db, &root)?;
                fs::write(
                    root.join("plugins/user/retained-aabbccdd/extra.js"),
                    b"unapproved",
                )
                .unwrap();
                assert_eq!(
                    configuration::import_history(db, &root)?,
                    vec!["plugin_history_requires_review"]
                );
                let (blocked, enabled): (bool, bool) = db.query_row(
                    "SELECT blocked,json_extract(snapshot_json,'$.enabled') FROM zeek_plugins",
                    [],
                    |r| Ok((r.get(0)?, r.get(1)?)),
                )?;
                assert!(blocked && !enabled);
                Ok(())
            })
            .await
    })
    .await
}
