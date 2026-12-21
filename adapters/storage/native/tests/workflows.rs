use serde_json::{Value, json};
#[path = "workflows/draft.rs"]
mod draft;
#[path = "workflows/inline.rs"]
mod inline;
#[path = "workflows/portability.rs"]
mod portability;
use std::{path::Path, sync::Arc};
use zeekagent_storage::{
    Call, Reply, RequestKey, Result, Store, conversations, execution, workflows,
};

fn document() -> Value {
    let topic = json!({"type":"object","properties":{"topic":{"type":"string"}},
        "required":["topic"],"additionalProperties":false});
    json!({"schema_version":"zeek.workflow/1","id":"approval","version":"1",
        "state_schema":{"type":"object","properties":{"note":{"type":"string"}}},
        "initial_state":{"note":"Before"},"input_schema":topic,
        "output_schema":{"type":"object","required":["text"],"properties":{"text":{"type":"string"}}},
        "entry":"approve","nodes":{"approve":{"type":"approval","prompt":"Allow the output?",
            "decision_field":"approved","input_schema":topic,"bindings":{"topic":{"from":"/input/topic"}},
            "output_schema":{"type":"object","required":["approved","text"],
                "properties":{"approved":{"type":"boolean"},"text":{"type":"string"}}}}},
        "edges":[{"from":"approve","to":"END"}],"output_bindings":{"text":{"from":"/nodes/approve/output/text"}}})
}

fn request(op: &str, resource: Option<&Value>, body: Value) -> Call {
    let mut call = Call::new(op);
    call.body = body;
    if let Some(item) = resource {
        call.path
            .insert("workflow_id".into(), item["id"].as_str().unwrap().into());
        call.version = item["version"].as_i64();
    }
    call
}

async fn apply(store: &Store, call: Call, key: &str) -> Result<Reply> {
    let identity = (!key.is_empty())
        .then(|| RequestKey::new("POST", &call.operation, key, &call))
        .transpose()?;
    workflows::dispatch(store, call, identity).await
}
async fn fixture(check: impl AsyncFnOnce(&Store) -> Result<()>) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path().join("profile")).await.unwrap();
    let outcome = check(&store).await;
    store.shutdown().await.unwrap();
    outcome.unwrap();
}
async fn create(store: &Store, enabled: bool) -> Result<Value> {
    let body = json!({"write_scope":{"scope":"user"},"name":"Approval","enabled":enabled,"document":document()});
    let response = apply(store, request("createWorkflow", None, body), "create").await?;
    assert_eq!(response.status, 201);
    Ok(response.body)
}

