//! Exercise source loading and durable publication with real isolated files and SQL projections.
use serde_json::{Value, json};
use std::{fs, path::Path};
use zeekagent_storage::{
    Call, Reply, RequestKey, Result, Store, configuration, conversations, providers,
};

async fn isolated(check: impl AsyncFnOnce(&Store, &Path) -> Result<()>) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path().join("profile")).await.unwrap();
    let result = check(&store, root.path()).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

async fn workspace(store: &Store, root: &Path) -> Result<String> {
    fs::create_dir_all(root.join(".zeek")).unwrap();
    let mut req = Call::new("createWorkspace");
    req.body = json!({"root_path":root});
    let token = RequestKey::new("POST", "/workspaces", "create", &req)?;
    let result = store
        .mutate(req, token, conversations::prepare, conversations::handle)
        .await?;
    Ok(result.body["id"].as_str().unwrap().to_owned())
}

async fn get(store: &Store, id: Option<&str>) -> Result<Reply> {
    let mut req = Call::new(if id.is_some() {
        "getWorkspaceConfiguration"
    } else {
        "getServiceSettings"
    });
    if let Some(id) = id {
        req.path.insert("workspace_id".into(), id.into());
    }
    configuration::dispatch(store, req, None).await
}

async fn patch(
    store: &Store,
    id: Option<&str>,
    version: i64,
    body: Value,
    key: &str,
) -> Result<Reply> {
    let mut req = Call::new(if id.is_some() {
        "patchWorkspaceConfiguration"
    } else {
        "patchServiceSettings"
    });
    req.version = Some(version);
    req.body = body;
    if let Some(id) = id {
        req.path.insert("workspace_id".into(), id.into());
    }
    let token = RequestKey::new("PATCH", id.unwrap_or("settings"), key, &req)?;
    configuration::dispatch(store, req, Some(token)).await
}

