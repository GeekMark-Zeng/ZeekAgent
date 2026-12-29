//! Test memories via the same SQLite service and issued job/session receipts.
#[path = "configuration_memory/maintenance.rs"]
mod maintenance;
#[path = "configuration_memory/transfer.rs"]
mod transfer;
use serde_json::{Value, json};
use std::sync::Arc;
use std::{fs, path::Path};
use zeekagent_storage::{
    Call, Reply, RequestKey, Result, Store, configuration, conversations, execution, hyper, memory,
    providers,
};

async fn isolated(f: impl AsyncFnOnce(&Arc<Store>, &Path) -> Result<()>) {
    let dir = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(dir.path().join("data")).await.unwrap());
    configuration::startup(&store).await.unwrap();
    let result = f(&store, dir.path()).await;
    Arc::try_unwrap(store)
        .ok()
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    result.unwrap()
}

fn call(store: &Arc<Store>, name: &str) -> Call {
    let mut req = Call::new(name);
    req.epoch = store.epoch().into();
    req
}

async fn post(store: &Arc<Store>, operation: &str, key: &str, body: Value) -> Result<Value> {
    let mut req = call(store, operation);
    req.body = body;
    let token = RequestKey::new("POST", operation, key, &req)?;
    let response = if operation == "createProvider" || operation == "createCredential" {
        providers::dispatch(store, req, Some(token)).await?
    } else if operation == "createSkill" {
        configuration::dispatch(store, req, Some(token)).await?
    } else if operation == "createWorkspace" {
        store
            .mutate(req, token, conversations::prepare, conversations::handle)
            .await?
    } else {
        memory::dispatch(store, req, Some(token)).await?
    };
    Ok(response.body)
}

async fn workspace(store: &Arc<Store>, path: &Path) -> Result<Value> {
    fs::create_dir_all(path).unwrap();
    post(
        store,
        "createWorkspace",
        path.file_name().unwrap().to_str().unwrap(),
        json!({"root_path":path}),
    )
    .await
}

async fn manual(store: &Arc<Store>, key: &str, text: &str) -> Result<Value> {
    post(
        store,
        "createMemory",
        key,
        json!({"content":text,"category":"preference","never_forget":true}),
    )
    .await
}
fn id(value: &Value) -> &str {
    value["id"].as_str().unwrap()
}
async fn request(store: &Arc<Store>, operation: &str, row: &Value, body: Value) -> Result<Reply> {
    let mut req = call(store, operation);
    req.body = body;
    req.path.insert("memory_id".into(), id(row).into());
    req.version = row["version"].as_i64();
    let key = if operation.contains("Hyper") && !operation.starts_with("get") {
        Some(RequestKey::new("POST", operation, id(row), &req)?)
    } else {
        None
    };
    memory::dispatch(store, req, key).await
}

async fn search(store: &Arc<Store>, query: &str) -> Result<Vec<Value>> {
    let mut req = call(store, "searchMemories");
    req.body = json!({"query":query,"scope":"user","mode":"keyword"});
    Ok(memory::dispatch(store, req, None).await?.body["items"]
        .as_array()
        .unwrap()
        .clone())
}

async fn model(store: &Arc<Store>) -> Result<Value> {
    post(store,"createProvider","model",json!({"write_scope":{"scope":"user"},"enabled":true,
        "definition":{"name":"fixture","protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1",
        "model_profiles":[{"name":"test","vision":false,"tool_calling":true,"structured_output":false,
            "context_window_tokens":32000,"max_output_tokens":4096}]}})).await
}

async fn execution_context(store: &Arc<Store>, text: &str) -> Result<(execution::Lease, String)> {
    model(store).await?;
    begin(store, text).await
}

async fn begin(store: &Arc<Store>, text: &str) -> Result<(execution::Lease, String)> {
    let mut req = call(store, "createSessionFromMessage");
    req.body = json!({"workspace_id":null,"execution_mode":"trusted_local","permission_level":"workspace_full",
        "model_ref":"fixture/test","harness_mode":"standard","input":{"content_blocks":[{"type":"text","text":text}],
        "selected_skill_ids":[],"mentioned_agents":[]}});
    let key = RequestKey::new("POST", "/sessions", "turn", &req)?;
    let (req, key) = conversations::refresh_for_admission(store, req, key)
        .await?
        .unwrap();
    store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    let req = call(store, "execute");
    store
        .write(move |db| {
            let lease =
                execution::claim(db, &req, "memoryAgent", execution::Limits::new(2))?.unwrap();
            let actor = execution::begin_invocation(
                db,
                &req,
                &lease,
                &execution::InvocationSpec::main("agent", "fixture/test"),
            )?;
            Ok((lease, id(&actor.snapshot).to_owned()))
        })
        .await
}

