//! Exercise the same public operations used by the HTTP task owner.
//! All temporary profiles are isolated. No tests read a production credential or contact a model.
use std::path::Path;

use serde_json::{Value, json};
use zeekagent_models::client::Purpose;
use zeekagent_storage::{Call, Reply, RequestKey, Result, Store, conversations, providers};

#[path = "providers/aliases.rs"]
mod aliases;

async fn isolated(test: impl AsyncFnOnce(&Store, &Path) -> Result<()>) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path().join("data")).await.unwrap();
    let result = test(&store, root.path()).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

fn request(operation: &str, id: Option<&str>, body: Value) -> Call {
    let mut req = Call::new(operation);
    if let Some(id) = id {
        let key = if operation.ends_with("Credential") {
            "credential_id"
        } else {
            "provider_id"
        };
        req.path.insert(key.into(), id.into());
    }
    req.body = body;
    req
}

async fn invoke(store: &Store, req: Call, key: Option<&str>) -> Result<Reply> {
    let key = key
        .map(|key| {
            RequestKey::new(
                "POST",
                &format!(
                    "{}/{}",
                    req.operation,
                    req.parameter("provider_id").unwrap_or("")
                ),
                key,
                &req,
            )
        })
        .transpose()?;
    providers::dispatch(store, req, key).await
}

async fn post(store: &Store, req: Call, key: &str) -> Result<Value> {
    Ok(invoke(store, req, Some(key)).await?.body)
}

#[tokio::test]
async fn startup_limit_pins_probe_and_discovery_deadlines_without_lengthening_timeouts() {
    isolated(async |store, _| {
        let p = provider(store, None, "limited", "setup").await?;
        for (operation, limit, expected, key) in [
            ("testProvider", 3, 3, "short"),
            ("testProvider", 180, 20, "capped"),
            ("discoverProviderModels", 120, 120, "discover"),
        ] {
            let mut req = request(operation, Some(id(&p)), json!({}));
            req.prepared = json!({"service_limits":{"tool_timeout_seconds":limit}});
            let job = post(store, req, key).await?;
            assert_eq!(payload(store, &job).await?["timeout_seconds"], expected);
        }
        Ok(())
    })
    .await
}

fn scope(owner: Option<&str>) -> Value {
    json!({"scope":if owner.is_some(){"workspace"}else{"user"},"workspace_id":owner})
}

async fn workspace(store: &Store, path: &Path, name: &str) -> Result<String> {
    let root = path.join(name);
    std::fs::create_dir(&root).unwrap();
    let req = request(
        "createWorkspace",
        None,
        json!({"root_path":root,"aliases":[]}),
    );
    let key = RequestKey::new("POST", "/api/v1/workspaces", name, &req)?;
    let result = store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    Ok(id(&result.body).into())
}

fn id(value: &Value) -> &str {
    value["id"].as_str().unwrap()
}

fn definition(name: &str) -> Value {
    json!({"name":name,"protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1","model_profiles":[
        {"name":"model","max_output_tokens":1000,"context_window_tokens":8096,
            "vision":false,"tool_calling":true,"structured_output":true}
    ]})
}

fn registration(owner: Option<&str>, configured: Value) -> Call {
    request(
        "createProvider",
        None,
        json!({"enabled":true,"write_scope":scope(owner),"definition":configured}),
    )
}

async fn provider(store: &Store, owner: Option<&str>, name: &str, key: &str) -> Result<Value> {
    post(store, registration(owner, definition(name)), key).await
}

async fn credential(store: &Store, owner: Option<&str>, kind: &str, key: &str) -> Result<String> {
    let req = request(
        "createCredential",
        None,
        json!({
            "source":"env","kind":kind,"env_var":"ZEEKAGENT_TEST_ONLY_SYNTHETIC_MISSING_37952",
            "label":"Test variable","write_scope":scope(owner)
        }),
    );
    let data = post(store, req, key).await?;
    Ok(id(&data).into())
}