#[tokio::test]
async fn catalog_preserves_unpublished_sources_and_the_replay_identity() {
    fixture(async |store| {
        let resource = create(store, false).await?;
        let file = Path::new(resource["source"]["path"].as_str().unwrap());
        assert!(file.is_file() && file.starts_with(store.directory().join("workflows")));
        assert!(resource["current_version_id"].is_null());
        assert_eq!(resource, create(store, false).await?);
        let copy = apply(
            store,
            request("getWorkflow", Some(&resource), Value::Null),
            "",
        )
        .await?;
        assert_eq!(copy.body, resource);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn catalog_rejects_source_writes_with_stale_parent_identity() {
    fixture(async |store| {
        let resource = create(store, false).await?;
        let changed = apply(
            store,
            request("patchWorkflow", Some(&resource), json!({"name":"Updated"})),
            "",
        )
        .await?;
        assert_eq!(changed.body["version"], 2);
        let result = apply(
            store,
            request("deleteWorkflow", Some(&resource), Value::Null),
            "",
        )
        .await;
        assert_eq!(result.unwrap_err().status, 412);
        let deleted = apply(
            store,
            request("deleteWorkflow", Some(&changed.body), Value::Null),
            "",
        )
        .await?;
        assert_eq!(deleted.status, 204);
        assert!(!Path::new(resource["source"]["path"].as_str().unwrap()).exists());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn catalog_retains_the_prior_compilation_after_publishing_a_changed_document() {
    fixture(async |store| {
        let resource = create(store, true).await?;
        let mut next = document();
        next["nodes"]["approve"]["prompt"] = json!("Different request");
        let version = apply(
            store,
            request(
                "createWorkflowVersion",
                Some(&resource),
                json!({"source":{"format":"json","document":next}}),
            ),
            "publish",
        )
        .await?;
        assert_eq!(version.body["version"], 2);
        let mut get = request("getWorkflowVersion", Some(&resource), Value::Null);
        get.path.insert(
            "version_id".into(),
            resource["current_version_id"].as_str().unwrap().into(),
        );
        let original = apply(store, get, "").await?;
        assert_eq!(
            original.body["document"]["nodes"]["approve"]["prompt"],
            "Allow the output?"
        );
        let list = apply(
            store,
            request("listWorkflowVersions", Some(&resource), Value::Null),
            "",
        )
        .await?;
        assert_eq!(list.body["items"].as_array().unwrap().len(), 2);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn catalog_revalidation_detects_out_of_band_source_replacements() {
    fixture(async |store| {
        let resource = create(store, true).await?;
        let file = Path::new(resource["source"]["path"].as_str().unwrap());
        let mut next = document();
        next["nodes"]["approve"]["prompt"] = json!("Modified externally");
        std::fs::write(file, next.to_string()).unwrap();
        let copy = apply(
            store,
            request("getWorkflow", Some(&resource), Value::Null),
            "",
        )
        .await?;
        assert_eq!(copy.body["enabled"], false);
        assert!(copy.body["current_version_id"].is_null());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn catalog_conversion_preserves_unset_fields_and_never_touches_the_source_directory() {
    fixture(async |store| {
        let doc = document();
        let yaml = apply(
            store,
            request(
                "convertWorkflow",
                None,
                json!({"source":"graph","target":"yaml","document":doc}),
            ),
            "convert",
        )
        .await?;
        let read = apply(
            store,
            request(
                "convertWorkflow",
                None,
                json!({"source":"yaml","target":"graph",
            "yaml":yaml.body["yaml"]}),
            ),
            "decode",
        )
        .await?;
        assert_eq!(read.body["document"], doc);
        assert!(read.body["requires_confirmation"] == true);
        let list = apply(store, request("listWorkflows", None, Value::Null), "").await?;
        assert_eq!(list.body["items"], json!([]));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn catalog_missing_resource_is_rejected_before_file_mutation() {
    fixture(async|store|{
        let resource=create(store,false).await?;
        let file=Path::new(resource["source"]["path"].as_str().unwrap());
        let before=std::fs::read(file).unwrap();
        let mut doc=document();
        doc["nodes"]["approve"]=json!({"type":"agent","agent_ref":"missing","model_ref":null,
           "tools":[],"input_schema":{"type":"object"},"bindings":{},"output_schema":doc["output_schema"]});
        let result=apply(store,request("createWorkflowVersion",Some(&resource),
            json!({"source":{"format":"json","document":doc}})),"publish").await;
        assert_eq!(result.unwrap_err().status,404);
        assert_eq!(before,std::fs::read(file).unwrap());
        Ok(())
    }).await
}

#[tokio::test]
async fn retry_workflow_keeps_the_turn_and_version_but_requests_new_approval() {
    fixture(async |store| {
        let original = start(store, false).await?;
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        answer(store, &original, json!({"approved":true,"text":"previous"})).await?;
        assert!(matches!(drive(store).await?, workflows::Progress::Finished));
        let first = snapshot(store, &original).await?;
        let mut retry = call(store, "retryTurn");
        retry.path.insert(
            "turn_id".into(),
            first["run"]["turn_id"].as_str().unwrap().into(),
        );
        retry.body = json!({"retry_of_run_id":original});
        let key = RequestKey::new("POST", "retryTurn", "another", &retry)?;
        let next = store
            .mutate(retry, key, conversations::prepare, conversations::handle)
            .await?
            .body;
        assert_ne!(next["run_id"], original);
        let current = snapshot(store, next["run_id"].as_str().unwrap()).await?;
        assert_eq!(current["run"]["turn_id"], first["run"]["turn_id"]);
        assert_eq!(
            current["run"]["workflow_version_id"],
            first["run"]["workflow_version_id"]
        );
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        let count = store
            .read(|db| {
                Ok(db.query_row(
                    "SELECT count(*) FROM zeek_run_questions
             WHERE status='pending'",
                    [],
                    |row| row.get::<_, u64>(0),
                )?)
            })
            .await?;
        assert_eq!(count, 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn external_id_change_retains_the_old_history_without_transferring_enabled_authority() {
    fixture(async |store| {
        let published = create(store, true).await?;
        let location = Path::new(published["source"]["path"].as_str().unwrap());
        let mut replacement = document();
        replacement["id"] = json!("second");
        std::fs::write(location, replacement.to_string()).unwrap();
        let rows = apply(store, request("listWorkflows", None, Value::Null), "")
            .await?
            .body;
        let items = rows["items"].as_array().unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["name"], "second");
        assert_eq!(items[0]["enabled"], false);
        assert!(items[0]["current_version_id"].is_null());
        assert_ne!(items[0]["id"], published["id"]);
        let version = published["current_version_id"].as_str().unwrap().to_owned();
        let retained = store
            .read(move |db| {
                Ok(db.prepare_cached(
            "SELECT 1 FROM zeek_workflow_versions v JOIN zeek_workflows w ON v.workflow_id=w.id
             WHERE w.deleted=1 AND v.id=?")?.exists([version])?)
            })
            .await?;
        assert!(retained);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn typed_commands_replay_frozen_fork_and_export_without_duplicate_jobs() {
    fixture(async |store| {
        let id = start(store, false).await?;
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        answer(
            store,
            &id,
            json!({"approved":true,"text":"accepted result"}),
        )
        .await?;
        assert!(matches!(drive(store).await?, workflows::Progress::Finished));
        for (cmd, kind, key) in [
            ("fork", "preview", "preview_id"),
            ("export", "job", "job_id"),
        ] {
            let params = || slash(cmd, Some(SESSION), json!({}));
            let reply = apply(store, params(), cmd).await?;
            assert_eq!(reply.body["kind"], kind);
            assert!(reply.body["data"][key].is_string());
            assert_eq!(reply, apply(store, params(), cmd).await?);
        }
        Ok(())
    })
    .await
}

fn slash(name: &str, session: Option<&str>, args: Value) -> Call {
    request(
        "executeCommand",
        None,
        json!({"name":name,"session_id":session,"args":args}),
    )
}

#[tokio::test]
async fn commands_cursor_tracks_a_single_authority_without_duplicates() {
    fixture(async |store| {
        start(store, false).await?;
        let mut seen = std::collections::BTreeSet::new();
        let mut cursor = None;
        loop {
            let mut req = call(store, "listCommands");
            req.query.insert("session_id".into(), SESSION.into());
            req.query.insert("limit".into(), "3".into());
            if let Some(pos) = cursor {
                req.query.insert("cursor".into(), pos);
            }
            let page = apply(store, req, "").await?.body;
            for row in page["items"].as_array().unwrap() {
                assert_eq!(row["available"], true);
                assert!(seen.insert(row["name"].as_str().unwrap().to_owned()));
            }
            cursor = page["next_cursor"].as_str().map(str::to_owned);
            let Some(pos) = cursor.as_ref() else { break };
            let mut changed = call(store, "listCommands");
            changed.query.insert("cursor".into(), pos.clone());
            assert_eq!(apply(store, changed, "").await.unwrap_err().status, 400);
        }
        assert_eq!(seen.len(), 11);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn commands_select_the_session_permission_instead_of_assuming_a_default() {
    fixture(async |store| {
        start(store, false).await?;
        let response = apply(
            store,
            slash("permissions", Some(SESSION), json!({})),
            "read",
        )
        .await?;
        assert_eq!(response.body["kind"], "data");
        let data = &response.body["data"];
        assert_eq!(data["authority"], "session");
        assert_eq!(data["session_permission_level"], "workspace_readonly");
        assert_eq!(
            data["configured_ceilings"]["session"]["max_level"],
            "workspace_readonly"
        );
        let default = apply(store, slash("permissions", None, json!({})), "default").await?;
        assert_eq!(default.body["data"]["authority"], "default");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn commands_catalog_replay_does_not_start_a_run() {
    fixture(async |store| {
        for name in ["help", "agents", "skills", "mcp"] {
            let data = apply(store, slash(name, None, json!({})), name).await?;
            assert!(
                data.body["data"][if name == "help" { "commands" } else { "items" }].is_array()
            );
            assert_eq!(
                data,
                apply(store, slash(name, None, json!({})), name).await?
            );
        }
        let total = store
            .read(|db| {
                Ok(db.query_row("SELECT count(*) FROM zeek_runs", [], |r| r.get::<_, i64>(0))?)
            })
            .await?;
        assert_eq!(total, 0);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn commands_require_arguments_and_cas_before_contacting_a_target() {
    fixture(async |store| {
        for req in [
            slash("help", None, json!({"command":null})),
            slash(
                "goal",
                Some(SESSION),
                json!({"development_id":"demo","action":"on"}),
            ),
            slash("model", Some(SESSION), json!({"model_ref":"other"})),
            slash("tree", None, json!({})),
            slash("permissions", Some(SESSION), json!({"force":true})),
            slash("clear", Some(SESSION), json!({})),
        ] {
            assert_eq!(apply(store, req, "invalid").await.unwrap_err().status, 422);
        }
        Ok(())
    })
    .await
}

fn debug_call(store: &Store, id: &str, method: &str, run: &Value) -> Call {
    let mut req = call(store, method);
    req.path.insert("run_id".into(), id.into());
    req.version = run["version"].as_i64();
    req.body = json!({"expected_version":run["version"],"expected_generation":run["generation"],
        "checkpoint_ref":run["checkpoint_ref"]});
    req
}

#[tokio::test]
async fn debugger_step_resumes_the_confirmed_checkpoint_and_reaches_the_question() {
    fixture(async |store| {
        let id = start(store, true).await?;
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        let before = snapshot(store, &id).await?;
        let current = &before["run"];
        assert_eq!(current["status"], "paused");
        let state = debug_call(store, &id, "getDebugState", current);
        let response = apply(store, state, "").await?;
        assert_eq!(response.body["next_nodes"], json!(["approve"]));
        let step = debug_call(store, &id, "stepWorkflow", current);
        let accepted = apply(store, step, "step").await?;
        assert_eq!(accepted.status, 202);
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        let after = snapshot(store, &id).await?;
        assert_eq!(after["run"]["status"], "waiting_input");
        Ok(())
    })
    .await
}
#[tokio::test]
async fn debugger_edits_append_new_snapshots_and_refuse_stale_references() {
    fixture(async |store| {
        let id = start(store, true).await?;
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        let before = snapshot(store, &id).await?;
        let current = &before["run"];
        let update = || {
            let mut req = debug_call(store, &id, "updateDebugState", current);
            req.body["mode"] = json!("update");
            req.body["values"] = json!({"note":"After"});
            req
        };
        let changed = apply(store, update(), "change").await?;
        assert_ne!(changed.body["checkpoint_ref"], current["checkpoint_ref"]);
        assert_eq!(changed.body["values"]["state"]["note"], "After");
        assert!(apply(store, update(), "stale").await.is_err());
        let mut history = debug_call(store, &id, "getDebugState", current);
        history.query.insert(
            "checkpoint_id".into(),
            current["checkpoint_ref"]["checkpoint_id"]
                .as_str()
                .unwrap()
                .into(),
        );
        let earlier = apply(store, history, "").await?;
        assert_eq!(earlier.body["values"]["state"]["note"], "Before");
        Ok(())
    })
    .await
}
#[tokio::test]
async fn debugger_breakpoints_are_versioned_separately_and_validate_graph_paths() {
    fixture(async |store| {
        let id = start(store, true).await?;
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        let before = snapshot(store, &id).await?;
        let owner = &before["run"];
        let current = apply(store, debug_call(store, &id, "getBreakpoints", owner), "").await?;
        assert_eq!(current.body["breakpoints"][0]["node_id"], "approve");
        let update = |version: i64, points: Value| {
            let mut req = debug_call(store, &id, "setBreakpoints", owner);
            req.version = Some(version);
            req.body = json!({"breakpoints":points});
            req
        };
        let changed = apply(store, update(1, json!([])), "points").await?;
        assert_eq!(changed.version, Some(2));
        assert_eq!(
            apply(store, update(1, json!([])), "changed")
                .await
                .unwrap_err()
                .status,
            412
        );
        assert!(
            apply(
                store,
                update(
                    2,
                    json!([{"node_id":"approve","graph_path":["missing"],"when":"before"}])
                ),
                "missing"
            )
            .await
            .is_err()
        );
        Ok(())
    })
    .await
}

const SESSION: &str = "session_fixture";

fn call(store: &Store, name: &str) -> Call {
    let mut req = Call::new(name);
    req.epoch = store.epoch().into();
    req
}
async fn start(store: &Store, debug: bool) -> Result<String> {
    let active = create(store, true).await?;
    let now = call(store, "seed").now;
    store.write(move|db|{
        db.execute("INSERT INTO zeek_sessions(id,version,created_at,updated_at,title,
            permission_level,execution_mode) VALUES(?1,1,?2,?2,'Workflow','workspace_readonly','trusted_local')",
            [SESSION,&now])?;
        Ok(())
    }).await?;
    let queued = apply(
        store,
        request(
            "runWorkflow",
            Some(&active),
            json!({"version_id":active["current_version_id"],
       "session_id":SESSION,"input":{"topic":"demo"},"debug":debug}),
        ),
        "run",
    )
    .await?;
    assert_eq!(queued.status, 202);
    Ok(queued.body["run_id"].as_str().unwrap().into())
}
async fn drive(store: &Store) -> Result<workflows::Progress> {
    let req = call(store, "claim");
    let owner = store
        .write(move |db| execution::claim(db, &req, "worker", execution::Limits::new(1)))
        .await?
        .map(Arc::new)
        .unwrap();
    assert!(owner.configuration["model_ref"].is_null());
    for _ in 0..32 {
        let lease = owner.clone();
        let req = call(store, "workflowStep");
        let progress = store
            .write(move |db| workflows::advance(db, &req, &lease))
            .await?;
        if !matches!(progress, workflows::Progress::Continue) {
            return Ok(progress);
        }
    }
    panic!("a local workflow did not reach a state boundary")
}
async fn snapshot(store: &Store, id: &str) -> Result<Value> {
    let mut req = call(store, "getRunSnapshot");
    req.path.insert("run_id".into(), id.into());
    store
        .read(move |db| Ok(conversations::handle(db, &req)?.body))
        .await
}
async fn answer(store: &Store, id: &str, response: Value) -> Result<Reply> {
    let mut req = call(store, "submitRunInput");
    req.path.insert("run_id".into(), id.into());
    let run = id.to_owned();
    store.write(move|db|{
        let (question,version,generation):(String,i64,i64)=db.query_row(
            "SELECT q.id,r.version,r.generation FROM zeek_run_questions q JOIN zeek_runs r ON q.run_id=r.id
             WHERE r.id=? AND q.status='pending'",[run],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
        req.version=Some(version);
        req.body=json!({"kind":"answer","question_id":question,"expected_generation":generation,
            "input":{"content_blocks":[{"type":"text","text":response.to_string()}]}});
        execution::handle(db,&req)
    }).await
}

#[tokio::test]
async fn model_free_approval_validates_the_inner_answer_before_consuming_the_question() {
    fixture(async |store| {
        let id = start(store, false).await?;
        assert!(matches!(
            drive(store).await?,
            workflows::Progress::Suspended
        ));
        let rejected = answer(store, &id, json!({"approved":"yes","text":"not a boolean"})).await;
        assert_eq!(rejected.unwrap_err().status, 422);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn model_free_approval_resumes_exactly_one_question_and_publishes_one_message() {
    fixture(async|store|{
        let id=start(store,false).await?;
        assert!(matches!(drive(store).await?,workflows::Progress::Suspended));
        answer(store,&id,json!({"approved":true,"text":"accepted result"})).await?;
        assert!(matches!(drive(store).await?,workflows::Progress::Finished));
        let counts=store.read(move|db|Ok(db.query_row(
            "SELECT (SELECT count(*) FROM zeek_run_questions WHERE status='answered'),
              (SELECT count(*) FROM zeek_messages WHERE agent_name='workflow' AND content_json LIKE '%accepted result%'),
              (SELECT count(*) FROM zeek_attempts WHERE kind='model'),
              (SELECT count(*) FROM zeek_events WHERE type='workflow.node'),
              (SELECT status FROM zeek_runs WHERE id=?)",
              [&id],|r|Ok((r.get::<_,i64>(0)?,r.get::<_,i64>(1)?,r.get::<_,i64>(2)?,
                  r.get::<_,i64>(3)?,r.get::<_,String>(4)?)))?)).await?;
        assert_eq!(counts,(1,1,0,5,"succeeded".into()));
        Ok(())
    }).await
}