#[tokio::test]
async fn explicit_tool_write_requires_this_turn_and_replay_never_resurrects_a_forgotten_fact() {
    isolated(async|store,_|{
        let text="Remember that I prefer short status reports.";
        let (owner,actor)=execution_context(store,text).await?;
        let args=json!({"content":"Use short status reports.","category":"preference","source_quote":text});
        let invoke=async|args:Value|{
            let owner=owner.clone();
            let actor=actor.clone();
            let req=call(store,"remember");
            store.write(move|db|memory::remember(db,&req,&owner,&actor,"tool-1",&args)).await
        };
        let mut wrong=args.clone();
        wrong["source_quote"]=json!("Not present in this request.");
        assert_eq!(invoke(wrong).await.unwrap_err().status,422);
        let first=invoke(args.clone()).await?;
        assert_eq!(first,invoke(args.clone()).await?);
        assert_eq!(first["current_memory"]["source_ids"][1],owner.run_id);
        request(store,"deleteMemory",&first["current_memory"],Value::Null).await?;
        let replay=invoke(args).await?;
        assert_eq!(replay["current_status"],"deleted_or_suppressed");
        assert_eq!(replay["memory_id"],first["memory_id"]);
        Ok(())
    }).await
}

#[tokio::test]
async fn skill_loading_is_limited_to_the_intersection_of_admission_and_current_resource_version() {
    isolated(async|store,_|{
        let source=post(store,"createSkill","skill",json!({"write_scope":{"scope":"user"},
            "definition":{"name":"sample","description":"Read details.","body":"Check the current approval."}})).await?;
        let (owner,_)=execution_context(store,"Inspect the project.").await?;
        let first=owner.clone();
        let loaded=store.read(move|db|configuration::use_skill(db,&first,"sample")).await?;
        assert_eq!(loaded["content"],"Check the current approval.");
        assert_eq!(loaded["zeek_skill_activation"]["digest"],source["source"]["digest"]);
        let mut req=call(store,"patchSkill");
        req.path.insert("skill_id".into(),id(&source).into());
        req.version=source["version"].as_i64();
        req.body=json!({"enabled":false});
        configuration::dispatch(store,req,None).await?;
        assert!(store.read(move|db|configuration::use_skill(db,&owner,"sample")).await.is_err());
        Ok(())
    }).await
}