async fn profile_access(store: &Store, reference: String) -> Result<()> {
    use zeekagent_models::{
        Message, ModelRequest,
        client::{Access, Invocation},
        payload,
    };
    let binding = store
        .read(move |db| providers::load_binding(db, None, &reference))
        .await?;
    let preview =
        payload::prepare(&binding, &ModelRequest::chat(vec![Message::user("hello")])).unwrap();
    let invocation = Invocation {
        session_id: Some("synthetic-session".into()),
        workspace_id: None,
        generation: 1,
        operation_id: "synthetic-operation".into(),
    };
    let access = Access {
        binding: &binding,
        invocation: &invocation,
        purpose: Purpose::Inference,
        ordinal: 0,
        method: "POST",
        endpoint: preview.endpoint(),
        proxy: None,
        auth: binding.definition().route().auth,
        credential_ref: None,
        body_digest: [0; 32],
        request_digest: [0; 32],
    };
    let _ = providers::resolve_credential(store, &access).await?;
    Ok(())
}

#[tokio::test]
async fn revoking_a_source_file_invalidates_access_without_opening_the_configuration_page() {
    isolated(async |store, _| {
        provider(store, None, "live", "create").await?;
        std::fs::write(store.directory().join("config.yaml"), "providers: {}\n").unwrap();
        assert!(profile_access(store, "live/model".into()).await.is_err());
        assert!(
            store
                .read(|db| providers::load_binding(db, None, "live/model"))
                .await
                .is_err()
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn only_an_explicit_named_cloud_profile_is_eligible_and_no_credential_is_recorded() {
    isolated(async |store,root|{
        let path=root.join("credentials");
        let account="[selected]\naws_access_key_id=EXAMPLE\naws_secret_access_key=synthetic-private\n";
        std::fs::write(&path,account).unwrap();
        let mut raw=definition("aws");
        raw["protocol"]=json!("bedrock_converse");
        raw["integration_id"]=json!("chatbedrock");
        raw["bedrock"]=json!({"region":"us-east-1"});
        raw["cloud_identity"]=json!({"mode":"aws_profile","profile":"selected","credentials_path":path});
        let result=post(store,registration(None,raw),"register").await?;
        assert!(!result.to_string().contains("synthetic-private"));
        profile_access(store,"aws/model".into()).await?;
        std::fs::write(&path,format!("{account}{account}")).unwrap();
        assert_eq!(profile_access(store,"aws/model".into()).await.unwrap_err().code,"credential_unavailable");
        std::fs::write(&path,"[other]\naws_access_key_id=EXAMPLE\naws_secret_access_key=synthetic-private\n").unwrap();
        assert_eq!(profile_access(store,"aws/model".into()).await.unwrap_err().code,"credential_unavailable");
        std::fs::write(&path,format!("{account}credential_process=example\n")).unwrap();
        assert_eq!(profile_access(store,"aws/model".into()).await.unwrap_err().code,"credential_unavailable");
        store.read(|db|{
            let found:bool=db.query_row(
                "SELECT EXISTS(SELECT 1 FROM zeek_events WHERE instr(payload_json,'synthetic-private')>0
                 UNION ALL SELECT 1 FROM zeek_idempotency WHERE instr(response_json,'synthetic-private')>0)",
                [],|r|r.get(0),
            )?;
            assert!(!found);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn profile_reader_rejects_a_hard_link_at_the_authorized_name() {
    isolated(async |store, root| {
        let profile = root.join("profile.ini");
        std::fs::write(
            &profile,
            "[selected]\nhost=http://127.0.0.1:1\ntoken=example\n",
        )
        .unwrap();
        let mut raw = definition("databricks");
        raw["integration_id"] = json!("chatdatabricks");
        raw["cloud_identity"] =
            json!({"mode":"databricks_profile","profile":"selected","config_path":profile});
        post(store, registration(None, raw), "register").await?;
        profile_access(store, "databricks/model".into()).await?;
        std::fs::hard_link(&profile, root.join("alias.ini")).unwrap();
        assert_eq!(
            profile_access(store, "databricks/model".into())
                .await
                .unwrap_err()
                .code,
            "credential_unavailable"
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn unsupported_native_dependencies_are_explicit_and_never_resolved_as_general_chat() {
    isolated(async |store, _| {
        let catalog = invoke(
            store,
            request("listProviderIntegrations", None, Value::Null),
            None,
        )
        .await?;
        let definitions = catalog.body["items"].as_array().unwrap();
        assert_eq!(definitions.len(), 83);
        for id in ["chatapplefoundationmodels", "spendguardchatmodel"] {
            let integration = definitions.iter().find(|entry| entry["id"] == id).unwrap();
            assert_eq!(integration["implementation_status"], "pending");
            assert_eq!(integration["supported_protocols"], json!([]));
        }
        let mut azure = definition("cli");
        azure["integration_id"] = json!("azurechatopenai");
        azure["azure_openai"] = json!({"api_version":"2024-06-01"});
        azure["cloud_identity"] = json!({"mode":"azure_cli","tenant_id":"test"});
        let configured = post(store, registration(None, azure), "azure").await?;
        assert_eq!(configured["enabled"], false);
        assert_eq!(
            configured["diagnostics"][0]["code"],
            "model_capability_unsupported"
        );
        assert_eq!(
            probe(store, &configured, "deny").await.unwrap_err().status,
            422
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn model_installations_are_not_required_by_the_native_stack_and_historical_references_stay_bound()
 {
    isolated(async |store, _| {
        let mut model = definition("local");
        model["integration_id"] = json!("chatgroq");
        let registration = registration(None, model.clone());
        let configured = post(store, registration, "native").await?;
        let first = store
            .read(|db| providers::load_binding(db, None, "local/model"))
            .await?;
        let previous = format!("sdk_{}", "a".repeat(64));
        model["sdk_runtime_ref"] = json!(previous);
        let second = versioned(
            store,
            "patchProvider",
            &configured,
            json!({"definition":model}),
            None,
        )
        .await?;
        assert_eq!(second.body["definition"]["sdk_runtime_ref"], previous);
        store
            .read(move |db| {
                let selected = providers::load_binding(db, None, "local/model")?;
                assert_ne!(selected.fingerprint(), first.fingerprint());
                assert_eq!(
                    providers::verify_access(db, &first, None, Purpose::Inference, 0)
                        .unwrap_err()
                        .status,
                    409
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn the_live_catalog_describes_native_constraints_instead_of_obsolete_installer_actions() {
    isolated(async |store, _| {
        let catalog = invoke(
            store,
            request("listProviderIntegrations", None, Value::Null),
            None,
        )
        .await?;
        let rows = catalog.body["items"].as_array().unwrap();
        for item in rows {
            let constraints = item["constraints"].to_string().to_ascii_lowercase();
            assert!(
                !["install", "sdk", "langchain", "python"]
                    .iter()
                    .any(|part| constraints.contains(part)),
                "Obsolete requirement on {}",
                item["id"]
            );
            if item["id"] == "chatbedrock" {
                assert!(constraints.contains("region"));
            }
            if item["id"] == "azurechatopenai" {
                assert!(constraints.contains("azure cli") && constraints.contains("deployment"));
            }
            if item["implementation_status"] == "pending" {
                assert!(!item["constraints"].as_array().unwrap().is_empty());
            }
        }
        Ok(())
    })
    .await
}

async fn probe(store: &Store, provider: &Value, key: &str) -> Result<Value> {
    post(
        store,
        request("testProvider", Some(id(provider)), json!({})),
        key,
    )
    .await
}

async fn payload(store: &Store, accepted: &Value) -> Result<Value> {
    let job = accepted["job_id"].as_str().unwrap().to_owned();
    store
        .read(move |db| {
            let raw: String = db.query_row(
                "SELECT payload_json FROM zeek_jobs WHERE id=?",
                [job],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str(&raw)?)
        })
        .await
}

async fn versioned(
    store: &Store,
    operation: &str,
    resource: &Value,
    body: Value,
    key: Option<&str>,
) -> Result<Reply> {
    let mut req = request(operation, Some(id(resource)), body);
    req.version = resource["version"].as_i64();
    invoke(store, req, key).await
}

async fn preview(store: &Store, resource: &Value, owner: Option<&str>) -> Result<Value> {
    Ok(versioned(
        store,
        "previewProviderScopeMigration",
        resource,
        json!({"write_scope":scope(owner)}),
        None,
    )
    .await?
    .body)
}

async fn migrate(
    store: &Store,
    resource: &Value,
    plan: &Value,
    consent: bool,
    key: &str,
) -> Result<Value> {
    Ok(versioned(store,"migrateProviderScope",resource,json!({
        "write_scope":plan["target_scope"],"preview_digest":plan["digest"],"copy_credentials":consent,
    }),Some(key)).await?.body)
}

#[tokio::test]
async fn disallowed_owner_or_purpose_cannot_reach_a_provider_job() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "private").await?;
        let other = workspace(store, root, "other").await?;
        let secret = credential(store, Some(&ws), "provider_api_key", "secret").await?;
        let wrong = credential(store, None, "mcp_token", "wrong").await?;
        for (name, owner, reference) in [
            ("global", None, &secret),
            ("foreign", Some(other.as_str()), &secret),
            ("purpose", Some(ws.as_str()), &wrong),
        ] {
            let mut raw = definition(name);
            raw["credential_ref"] = json!(reference);
            let p = post(store, registration(owner, raw), name).await?;
            assert_eq!(probe(store, &p, "deny").await.unwrap_err().status, 403);
        }
        store
            .read(|db| {
                assert_eq!(
                    db.query_row("SELECT count(*) FROM zeek_jobs", [], |r| r.get::<_, i64>(0))?,
                    0
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn explicit_source_id_is_distinct_from_workspace_override_and_name_shadowing() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "team").await?;
        let global = provider(store, None, "team model", "global").await?;
        let mut local = definition("team model");
        local["model_profiles"][0]["name"] = json!("local");
        let local = post(store, registration(Some(&ws), local), "local").await?;
        store
            .read(move |db| {
                assert_eq!(
                    providers::load_binding(db, None, "team%20model/model")?
                        .source()
                        .id,
                    id(&global)
                );
                assert_eq!(
                    providers::load_binding(db, Some(&ws), "team model/local")?
                        .source()
                        .id,
                    id(&local)
                );
                let blocked = providers::load_binding(db, Some(&ws), "team model/model")
                    .err()
                    .unwrap();
                assert_eq!(blocked.status, 404);
                let explicit = format!("{}/model", id(&global));
                let route = providers::load_binding(db, Some(&ws), &explicit)?;
                assert_eq!(route.model_ref().as_deref(), Some(explicit.as_str()));
                providers::verify_access(db, &route, Some(&ws), Purpose::Inference, 0)?;
                assert!(
                    providers::load_binding(db, None, &format!("{}/local", id(&local))).is_err()
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_workspace_endpoint_edit_without_activation_invalidates_frozen_access() {
    isolated(async |store,root|{
        let ws=workspace(store,root,"project").await?;
        let p=provider(store,Some(&ws),"local","register").await?;
        let id=id(&p).to_owned();
        store.write(move |db|{
            let frozen=providers::load_binding(db,Some(&ws),"local/model")?;
            db.execute(
                "UPDATE zeek_providers SET entry_json=json_set(entry_json,'$.definition.base_url','https://other.invalid'),
                   snapshot_json=json_set(snapshot_json,'$.definition.base_url','https://other.invalid') WHERE id=?",
                [id]
            )?;
            let error=providers::verify_access(db,&frozen,Some(&ws),Purpose::Inference,0).unwrap_err();
            assert_eq!(error.status,403);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn a_revoked_credential_invalidates_an_already_queued_probe() {
    isolated(async |store, _| {
        let secret = credential(store, None, "provider_api_key", "secret").await?;
        let mut raw = definition("primary");
        raw["credential_ref"] = json!(secret);
        let p = post(store, registration(None, raw), "register").await?;
        let accepted = probe(store, &p, "test").await?;
        let frozen = payload(store, &accepted).await?;
        let binding = store
            .read(|db| providers::load_binding(db, None, "primary/model"))
            .await?;
        let record = invoke(
            store,
            request("getCredential", Some(&secret), Value::Null),
            None,
        )
        .await?
        .body;
        assert_eq!(record["status"], "env_missing");
        versioned(store, "deleteCredential", &record, Value::Null, None).await?;
        store
            .read(move |db| {
                let failure = providers::load_job_binding(db, &frozen).err().unwrap();
                assert_eq!(failure.status, 409);
                assert!(
                    providers::verify_access(db, &binding, None, Purpose::Inference, 1).is_err()
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_disabled_provider_does_not_leave_an_admitted_job_waiting_for_recovery() {
    isolated(async |store, _| {
        let p = provider(store, None, "one", "register").await?;
        let frozen = payload(store, &probe(store, &p, "test").await?).await?;
        versioned(store, "patchProvider", &p, json!({"enabled":false}), None).await?;
        store
            .read(move |db| {
                assert_eq!(
                    providers::load_job_binding(db, &frozen)
                        .err()
                        .unwrap()
                        .status,
                    409
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn independent_embedding_credential_revision_must_match_before_admission() {
    isolated(async |store, _| {
        let secret = credential(store, None, "provider_api_key", "secret").await?;
        let mut raw = definition("two");
        raw["embedding_profile"] = json!({"base_url":"http://127.0.0.1:1/embedding","model":"index",
            "dimensions":16,"credential_ref":secret});
        let p = post(store, registration(None, raw), "register").await?;
        let body = json!({"test_kind":"embedding"});
        let job = post(store, request("testProvider", Some(id(&p)), body), "embed").await?;
        let payload = payload(store, &job).await?;
        store
            .read(move |db| {
                let target = providers::load_job_binding(db, &payload)?;
                assert!(target.model().is_none());
                providers::verify_access(db, &target, None, Purpose::Embedding, 1)?;
                assert!(
                    providers::verify_access(db, &target, None, Purpose::Embedding, 0).is_err()
                );
                assert!(
                    providers::verify_access(db, &target, None, Purpose::Inference, 1).is_err()
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn repeated_submission_replays_only_the_same_provider_job_and_never_changes_its_route() {
    isolated(async |store, _| {
        let p = provider(store, None, "one", "register").await?;
        let first = probe(store, &p, "test").await?;
        assert_eq!(probe(store, &p, "test").await?, first);
        let different = post(
            store,
            request(
                "testProvider",
                Some(id(&p)),
                json!({"test_kind":"embedding"}),
            ),
            "test",
        )
        .await;
        assert_eq!(different.unwrap_err().code, "idempotency_conflict");
        let frozen = payload(store, &first).await?;
        let mut next = definition("one");
        next["base_url"] = json!("http://127.0.0.1:1/other");
        versioned(store, "patchProvider", &p, json!({"definition":next}), None).await?;
        assert_eq!(probe(store, &p, "test").await?, first);
        store
            .read(move |db| {
                assert_eq!(
                    providers::load_job_binding(db, &frozen)
                        .err()
                        .unwrap()
                        .status,
                    409
                );
                assert_eq!(
                    db.query_row("SELECT count(*) FROM zeek_jobs", [], |r| r.get::<_, i64>(0))?,
                    1
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn selected_provider_cannot_be_deleted_while_its_native_job_is_pending() {
    isolated(async |store, _| {
        let p = provider(store, None, "one", "register").await?;
        let job = probe(store, &p, "probe").await?;
        let error = versioned(store, "deleteProvider", &p, Value::Null, None)
            .await
            .unwrap_err();
        assert_eq!(error.status, 409);
        assert_eq!(
            error.details["dependencies"][0],
            format!("job:{}", job["job_id"].as_str().unwrap())
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn stable_provider_paging_survives_updates_and_rejects_cross_workspace_replay() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "project").await?;
        provider(store, None, "a", "first").await?;
        let b = provider(store, None, "b", "second").await?;
        let mut req = request("listProviders", None, Value::Null);
        req.query.insert("limit".into(), "1".into());
        let result = invoke(store, req, None).await?.body;
        let next = result["next_cursor"].as_str().unwrap().to_owned();
        versioned(store, "patchProvider", &b, json!({"enabled":false}), None).await?;
        let mut req = request("listProviders", None, Value::Null);
        req.query.insert("cursor".into(), next.clone());
        let later = invoke(store, req, None).await?.body;
        assert_eq!(later["items"][0]["id"], id(&b));
        assert_eq!(later["items"][0]["enabled"], true);
        let mut req = request("listProviders", None, Value::Null);
        req.query.insert("cursor".into(), next);
        req.query.insert("workspace_id".into(), ws);
        assert_eq!(invoke(store, req, None).await.unwrap_err().status, 400);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_move_copies_only_confirmed_references_and_preserves_the_original_credential() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "project").await?;
        let secret = credential(store, None, "provider_api_key", "secret").await?;
        let mut raw = definition("primary");
        raw["credential_ref"] = json!(secret);
        raw["embedding_profile"] = json!({"base_url":"http://127.0.0.1:1/embed","model":"index",
            "dimensions":4,"credential_ref":secret});
        let p = post(store, registration(None, raw), "register").await?;
        let plan = preview(store, &p, Some(&ws)).await?;
        assert_eq!(plan["credential_copies"], json!([secret]));
        assert_eq!(
            migrate(store, &p, &plan, false, "denied")
                .await
                .unwrap_err()
                .status,
            422
        );
        let moved = migrate(store, &p, &plan, true, "confirm").await?;
        assert_eq!(migrate(store, &p, &plan, true, "confirm").await?, moved);
        let target = &moved["provider"];
        let copied = &moved["copied_credential_ids"][0];
        assert_ne!(copied, &secret);
        assert_eq!(&target["definition"]["credential_ref"], copied);
        assert_eq!(
            &target["definition"]["embedding_profile"]["credential_ref"],
            copied
        );
        let original = invoke(
            store,
            request("getCredential", Some(&secret), Value::Null),
            None,
        )
        .await?;
        assert_eq!(original.version, Some(1));
        let back = preview(store, target, None).await?;
        let restored = migrate(store, target, &back, true, "back").await?;
        assert_eq!(restored["provider"]["id"], id(&p));
        assert!(restored["provider"]["version"].as_u64().unwrap() > 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn preview_stales_when_another_profile_is_published() {
    isolated(async |store, root| {
        let ws = workspace(store, root, "project").await?;
        let first = provider(store, None, "moving", "first").await?;
        let plan = preview(store, &first, Some(&ws)).await?;
        provider(store, Some(&ws), "other", "second").await?;
        assert_eq!(
            migrate(store, &first, &plan, false, "attempt")
                .await
                .unwrap_err()
                .status,
            412
        );
        let current = invoke(
            store,
            request("getProvider", Some(id(&first)), Value::Null),
            None,
        )
        .await?;
        assert_eq!(current.body, first);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn global_default_blocks_narrowing_the_only_visible_provider() {
    isolated(async |store,root|{
        let ws=workspace(store,root,"project").await?;
        let p=provider(store,None,"global","register").await?;
        store.write(|db|{
            db.execute("UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref','global/model')",[])?;
            Ok(())
        }).await?;
        let plan=preview(store,&p,Some(&ws)).await?;
        assert_eq!(plan["blockers"],json!(["configuration:user"]));
        assert_eq!(migrate(store,&p,&plan,false,"denied").await.unwrap_err().status,409);
        Ok(())
    }).await
}

#[tokio::test]
async fn provider_removal_compares_versions_and_retracts_live_routes() {
    isolated(async |store, _| {
        let original = provider(store, None, "temporary", "register").await?;
        let latest = versioned(
            store,
            "patchProvider",
            &original,
            json!({"enabled":false}),
            None,
        )
        .await?
        .body;
        assert_eq!(
            versioned(store, "deleteProvider", &original, Value::Null, None)
                .await
                .unwrap_err()
                .status,
            412
        );
        assert_eq!(
            versioned(store, "deleteProvider", &latest, Value::Null, None)
                .await?
                .status,
            204
        );
        store
            .read(|db| {
                assert_eq!(
                    providers::load_binding(db, None, "temporary/model")
                        .err()
                        .unwrap()
                        .status,
                    404
                );
                assert!(
                    !db.prepare("SELECT 1 FROM zeek_model_bindings")?
                        .exists([])?
                );
                Ok(())
            })
            .await
    })
    .await
}