#[tokio::test]
async fn service_file_origins_are_validated_before_launch() {
    isolated(async |store, _| {
        let path = store.directory().join("config.yaml");
        fs::write(
            &path,
            b"settings:\n  allowed_origins: [https://remote.example]\n",
        )
        .unwrap();
        assert_eq!(configuration::startup(store).await.unwrap_err().status, 422);
        fs::write(
            &path,
            b"settings:\n  allowed_origins: ['http://localhost:4123', 'https://[::1]:5566']\n",
        )
        .unwrap();
        configuration::startup(store).await?;
        assert_eq!(
            get(store, None).await?.body["allowed_origins"]
                .as_array()
                .unwrap()
                .len(),
            2
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn managed_yaml_rejects_ambiguous_documents_without_overwriting_them() {
    isolated(async |store, _| {
        let path = store.directory().join("config.yaml");
        for raw in [
            "settings: {memory: {top_k: 2, top_k: 3}}",
            "settings: {first: &name shared, second: *name}",
            "settings: {memory: {top_k: .nan}}",
            "settings:\n  true: accidental_nonstring\n",
            "settings: !!str text",
            "settings: {}\n---\nproviders: {}",
            "settings: {limits:{hard_budget:20}}",
            "settings: {old: 2019-02-01}",
            "schema_version: '42'",
        ] {
            fs::write(&path, raw).unwrap();
            assert_eq!(get(store, None).await.unwrap_err().status, 422, "{raw}");
            assert_eq!(fs::read_to_string(&path).unwrap(), raw);
        }
        Ok(())
    })
    .await
}

#[tokio::test]
async fn workspace_reset_inherits_later_user_changes_and_preserves_unrelated_keys() {
    isolated(async |store, root| {
        let ws = root.join("ws");
        let id = workspace(store, &ws).await?;
        let path = ws.join(".zeek/config.yaml");
        fs::write(
            &path,
            b"settings:\n  permissions: {max_level: workspace_readonly}\n",
        )
        .unwrap();
        configuration::startup(store).await?;
        let global = patch(store, None, 1, json!({"memory":{"top_k":8}}), "default").await?;
        assert_eq!(global.body["allowed_origins"], json!([]));
        let initial = get(store, Some(&id)).await?;
        assert_eq!(initial.body["overrides"], json!({}));
        assert_eq!(initial.body["effective"]["memory"]["top_k"], 8);
        let local = patch(
            store,
            Some(&id),
            initial.version.unwrap(),
            json!({"memory":{"retrieval_enabled":false,"top_k":11}}),
            "set",
        )
        .await?;
        assert_eq!(local.body["inherited"]["memory"]["top_k"], 8);
        assert_eq!(local.body["effective"]["memory"]["top_k"], 11);
        let reset = patch(
            store,
            Some(&id),
            local.version.unwrap(),
            json!({"reset_fields":["memory.top_k"]}),
            "reset",
        )
        .await?;
        assert_eq!(
            reset.body["overrides"],
            json!({"memory":{"retrieval_enabled":false}})
        );
        patch(
            store,
            None,
            global.version.unwrap(),
            json!({"memory":{"top_k":10}}),
            "second",
        )
        .await?;
        let latest = get(store, Some(&id)).await?;
        assert_eq!(latest.body["effective"]["memory"]["top_k"], 10);
        assert!(latest.version > reset.version);
        assert!(
            fs::read_to_string(path)
                .unwrap()
                .contains("workspace_readonly")
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn an_external_edit_invalidates_the_readers_version() {
    isolated(async |store, _| {
        let first = get(store, None).await?;
        let path = store.directory().join("config.yaml");
        let raw = b"settings:\n  memory: {top_k: 13}\n";
        fs::write(&path, raw).unwrap();
        let conflict = patch(
            store,
            None,
            first.version.unwrap(),
            json!({"memory":{"top_k":11}}),
            "stale",
        )
        .await
        .unwrap_err();
        assert_eq!(conflict.status, 412);
        assert_eq!(fs::read(&path).unwrap(), raw);
        assert_eq!(get(store, None).await?.body["memory"]["top_k"], 13);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn workspace_patch_cannot_change_global_control_fields() {
    isolated(async |store, root| {
        let dir = root.join("ws");
        let id = workspace(store, &dir).await?;
        let first = get(store, Some(&id)).await?;
        for body in [
            json!({"limits":{"concurrent_runs":10}}),
            json!({"memory":{"embedding_provider_ref":"untrusted"}}),
            json!({"reset_fields":["memory.embedding_provider_ref"]}),
            json!({"memory":{"top_k":9},"reset_fields":["memory.top_k"]}),
            json!({"reset_fields":["model_ref","model_ref"]}),
            json!({"context":{"fact_boundary_turns":9}}),
        ] {
            assert_eq!(
                patch(store, Some(&id), first.version.unwrap(), body, "rejected")
                    .await
                    .unwrap_err()
                    .status,
                422
            );
        }
        assert!(!dir.join(".zeek/config.yaml").exists());
        Ok(())
    })
    .await
}

fn definition(url: &str) -> Value {
    json!({"schema_version":"1.0","providers":{"offline":{"id":"same-source","enabled":true,
        "definition":{"name":"offline","protocol":"openai_chat","base_url":url,
            "model_profiles":[{"name":"short","vision":false,"tool_calling":true,
            "structured_output":false,"context_window_tokens":32768,"max_output_tokens":4096}]}}}})
}

#[tokio::test]
async fn an_untrusted_workspace_provider_requires_explicit_activation_after_an_endpoint_edit() {
    isolated(async |store, root| {
        let dir = root.join("ws");
        let id = workspace(store, &dir).await?;
        let path = dir.join(".zeek/config.yaml");
        fs::write(&path, definition("http://127.0.0.1:8080/v1").to_string()).unwrap();
        let mut list = Call::new("listProviders");
        list.query.insert("workspace_id".into(), id.clone());
        let data = providers::dispatch(store, list, None).await?.body;
        let record = &data["items"][0];
        assert_eq!(record["enabled"], false);
        let mut activate = Call::new("patchProvider");
        activate.path.insert(
            "provider_id".into(),
            record["id"].as_str().unwrap().to_owned(),
        );
        activate.version = record["version"].as_i64();
        activate.body = json!({"enabled":true});
        assert_eq!(
            providers::dispatch(store, activate, None).await?.body["enabled"],
            true
        );
        fs::write(&path, definition("http://127.0.0.1:8081/v1").to_string()).unwrap();
        configuration::refresh(store, Some(&id)).await?;
        store
            .read(move |db| {
                assert_eq!(
                    providers::load_binding(db, Some(&id), "offline/short")
                        .err()
                        .unwrap()
                        .status,
                    403
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn disconnected_workspace_root_is_not_rebound_by_path() {
    isolated(async |store, root| {
        let path = root.join("ws");
        let id = workspace(store, &path).await?;
        let prior = get(store, Some(&id)).await?;
        fs::rename(&path, root.join("original")).unwrap();
        fs::create_dir(&path).unwrap();
        let error = patch(
            store,
            Some(&id),
            prior.version.unwrap(),
            json!({"harness_mode":"sim"}),
            "set",
        )
        .await
        .unwrap_err();
        assert_eq!(error.status, 409);
        assert!(!path.join(".zeek").exists());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn an_unchanged_initial_settings_projection_is_not_a_new_service_write() {
    isolated(async |store, _| {
        store
            .write(|db| {
                db.execute_batch(
                    "CREATE TEMP TABLE no_op_writes(id INTEGER PRIMARY KEY);
                 CREATE TEMP TRIGGER observe_no_op AFTER UPDATE ON main.zeek_settings
                 WHEN old.version=new.version AND old.body=new.body
                 BEGIN INSERT INTO no_op_writes(id) VALUES(NULL); END;",
                )?;
                Ok(())
            })
            .await?;
        configuration::startup(store).await?;
        let unchanged = store
            .write(|db| {
                Ok(db.query_row("SELECT count(*) FROM no_op_writes", [], |r| {
                    r.get::<_, i64>(0)
                })?)
            })
            .await?;
        assert_eq!(unchanged, 0);
        assert_eq!(get(store, None).await?.version, Some(1));
        Ok(())
    })
    .await
}