#[tokio::test]
async fn assigning_a_different_physical_directory_does_not_transfer_the_old_credential_authority() {
    isolated(async |store, root| {
        let project = workspace(store, &root.join("before")).await?;
        let target = root.join("after");
        fs::create_dir(&target).unwrap();
        let credential = post(
            store,
            "createCredential",
            "fixture",
            json!({"source":"env","kind":"provider_api_key",
            "env_var":"ZEEKAGENT_TEST_ONLY_SYNTHETIC_MISSING_37952","label":"Local",
            "write_scope":{"scope":"workspace","workspace_id":project["id"]}}),
        )
        .await?;
        let mut req = call(store, "reassociateWorkspace");
        req.version = project["version"].as_i64();
        req.body = json!({"root_path":target});
        req.path.insert("workspace_id".into(), id(&project).into());
        let key = RequestKey::new("POST", "/reassociate", "move", &req)?;
        store
            .mutate(req, key, conversations::prepare, conversations::handle)
            .await?;
        let mut req = call(store, "getCredential");
        req.path
            .insert("credential_id".into(), id(&credential).into());
        let status = providers::dispatch(store, req, None).await?.body;
        assert_eq!(status["status"], "revoked");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn workspace_model_retrieves_authorized_notes_before_ranking_and_deduplication() {
    isolated(async |store, root| {
        let project = workspace(store, &root.join("project")).await?;
        let ws = id(&project).to_string();
        manual(store, "other", "Ledger.").await?;
        let local = post(store, "createMemory", "own",
            json!({"content":"Ledger guidance for a new storage release.","category":"decision","workspace_id":ws})
        ).await?;
        let (mut lease, _) = execution_context(store, "Ledger instructions").await?;
        lease.workspace_id = Some(ws.clone());
        lease.configuration["model_scope"] = json!(ws);
        lease.configuration["memory"] = json!({"retrieval_enabled":true,"top_k":1});
        let recall = store.read(move |db| memory::recall_for_run(db, &lease, "ledger")).await?;
        assert_eq!(recall.references.len(),1);
        assert_eq!(recall.references[0]["id"],local["id"]);
        Ok(())
    }).await
}

#[tokio::test]
async fn exact_replay_and_scope_stay_bound_to_the_original_profile() {
    isolated(async |store, root| {
        let text = "Read the audit summary.";
        let item = manual(store, "explicit", text).await?;
        assert_eq!(manual(store, "explicit", text).await?, item);
        assert_eq!(
            manual(store, "explicit", "wrong").await.unwrap_err().status,
            409
        );
        let project = workspace(store, &root.join("project")).await?;
        let ws = id(&project).to_string();
        let local = post(
            store,
            "createMemory",
            "local",
            json!({"content":text,"category":"decision","workspace_id":ws}),
        )
        .await?;
        assert_eq!(local["scope"], "workspace");
        assert_eq!(local["scope_id"], ws);
        assert_eq!(search(store, "audit").await?.len(), 1);
        let both = store
            .read(move |db| memory::relevant(db, Some(&ws), "audit", 10))
            .await?;
        assert_eq!(both.len(), 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn edits_are_versioned_and_inactive_permanent_facts_do_not_reappear_in_search() {
    isolated(async |store, _| {
        let item = manual(
            store,
            "first",
            "Read \u{53d1}\u{5e03}\u{8bb0}\u{5f55} first.",
        )
        .await?;
        assert_eq!(search(store, "\u{53d1}\u{5e03}").await?[0]["memory"], item);
        let edited = request(
            store,
            "patchMemory",
            &item,
            json!({"content":"Read the release schedule."}),
        )
        .await?
        .body;
        assert_eq!(edited["created_at"], item["created_at"]);
        assert_ne!(edited["source_digest"], item["source_digest"]);
        assert_eq!(
            request(store, "patchMemory", &item, json!({"category":"decision"}))
                .await
                .unwrap_err()
                .status,
            412
        );
        assert!(search(store, "\u{53d1}\u{5e03}").await?.is_empty());
        assert_eq!(
            search(store, "release schedule").await?[0]["memory"],
            edited
        );
        request(store, "patchMemory", &edited, json!({"status":"expired"})).await?;
        assert!(search(store, "release").await?.is_empty());
        assert_eq!(search(store, "___").await.unwrap_err().status, 422);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn forgetting_suppresses_duplicates_and_old_page_results_without_deleting_unrelated_facts() {
    isolated(async |store, _| {
        let first = manual(store, "first", "Keep audit logs.").await?;
        let second = manual(store, "second", "KEEP    audit logs.").await?;
        let mut list = call(store, "listMemories");
        list.query.insert("limit".into(), "1".into());
        let initial = memory::dispatch(store, list, None).await?.body;
        request(store, "deleteMemory", &first, Value::Null).await?;
        let mut next = call(store, "listMemories");
        next.query.insert(
            "cursor".into(),
            initial["next_cursor"].as_str().unwrap().into(),
        );
        let result = memory::dispatch(store, next, None).await?.body;
        assert_eq!(result["snapshot_cursor"], initial["snapshot_cursor"]);
        assert_eq!(result["items"], json!([]));
        assert_eq!(
            request(store, "getMemory", &second, Value::Null)
                .await
                .unwrap_err()
                .status,
            404
        );
        assert_eq!(
            manual(store, "first", "Keep audit logs.")
                .await
                .unwrap_err()
                .status,
            410
        );
        manual(store, "fresh", "Keep audit logs.").await?;
        assert!(!search(store, "audit").await?.is_empty());
        assert_eq!(
            request(store, "getMemory", &first, Value::Null)
                .await
                .unwrap_err()
                .status,
            404
        );
        Ok(())
    })
    .await
}

async fn initialize_hyper(store: &Arc<Store>) -> Result<Value> {
    model(store).await?;
    let mut settings = call(store, "updateHyperAgent");
    settings.version = Some(1);
    settings.body = json!({"database_epoch":store.epoch(),"enabled":true,"coordinator_model_ref":"fixture/test"});
    store
        .write(move |db| {
            hyper::handle(db, &settings, &json!({"concurrent_runs":5}))?;
            let route = providers::load_binding(db, None, "fixture/test")?;
            Ok(json!({"model_ref":"fixture/test","fingerprint":hex::encode(route.fingerprint())}))
        })
        .await
}

async fn preference(store: &Arc<Store>, text: &str) -> Result<Option<Value>> {
    let mut req = call(store, "createHyperObjective");
    req.body = json!({"database_epoch":store.epoch(),"text":text});
    store
        .write(move |db| {
            let response = hyper::handle(db, &req, &json!({"concurrent_runs":5}))?;
            let input = response.body["input_id"].as_str().unwrap();
            memory::remember_preference(db, &req, input)?;
            let found: Option<String> = db
                .query_row(
                    "SELECT m.snapshot_json FROM zeek_memory_catalog m
            JOIN zeek_memory_origins o ON m.id=o.memory_id WHERE o.input_id=?",
                    [input],
                    |r| r.get(0),
                )
                .optional()?;
            found.map(|s| Ok(serde_json::from_str(&s)?)).transpose()
        })
        .await
}
use zeekagent_storage::rusqlite::OptionalExtension;

#[tokio::test]
async fn private_preferences_only_enter_authorized_plans_and_stay_out_of_user_memory() {
    isolated(async |store, _| {
        let route = initialize_hyper(store).await?;
        assert!(
            preference(store, "Example: /remember reports.")
                .await?
                .is_none()
        );
        let first = preference(store, "/remember Send release reports before noon.")
            .await?
            .unwrap();
        assert!(search(store, "release").await?.is_empty());
        assert_eq!(
            request(store, "getMemory", &first, Value::Null)
                .await
                .unwrap_err()
                .status,
            404
        );
        let copy = route.clone();
        store
            .read(move |db| {
                assert_eq!(memory::coordination(db, "release", &copy, 5)?.len(), 1);
                assert!(memory::coordination(db, "the of with", &copy, 5)?.is_empty());
                assert!(
                    memory::coordination(
                        db,
                        "release",
                        &json!({"model_ref":"fixture/test",
                "fingerprint":"different"}),
                        5
                    )?
                    .is_empty()
                );
                Ok(())
            })
            .await?;
        let receipt = request(
            store,
            "reviseHyperMemory",
            &first,
            json!({"database_epoch":store.epoch(),
            "content":"Send release reports after noon."}),
        )
        .await?
        .body;
        assert_eq!(receipt["supersedes"], first["id"]);
        let changed = store
            .read(move |db| memory::coordination(db, "release", &route, 5))
            .await?;
        assert_eq!(changed.len(), 1);
        assert_eq!(changed[0]["content"], "Send release reports after noon.");
        request(
            store,
            "forgetHyperMemory",
            &receipt,
            json!({"database_epoch":store.epoch()}),
        )
        .await?;
        assert_eq!(
            request(store, "getHyperMemory", &receipt, Value::Null)
                .await
                .unwrap_err()
                .status,
            404
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn forgetting_one_explicit_preference_does_not_suppress_an_identical_second_source() {
    isolated(async |store, _| {
        initialize_hyper(store).await?;
        let old = preference(store, "/remember Preserve shipment notes.")
            .await?
            .unwrap();
        let new = preference(store, "/remember Preserve shipment notes.")
            .await?
            .unwrap();
        let mut list = call(store, "listHyperMemories");
        list.query.insert("limit".into(), "1".into());
        let first = memory::dispatch(store, list, None).await?.body;
        assert_eq!(first["items"][0]["id"], new["id"]);
        let mut next = call(store, "listHyperMemories");
        next.query.insert(
            "cursor".into(),
            first["next_cursor"].as_str().unwrap().into(),
        );
        assert_eq!(
            memory::dispatch(store, next, None).await?.body["items"][0]["id"],
            old["id"]
        );
        request(
            store,
            "forgetHyperMemory",
            &old,
            json!({"database_epoch":store.epoch()}),
        )
        .await?;
        assert_eq!(
            request(store, "getHyperMemory", &new, Value::Null)
                .await?
                .body["source_available"],
            true
        );
        Ok(())
    })
    .await
}
