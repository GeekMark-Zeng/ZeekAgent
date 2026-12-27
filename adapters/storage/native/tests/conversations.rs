//! Phase B exercises public storage operations through the transaction owner.
//! No model or command is invoked.
use std::{fs, path::Path};

use serde_json::{Value, json};
use zeekagent_storage::{
    Call, Error, Reply, RequestKey, Store,
    conversations::{handle, prepare},
};

struct Api<'a>(&'a Store);
type Checked = Result<(), Error>;

async fn run_test(test: impl AsyncFnOnce(Api<'_>, &Path) -> Checked) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path().join("profile")).await.unwrap();
    let mut register = Call::new("createProvider");
    register.epoch = store.epoch().to_owned();
    register.body = json!({
        "write_scope":{"scope":"user"},"enabled":true,
        "definition":{"name":"test","protocol":"openai_chat","base_url":"http://127.0.0.1:9999/v1",
            "model_profiles":[{"name":"test-model","vision":false,"tool_calling":true,
                "structured_output":false,"context_window_tokens":32000,"max_output_tokens":4096}]}
    });
    store.write(move |tx|{
        zeekagent_storage::providers::handle(tx,&register)?;
        tx.execute("UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref','test/test-model') WHERE id=1",[])?;
        Ok(())
    }).await.unwrap();
    let projects = root.path().join("projects");
    fs::create_dir(&projects).unwrap();
    let result = test(Api(&store), &projects).await;
    store.shutdown().await.unwrap();
    result.unwrap();
}

fn request(operation: &str, resource: &str, id: &str, body: Value) -> Call {
    let mut req = Call::new(operation);
    if !resource.is_empty() {
        req.path.insert(resource.into(), id.into());
    }
    req.body = body;
    req
}

fn fresh(text: &str) -> Call {
    request(
        "createSessionFromMessage",
        "",
        "",
        json!({
            "execution_mode":"trusted_local","workspace_id":null,
            "input":{"content_blocks":[{"type":"text","text":text}]}
        }),
    )
}

impl Api<'_> {
    async fn post(&self, req: Call, key: &str) -> Result<Reply, Error> {
        let token = RequestKey::new("POST", &req.operation, key, &req)?;
        self.0.mutate(req, token, prepare, handle).await
    }

    async fn patch(&self, mut req: Call, version: i64) -> Result<Reply, Error> {
        req.version = Some(version);
        req.epoch = self.0.epoch().to_owned();
        let prepared = self
            .0
            .read(move |db| {
                prepare(db, &mut req)?;
                Ok(req)
            })
            .await?;
        self.0.write(move |tx| handle(tx, &prepared)).await
    }

    async fn read(&self, mut req: Call) -> Result<Value, Error> {
        self.0
            .read(move |db| {
                prepare(db, &mut req)?;
                Ok(handle(db, &req)?.body)
            })
            .await
    }

    async fn workspace(&self, root: &Path, key: &str, aliases: Value) -> Result<Reply, Error> {
        self.post(
            request(
                "createWorkspace",
                "",
                "",
                json!({"root_path":root,"aliases":aliases}),
            ),
            key,
        )
        .await
    }
}

fn id(value: &Value) -> &str {
    value["id"].as_str().unwrap()
}

#[tokio::test]
async fn a_replayed_workspace_admission_needs_no_directory_access() {
    run_test(async |api, root| {
        let folder = root.join("project");
        fs::create_dir(&folder).unwrap();
        let first = api.workspace(&folder, "create", json!([])).await?;
        assert_eq!(first.status, 201);
        assert_eq!(first.version, Some(1));
        assert_eq!(first.body["name"], "project");
        fs::remove_dir(&folder).unwrap();
        let replay = api.workspace(&folder, "create", json!([])).await?;
        assert_eq!(replay, first);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn failed_alias_collision_rolls_back_the_second_registration() {
    run_test(async |api, root| {
        let other = root.join("other");
        fs::create_dir(&other).unwrap();
        api.workspace(root, "first", json!(["Stra\u{df}e"])).await?;
        let conflict = api
            .workspace(&other, "second", json!(["STRASSE"]))
            .await
            .unwrap_err();
        assert_eq!(conflict.status, 409);
        assert_eq!(conflict.details["reason"], "workspace_alias_conflict");
        let page = api.read(Call::new("listWorkspaces")).await?;
        assert_eq!(page["items"].as_array().unwrap().len(), 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn archived_alias_cannot_be_reclaimed_after_live_reassignment() {
    run_test(async |api, root| {
        let other = root.join("other");
        fs::create_dir(&other).unwrap();
        let first = api.workspace(root, "first", json!(["QA"])).await?.body;
        let change = |flag: bool| {
            request(
                "patchWorkspace",
                "workspace_id",
                id(&first),
                json!({"archived":flag}),
            )
        };
        api.patch(change(true), 1).await?;
        api.workspace(&other, "second", json!(["\u{ff31}\u{ff21}"]))
            .await?;
        assert_eq!(api.patch(change(false), 2).await.unwrap_err().status, 409);
        let row = api
            .read(request(
                "getWorkspace",
                "workspace_id",
                id(&first),
                Value::Null,
            ))
            .await?;
        assert_eq!(row["archived"], true);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn missing_workspace_blocks_new_admission_without_hiding_history() {
    run_test(async |api, root| {
        let folder = root.join("workspace");
        fs::create_dir(&folder).unwrap();
        let workspace = api.workspace(&folder, "workspace", json!([])).await?.body;
        let make = || {
            let mut req = fresh("Use only local files");
            req.body["workspace_id"] = workspace["id"].clone();
            req
        };
        let first = api.post(make(), "first").await?.body;
        fs::rename(&folder, root.join("moved")).unwrap();
        let check = api
            .read(request(
                "getWorkspaceAvailability",
                "workspace_id",
                id(&workspace),
                Value::Null,
            ))
            .await?;
        assert_eq!(check["status"], "missing");
        let existing = api
            .read(request(
                "listMessages",
                "session_id",
                id(&first["session"]),
                Value::Null,
            ))
            .await?;
        assert_eq!(
            existing["items"][0]["content_blocks"][0]["text"],
            "Use only local files"
        );
        assert_eq!(api.post(make(), "stale").await.unwrap_err().status, 409);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn workspace_replacement_is_not_identity_equivalent() {
    run_test(async |api, root| {
        let folder = root.join("workspace");
        fs::create_dir(&folder).unwrap();
        let workspace = api.workspace(&folder, "workspace", json!([])).await?.body;
        fs::rename(&folder, root.join("moved")).unwrap();
        fs::create_dir(&folder).unwrap();
        let check = api
            .read(request(
                "getWorkspaceAvailability",
                "workspace_id",
                id(&workspace),
                Value::Null,
            ))
            .await?;
        assert_eq!(check["status"], "changed");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn concurrent_first_turns_create_one_owned_record_set() {
    run_test(async |api, root| {
        let folder = root.join("project");
        fs::create_dir(&folder).unwrap();
        let workspace = api.workspace(&folder, "w", json!([])).await?.body;
        let make = || {
            let mut req = fresh("  New    task\nsecond line ");
            req.body["workspace_id"] = workspace["id"].clone();
            req
        };
        let (left, right) = tokio::join!(api.post(make(), "first"), api.post(make(), "first"));
        let first = left?;
        assert_eq!(first, right?);
        assert_eq!(first.body["session"]["title"], "New task second line");
        let session = id(&first.body["session"]);
        let copy = first.body["session"]["working_copy_id"].as_str().unwrap();
        let binding = api
            .read(request("getWorkingCopy", "copy_id", copy, Value::Null))
            .await?;
        assert_eq!(binding["status"], "preparing");
        let job = api
            .read(request(
                "getSessionTitleJob",
                "session_id",
                session,
                Value::Null,
            ))
            .await?;
        assert_eq!(job["id"], first.body["title_job_id"]);
        assert_eq!(job["run_id"], first.body["run"]["run_id"]);
        for operation in [
            "listMessages",
            "listTurns",
            "listSessionRuns",
            "listSessionDevelopments",
        ] {
            let body = api
                .read(request(operation, "session_id", session, Value::Null))
                .await?;
            assert_eq!(body["items"].as_array().unwrap().len(), 1, "{operation}");
        }
        Ok(())
    })
    .await
}

#[tokio::test]
async fn title_job_failure_during_admission_rolls_back_all_rows_and_events() {
    run_test(async |api, _| {
        let events = api
            .0
            .read(|db| {
                Ok(db.query_row("SELECT count(*) FROM zeek_events", [], |r| {
                    r.get::<_, i64>(0)
                })?)
            })
            .await?;
        api.0
            .write(|db| {
                db.execute_batch(
                    "CREATE TRIGGER fault BEFORE INSERT ON zeek_jobs WHEN NEW.kind='session_title'
                 BEGIN SELECT RAISE(ABORT,'cut before title job');END;",
                )?;
                Ok(())
            })
            .await?;
        assert!(api.post(fresh("lost"), "one").await.is_err());
        let counts = api
            .0
            .read(|db| {
                let mut counts = Vec::new();
                for table in [
                    "zeek_sessions",
                    "zeek_messages",
                    "zeek_turns",
                    "zeek_runs",
                    "zeek_events",
                    "zeek_catalog_versions",
                    "zeek_developments",
                    "zeek_idempotency",
                ] {
                    counts.push(db.query_row(
                        &format!("SELECT count(*) FROM {table}"),
                        [],
                        |r| r.get::<_, i64>(0),
                    )?);
                }
                Ok(counts)
            })
            .await?;
        assert_eq!(counts, vec![0, 0, 0, 0, events, 0, 0, 0]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn provider_index_is_not_execution_authority() {
    run_test(async |api, _| {
        api.0
            .write(|db| {
                db.execute("UPDATE zeek_model_bindings SET binding_json='{}'", [])?;
                Ok(())
            })
            .await?;
        assert!(api.post(fresh("Invalid owner"), "owner").await.is_err());
        assert_eq!(
            api.read(Call::new("listSessions")).await?["items"],
            json!([])
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn provider_admission_freezes_the_selected_route_fingerprint() {
    run_test(async |api,_|{
        let first=api.post(fresh("Bound"),"owner").await?.body;
        let id=first["run"]["run_id"].as_str().unwrap().to_owned();
        api.0.read(move |db|{
            let raw:String=db.query_row(
                "SELECT c.snapshot_json FROM zeek_config_snapshots c JOIN zeek_runs r ON r.config_snapshot_id=c.id
                 WHERE r.id=?", [&id],|r|r.get(0)
            )?;
            let frozen:Value=serde_json::from_str(&raw)?;
            let binding=zeekagent_storage::providers::load_binding(db,None,"test/test-model")?;
            assert_eq!(frozen["model_binding_digest"],format!("sha256:{}",hex::encode(binding.fingerprint())));
            assert_eq!(frozen["model_source_id"],binding.source().id);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn missing_model_cannot_leave_an_empty_session() {
    run_test(async |api, _| {
        api.0
            .write(|db| {
                db.execute(
                    "UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref',NULL)",
                    [],
                )?;
                Ok(())
            })
            .await?;
        let error = api.post(fresh("Attempt"), "one").await.unwrap_err();
        assert_eq!(error.status, 503);
        assert_eq!(error.details["configuration_required"], "model_ref");
        assert_eq!(
            api.read(Call::new("listSessions")).await?["items"],
            json!([])
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn stale_session_version_cannot_overwrite_explicit_nulls() {
    run_test(async |api, _| {
        let mut request_one = fresh("Keep");
        request_one.body["model_ref"] = json!("test/test-model");
        let first = api.post(request_one, "fresh").await?.body;
        let session = id(&first["session"]);
        let patch = |body| request("patchSession", "session_id", session, body);
        let saved = api
            .patch(patch(json!({"model_ref":null,"title":"User title"})), 1)
            .await?;
        assert!(saved.body["model_ref"].is_null());
        let stale = api
            .patch(patch(json!({"title":"Late title"})), 1)
            .await
            .unwrap_err();
        assert_eq!(stale.status, 412);
        let found = api
            .read(request("getSession", "session_id", session, Value::Null))
            .await?;
        assert_eq!(found, saved.body);
        Ok(())
    })
    .await
}

fn follow(session: &str, text: &str) -> Call {
    request(
        "createTurn",
        "session_id",
        session,
        json!({
            "input":{"content_blocks":[{"type":"text","text":text}]}
        }),
    )
}

fn page(operation: &str, session: Option<&str>, query: &[(&str, &str)]) -> Call {
    let mut req = Call::new(operation);
    if let Some(id) = session {
        req.path.insert("session_id".into(), id.into());
    }
    req.query = query
        .iter()
        .map(|(k, v)| (k.to_string(), v.to_string()))
        .collect();
    req
}

#[tokio::test]
async fn scope_workspaces_must_still_match_at_first_turn_commit() {
    run_test(async |api, root| {
        let folder = root.join("versioned");
        fs::create_dir(&folder).unwrap();
        let ws = api
            .workspace(&folder, "new-workspace", json!([]))
            .await?
            .body;
        let mut req = fresh("New work");
        req.body["workspace_id"] = ws["id"].clone();
        req.epoch = api.0.epoch().to_owned();
        let prepared = api
            .0
            .read(move |db| {
                prepare(db, &mut req)?;
                Ok(req)
            })
            .await?;
        api.patch(
            request(
                "patchWorkspace",
                "workspace_id",
                id(&ws),
                json!({"name":"Renamed"}),
            ),
            1,
        )
        .await?;
        let failed = api
            .0
            .write(move |db| handle(db, &prepared))
            .await
            .unwrap_err();
        assert_eq!(failed.status, 409);
        assert_eq!(
            api.read(Call::new("listSessions")).await?["items"],
            json!([])
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_an_unbound_busy_session_cannot_gain_file_access() {
    run_test(async |api, root| {
        let ws = api.workspace(root, "workspace", json!([])).await?.body;
        let first = api.post(fresh("Projectless"), "initial").await?.body;
        let session = id(&first["session"]);
        let edit = request(
            "patchSession",
            "session_id",
            session,
            json!({"workspace_id":ws["id"]}),
        );
        assert_eq!(api.patch(edit, 1).await.unwrap_err().status, 409);
        let found = api
            .read(request("getSession", "session_id", session, Value::Null))
            .await?;
        assert!(found["workspace_id"].is_null());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_terminal_labels_do_not_clear_unresolved_file_access() {
    run_test(async |api,root|{
        let ws=api.workspace(root,"workspace",json!([])).await?.body;
        let first=api.post(fresh("Projectless"),"initial").await?.body;
        let session=id(&first["session"]);
        let edit=||request("patchSession","session_id",session,json!({"workspace_id":ws["id"]}));
        api.0.write(|db|{
            db.execute_batch(
                "UPDATE zeek_runs SET status='failed',snapshot_json=json_set(snapshot_json,'$.status','failed');
                 UPDATE zeek_jobs SET status='failed',snapshot_json=json_set(snapshot_json,'$.status','failed');
                 INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,logical_key,run_id,
                    generation,status,snapshot_json)
                 SELECT 'interrupted',1,created_at,updated_at,'run:'||id,'first',id,1,'unknown','{}' FROM zeek_runs;"
            )?;
            Ok(())
        }).await?;
        assert_eq!(api.patch(edit(),1).await.unwrap_err().status,409);
        api.0.write(|db|{
            db.execute("UPDATE zeek_operations SET status='failed'",[])?;
            Ok(())
        }).await?;
        assert_eq!(api.patch(edit(),1).await?.body["workspace_id"],ws["id"]);
        Ok(())
    }).await
}

#[tokio::test]
async fn scope_permission_edits_do_not_rewrite_accepted_run_limits() {
    run_test(async |api,_|{
        let mut req=fresh("Initial read-only scope");
        req.body["permission_level"]=json!("workspace_readonly");
        let first=api.post(req,"initial").await?.body;
        let session=id(&first["session"]);
        let edit=request("patchSession","session_id",session,json!({"permission_level":"full"}));
        let updated=api.patch(edit,1).await?;
        assert_eq!(updated.body["permission_level"],"full");
        let ceiling:String=api.0.read(|conn|Ok(conn.query_row(
            "SELECT json_extract(snapshot_json,'$.permission_level') FROM zeek_config_snapshots",[],|r|r.get(0))?
        )).await?;
        assert_eq!(ceiling,"workspace_readonly");
        Ok(())
    }).await
}

#[tokio::test]
async fn scope_attachment_ownership_is_checked_before_queueing() {
    run_test(async |api, _| {
        let created = api.post(fresh("Source"), "source").await?.body;
        let data = json!({
            "id":"attachment","status":"ready","media_type":"image/png",
            "origin":{"kind":"upload","purpose":"message","session_id":created["session"]["id"]}
        });
        api.0
            .write(move |conn| {
                conn.execute(
                    "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES('attachment',?)",
                    [data.to_string()],
                )?;
                Ok(())
            })
            .await?;
        let mut stolen = fresh("Read this");
        stolen.body["input"]["attachments"] = json!(["attachment"]);
        assert_eq!(api.post(stolen, "outside").await.unwrap_err().status, 403);
        let mut own = follow(id(&created["session"]), "Read this");
        own.body["input"]["attachments"] = json!(["attachment"]);
        assert_eq!(api.post(own, "inside").await?.status, 202);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn page_renames_and_new_sessions_do_not_move_an_existing_snapshot() {
    run_test(async |api, _| {
        let first = api.post(fresh("First"), "one").await?.body;
        let second = api.post(fresh("Second"), "two").await?.body;
        let start = api
            .read(page("listSessions", None, &[("limit", "1")]))
            .await?;
        assert_eq!(start["items"][0]["id"], first["session"]["id"]);
        let cursor = start["next_cursor"].as_str().unwrap();
        let patch = request(
            "patchSession",
            "session_id",
            id(&second["session"]),
            json!({"title":"Renamed"}),
        );
        api.patch(patch, 1).await?;
        api.post(fresh("Third"), "three").await?;
        let end = api
            .read(page("listSessions", None, &[("cursor", cursor)]))
            .await?;
        assert_eq!(end["snapshot_cursor"], start["snapshot_cursor"]);
        assert_eq!(end["items"][0]["title"], "Second");
        assert!(end["next_cursor"].is_null());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn page_cursor_is_bound_to_query_and_snapshot() {
    run_test(async |api, _| {
        api.post(fresh("First"), "one").await?;
        api.post(fresh("Second"), "two").await?;
        let start = api
            .read(page("listSessions", None, &[("limit", "1")]))
            .await?;
        let cursor = start["next_cursor"].as_str().unwrap();
        let changed = page(
            "listSessions",
            None,
            &[("cursor", cursor), ("archived", "true")],
        );
        assert_eq!(api.read(changed).await.unwrap_err().status, 400);
        let other = api
            .read(page("listSessions", None, &[("limit", "1")]))
            .await?;
        let mixed = page(
            "listSessions",
            None,
            &[
                ("cursor", cursor),
                (
                    "snapshot_cursor",
                    other["snapshot_cursor"].as_str().unwrap(),
                ),
            ],
        );
        assert_eq!(api.read(mixed).await.unwrap_err().status, 400);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn page_expired_snapshots_do_not_release_private_data() {
    run_test(async |api, _| {
        api.post(fresh("Initial"), "one").await?;
        let mut initial = Call::new("listSessions");
        initial.now = "2026-12-01T00:00:00Z".into();
        let start = api.read(initial).await?;
        let token = start["snapshot_cursor"].as_str().unwrap();
        let mut req = page("listSessions", None, &[("snapshot_cursor", token)]);
        req.now = "2026-12-01T00:15:00Z".into();
        let error = api.read(req).await.unwrap_err();
        assert_eq!((error.status, error.code), (410, "snapshot_expired".into()));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn page_deleted_items_invalidate_previous_inventory() {
    run_test(async |api,_|{
        let first=api.post(fresh("Private"),"one").await?.body;
        let session=id(&first["session"]).to_owned();
        let start=api.read(Call::new("listSessions")).await?;
        let token=start["snapshot_cursor"].as_str().unwrap();
        api.0.write(move |db|{
            db.execute("UPDATE zeek_sessions SET version=2,deleted_at='2026-12-01T00:00:00Z' WHERE id=?",[session])?;
            Ok(())
        }).await?;
        let req=page("listSessions",None,&[("snapshot_cursor",token)]);
        assert_eq!(api.read(req).await.unwrap_err().status,410);
        assert_eq!(api.read(Call::new("listSessions")).await?["items"],json!([]));
        Ok(())
    }).await
}

#[tokio::test]
async fn page_message_views_and_turn_lookups_share_durable_ownership() {
    run_test(async |api, _| {
        let first = api.post(fresh("A"), "one").await?.body;
        let session = id(&first["session"]);
        let second = api.post(follow(session, "B"), "two").await?.body;
        let a = api
            .read(page("listMessages", Some(session), &[("limit", "1")]))
            .await?;
        api.post(follow(session, "C"), "three").await?;
        let b = api
            .read(page(
                "listMessages",
                Some(session),
                &[("cursor", a["next_cursor"].as_str().unwrap())],
            ))
            .await?;
        assert!(b["next_cursor"].is_null());
        let item = &b["items"][0];
        assert_eq!(item["turn_id"], second["turn_id"]);
        let message = api
            .read(request("getMessage", "message_id", id(item), Value::Null))
            .await?;
        assert_eq!(&message, item);
        let turn_id = message["turn_id"].as_str().unwrap();
        let turn = api
            .read(request("getTurn", "turn_id", turn_id, Value::Null))
            .await?;
        assert_eq!(turn["ordinal"], 2);
        let linked = api
            .read(request("listTurnRuns", "turn_id", turn_id, Value::Null))
            .await?;
        assert_eq!(linked["items"][0]["id"], second["run_id"]);
        let latest = api
            .read(page("listTurns", Some(session), &[("latest_only", "true")]))
            .await?;
        assert_eq!(latest["items"].as_array().unwrap().len(), 1);
        assert_eq!(latest["items"][0]["ordinal"], 3);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn page_search_uses_normalized_keywords_and_a_scoped_index() {
    run_test(async |api, _| {
        let first = api
            .post(fresh("invoice \u{4f1a}\u{8bae}\u{5ba4} billing"), "one")
            .await?
            .body;
        api.post(fresh("invoice \u{4f1a}\u{8bae}\u{5ba4} other"), "two")
            .await?;
        let search = page(
            "searchMessages",
            None,
            &[
                ("query", "INVOICE \u{4f1a}\u{8bae}"),
                ("session_id", id(&first["session"])),
            ],
        );
        let hits = api.read(search).await?;
        assert_eq!(hits["items"].as_array().unwrap().len(), 1);
        assert_eq!(
            hits["items"][0]["message"]["turn_id"],
            first["run"]["turn_id"]
        );
        assert_eq!(
            hits["items"][0]["snippet"],
            "invoice \u{4f1a}\u{8bae}\u{5ba4} billing"
        );
        assert!(hits["items"][0]["score"].as_f64().unwrap() > 0.);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn route_busy_rejection_does_not_consume_a_turn() {
    run_test(async |api, _| {
        let first = api.post(fresh("First"), "one").await?.body;
        let session = id(&first["session"]);
        let mut second = follow(session, "Should not queue");
        second.body["busy_action"] = json!("reject");
        let conflict = api.post(second, "two").await.unwrap_err();
        assert_eq!(conflict.code, "session_busy");
        assert_eq!(conflict.details["queued_run_id"], first["run"]["run_id"]);
        let turns = api.read(page("listTurns", Some(session), &[])).await?;
        assert_eq!(turns["items"].as_array().unwrap().len(), 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn route_an_explicit_follow_up_retains_the_original_harness() {
    run_test(async |api, _| {
        let mut req = fresh("First");
        req.body["harness_mode"] = json!("sim");
        req.body["verification_strategy"] = json!("standard");
        let first = api.post(req, "one").await?.body;
        assert_eq!(first["run"]["harness_selection_applied"], true);
        let session = id(&first["session"]);
        let list = || page("listSessionDevelopments", Some(session), &[]);
        let original = api.read(list()).await?["items"][0].clone();
        let mut second = follow(session, "Continue");
        second.body["development_action"] = json!("continue");
        second.body["development_id"] = original["id"].clone();
        second.body["harness_mode"] = json!("standard");
        let next = api.post(second, "two").await?.body;
        assert!(next.get("harness_selection_applied").is_none());
        let retained = api.read(list()).await?;
        assert_eq!(retained["items"].as_array().unwrap().len(), 1);
        assert_eq!(retained["items"][0]["execution_epoch"], 2);
        assert_eq!(retained["items"][0]["harness"], original["harness"]);
        assert_eq!(original["harness"]["mode"], "sim");
        assert_eq!(original["harness"]["version"], 3);
        assert_eq!(
            retained["items"][0]["verification_policy"]["strategy"],
            "standard"
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_goal_request_cannot_replace_the_active_single_agent_policy() {
    run_test(async |api, _| {
        let mut req = fresh("First");
        req.body["harness_mode"] = json!("sim");
        let first = api.post(req, "one").await?.body;
        let session = id(&first["session"]);
        let list = || page("listSessionDevelopments", Some(session), &[]);
        let original = api.read(list()).await?["items"][0].clone();
        let mut change = follow(session, "Continue");
        change.body["verification_strategy"] = json!("goal");
        change.body["verification_policy_target"] =
            json!({"development_id":original["id"],"expected_revision":1});
        let rejected = api.post(change, "switch").await.unwrap_err();
        assert_eq!(rejected.details["reason"], "goal_requires_standard");
        assert_eq!(api.read(list()).await?["items"][0], original);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn route_goal_changes_require_the_matching_policy_revision() {
    run_test(async |api, _| {
        let first = api.post(fresh("First"), "one").await?.body;
        let session = id(&first["session"]);
        let list = || page("listSessionDevelopments", Some(session), &[]);
        let original = api.read(list()).await?["items"][0].clone();
        let change = |revision: i64| {
            let mut next = follow(session, "Continue");
            next.body["verification_strategy"] = json!("goal");
            next.body["verification_policy_target"] =
                json!({"development_id":original["id"],"expected_revision":revision});
            next
        };
        assert_eq!(api.post(change(0), "stale").await.unwrap_err().status, 412);
        api.post(change(1), "fresh").await?;
        let current = api.read(list()).await?;
        assert_eq!(
            current["items"][0]["verification_policy"]["strategy"],
            "goal"
        );
        assert_eq!(current["items"][0]["verification_policy"]["revision"], 2);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn route_cross_session_development_cannot_be_reassigned() {
    run_test(async |api, _| {
        let first = api.post(fresh("Private"), "one").await?.body;
        let second = api.post(fresh("Another"), "two").await?.body;
        let list = page("listSessionDevelopments", Some(id(&first["session"])), &[]);
        let task = api.read(list).await?["items"][0].clone();
        let mut stolen = follow(id(&second["session"]), "Continue");
        stolen.body["development_action"] = json!("continue");
        stolen.body["development_id"] = task["id"].clone();
        assert_eq!(api.post(stolen, "foreign").await.unwrap_err().status, 409);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn scope_unwrapped_writes_cannot_leave_a_partial_registration() {
    use zeekagent_storage::rusqlite::{Connection, OpenFlags};
    let temp = tempfile::tempdir().unwrap();
    let profile = temp.path().join("profile");
    let project = temp.path().join("project");
    fs::create_dir(&project).unwrap();
    let store = Store::open(profile.clone()).await.unwrap();
    store.shutdown().await.unwrap();
    let db = Connection::open_with_flags(
        profile.join("native.sqlite3"),
        OpenFlags::SQLITE_OPEN_READ_WRITE,
    )
    .unwrap();
    let mut req = request("createWorkspace", "", "", json!({"root_path":project}));
    prepare(&db, &mut req).unwrap();
    assert!(db.is_autocommit());
    assert_eq!(handle(&db, &req).unwrap_err().code, "internal_error");
    assert_eq!(
        db.query_row("SELECT count(*) FROM zeek_workspaces", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[tokio::test]
async fn integrity_relative_paths_cannot_bind_to_the_service_installation() {
    run_test(async |api, _| {
        let result = api.workspace(Path::new("."), "relative", json!([])).await;
        assert_eq!(result.unwrap_err().status, 422);
        let page = api.read(Call::new("listWorkspaces")).await?;
        assert_eq!(page["items"], json!([]));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn integrity_modified_cursor_signature_returns_expired() {
    run_test(async |api, _| {
        let first = api.post(fresh("First"), "one").await?.body;
        let session = id(&first["session"]);
        api.post(follow(session, "Second"), "two").await?;
        let start = api
            .read(page(
                "listMessages",
                Some(session),
                &[("limit", "1"), ("role", "user")],
            ))
            .await?;
        let token = start["next_cursor"].as_str().unwrap().to_owned() + "x";
        let req = page(
            "listMessages",
            Some(session),
            &[("cursor", &token), ("role", "user")],
        );
        assert_eq!(api.read(req).await.unwrap_err().status, 410);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn integrity_pending_title_cannot_overwrite_a_manual_edit() {
    run_test(async |api, _| {
        let first = api.post(fresh("Title"), "one").await?.body;
        let session = id(&first["session"]);
        api.patch(
            request(
                "patchSession",
                "session_id",
                session,
                json!({"title":"Manual"}),
            ),
            1,
        )
        .await?;
        let protected: bool = api
            .0
            .read(|db| {
                Ok(db.query_row(
                    "SELECT json_extract(payload_json,'$.user_renamed') FROM zeek_jobs
                WHERE kind='session_title'",
                    [],
                    |r| r.get(0),
                )?)
            })
            .await?;
        assert!(protected);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn integrity_cursor_reopens_on_the_same_profile_after_shutdown() {
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("profile");
    let store = Store::open(path.clone()).await.unwrap();
    let a = root.path().join("A");
    let b = root.path().join("B");
    fs::create_dir(&a).unwrap();
    fs::create_dir(&b).unwrap();
    let api = Api(&store);
    api.workspace(&a, "A", json!([])).await.unwrap();
    let second = api.workspace(&b, "B", json!([])).await.unwrap().body;
    let page_a = api
        .read(page("listWorkspaces", None, &[("limit", "1")]))
        .await
        .unwrap();
    let key = page_a["next_cursor"].as_str().unwrap();
    store.shutdown().await.unwrap();
    let reopened = Store::open(path).await.unwrap();
    let page_b = Api(&reopened)
        .read(page("listWorkspaces", None, &[("cursor", key)]))
        .await
        .unwrap();
    assert_eq!(page_b["items"], json!([second]));
    reopened.shutdown().await.unwrap();
}

async fn seed_history(api: &Api<'_>) -> Result<String, Error> {
    use zeekagent_storage::conversations::{NewMessage, append_message};
    let first = api.post(fresh("Initial message"), "one").await?.body;
    let session = id(&first["session"]).to_owned();
    let turn = first["run"]["turn_id"].as_str().unwrap().to_owned();
    let owner = session.clone();
    api.0
        .write(move |db| {
            let req = Call::new("fixture");
            let body = "Observed the confirmed item. ".repeat(50);
            for i in 0..480 {
                let text = format!("record {i} {body}");
                append_message(
                    db,
                    &req,
                    NewMessage {
                        session_id: &owner,
                        turn_id: Some(&turn),
                        invocation_id: None,
                        attempt_id: None,
                        role: "assistant",
                        agent_name: Some("assistant"),
                        status: "completed",
                        blocks: vec![json!({"type":"text","block_id":format!("b{i}"),"text":text,
                        "artifact_id":null,"tool_call_id":null,"tool_name":null,"data":null})],
                        source_ids: vec![],
                    },
                )?;
            }
            Ok(())
        })
        .await?;
    Ok(session)
}

#[tokio::test]
async fn inspection_history_pages_run_read_only_at_original_window_scale() {
    use std::time::Instant;
    run_test(async |api, _| {
        let session = seed_history(&api).await?;
        let signals = api.0.subscribe();
        let mut times = Vec::new();
        for _ in 0..24 {
            let start = Instant::now();
            let body = api
                .read(page("listMessages", Some(&session), &[("limit", "50")]))
                .await?;
            times.push(start.elapsed().as_micros());
            assert_eq!(body["items"].as_array().unwrap().len(), 50);
        }
        times.sort_unstable();
        let mut request = page("listMessages", Some(&session), &[("limit", "50")]);
        let mut total = 0;
        let start = Instant::now();
        loop {
            let body = api.read(request).await?;
            for message in body["items"].as_array().unwrap() {
                if total > 0 {
                    let text = message["content_blocks"][0]["text"].as_str().unwrap();
                    assert!(text.starts_with(&format!("record {} ", total - 1)));
                }
                total += 1;
            }
            let Some(token) = body["next_cursor"].as_str() else {
                break;
            };
            request = page("listMessages", Some(&session), &[("cursor", token)]);
        }
        assert_eq!(total, 481);
        println!(
            "history 481 rows, 24 first-page reads P50={} us P95={} us, all 10 pages={} us",
            times[11],
            times[22],
            start.elapsed().as_micros()
        );
        assert!(!signals.has_changed().unwrap());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn inspection_search_pages_are_stable_and_read_only() {
    use std::time::Instant;
    run_test(async |api, _| {
        let session = seed_history(&api).await?;
        let query = || {
            page(
                "searchMessages",
                None,
                &[
                    ("query", "observed"),
                    ("session_id", &session),
                    ("limit", "50"),
                ],
            )
        };
        let signals = api.0.subscribe();
        let mut times = Vec::new();
        for _ in 0..24 {
            let start = Instant::now();
            let body = api.read(query()).await?;
            times.push(start.elapsed().as_micros());
            assert_eq!(body["items"].as_array().unwrap().len(), 50);
        }
        times.sort_unstable();
        let mut req = query();
        let mut total = 0;
        let start = Instant::now();
        loop {
            let body = api.read(req).await?;
            for hit in body["items"].as_array().unwrap() {
                assert!(
                    hit["snippet"]
                        .as_str()
                        .unwrap()
                        .starts_with(&format!("record {total} "))
                );
                total += 1;
            }
            let Some(cursor) = body["next_cursor"].as_str() else {
                break;
            };
            req = query();
            req.query.insert("cursor".into(), cursor.into());
        }
        assert_eq!(total, 480);
        println!(
            "search 480 rows, 24 first-page reads P50={} us P95={} us, all 10 pages={} us",
            times[11],
            times[22],
            start.elapsed().as_micros()
        );
        assert!(!signals.has_changed().unwrap());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn integrity_a_frozen_search_does_not_acquire_newly_bound_session_text() {
    run_test(async |api, root| {
        let folder = root.join("w");
        fs::create_dir(&folder).unwrap();
        let w = api.workspace(&folder, "workspace", json!([])).await?.body;
        let mut initial = fresh("alpha public");
        initial.body["workspace_id"] = w["id"].clone();
        let original = api.post(initial, "first").await?.body;
        let second = api.post(fresh("alpha private"), "second").await?.body;
        let query = || {
            page(
                "searchMessages",
                None,
                &[("workspace_id", id(&w)), ("query", "alpha")],
            )
        };
        let first = api.read(query()).await?;
        assert_eq!(
            first["items"][0]["message"]["session_id"],
            original["session"]["id"]
        );
        let ws = id(&w).to_owned();
        let s = id(&second["session"]).to_owned();
        api.0
            .write(move |db| {
                db.execute(
                    "UPDATE zeek_sessions SET version=version+1,workspace_id=? WHERE id=?",
                    [ws, s],
                )?;
                Ok(())
            })
            .await?;
        let mut frozen = query();
        frozen.query.insert(
            "snapshot_cursor".into(),
            first["snapshot_cursor"].as_str().unwrap().into(),
        );
        let retained = api.read(frozen).await?;
        assert_eq!(retained["items"], first["items"]);
        assert_eq!(
            api.read(query()).await?["items"].as_array().unwrap().len(),
            2
        );
        Ok(())
    })
    .await
}

fn snapshot(first: &Value) -> Call {
    request(
        "getRunSnapshot",
        "run_id",
        first["run"]["run_id"].as_str().unwrap(),
        Value::Null,
    )
}

#[tokio::test]
async fn run_snapshot_has_a_consistent_scope_bound_event_cursor() {
    use zeekagent_storage::events::Subscription;
    run_test(async |api, _| {
        let first = api.post(fresh("Initial"), "one").await?.body;
        let view = api.read(snapshot(&first)).await?;
        assert_eq!(view["run"]["id"], first["run"]["run_id"]);
        assert_eq!(view["run"]["status"], "queued");
        assert_eq!(view["messages"][0]["turn_id"], first["run"]["turn_id"]);
        assert_eq!(view["checkpoint_sync"], "unverified");
        assert_eq!(view["page_links"], json!({}));
        for key in ["approvals", "invocations", "inputs", "questions"] {
            assert_eq!(view[key], json!([]));
        }
        let run = first["run"]["run_id"].as_str().unwrap().to_owned();
        let session = id(&first["session"]).to_owned();
        api.0
            .read(move |db| {
                let token = view["snapshot_cursor"].as_str().unwrap();
                let source = Subscription::new(None, Some(run), false)?;
                let (head, latest) = source.at_head(db)?;
                assert_eq!(view["snapshot_version"], head);
                assert_eq!(token, latest);
                let position = source.start(db, Some(token))?;
                assert!(source.read(db, &position)?.frames.is_empty());
                let other = Subscription::new(Some(session), None, false)?;
                assert!(other.start(db, Some(token)).is_err());
                Ok(())
            })
            .await?;
        Ok(())
    })
    .await
}

#[tokio::test]
async fn run_snapshot_refuses_missing_pending_records() {
    run_test(async |api, _| {
        let first = api.post(fresh("Initial"), "one").await?.body;
        api.0
            .write(|db| {
                db.execute(
                    "UPDATE zeek_runs SET snapshot_json=json_set(snapshot_json,
                 '$.pending_approval_ids',json_array('missing'))",
                    [],
                )?;
                Ok(())
            })
            .await?;
        assert_eq!(api.read(snapshot(&first)).await.unwrap_err().status, 503);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn run_snapshot_respects_session_revocation() {
    run_test(async |api, _| {
        let first = api.post(fresh("Initial"), "one").await?.body;
        api.0
            .write(|db| {
                db.execute(
                    "UPDATE zeek_sessions SET deleted_at='2026-12-21T12:00:00Z'",
                    [],
                )?;
                Ok(())
            })
            .await?;
        assert_eq!(api.read(snapshot(&first)).await.unwrap_err().status, 404);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn run_snapshot_oversized_history_links_stay_frozen() {
    use zeekagent_storage::conversations::{NewMessage, append_message};
    run_test(async |api, _| {
        let first = api.post(fresh("Initial"), "one").await?.body;
        let session = id(&first["session"]);
        let own = session.to_owned();
        api.0.write(move |db| {
            let req = Call::new("fixture");
            for i in 0..100 {
                append_message(db, &req, NewMessage {
                    session_id:&own, turn_id:None, invocation_id:None, attempt_id:None, role:"system",
                    agent_name:None, status:"completed", source_ids:vec![],
                    blocks:vec![json!({"type":"text","text":format!("Note {i}"),"block_id":format!("b{i}")})],
                })?;
            }
            Ok(())
        }).await?;
        let view = api.read(snapshot(&first)).await?;
        assert_eq!(view["messages"].as_array().unwrap().len(),100);
        let cursor = view["page_links"]["messages"].as_str().unwrap()
            .strip_prefix(&format!("/api/v1/sessions/{session}/messages?cursor=")).unwrap();
        api.post(follow(session, "Late arrival"),"two").await?;
        let end = api.read(page("listMessages",Some(session),&[("cursor",cursor)])).await?;
        assert_eq!(end["items"].as_array().unwrap().len(),1);
        assert_eq!(end["items"][0]["content_blocks"][0]["text"],"Note 99");
        assert!(end["next_cursor"].is_null());
        Ok(())
    }).await
}

#[tokio::test]
async fn search_rank_does_not_change_under_the_same_snapshot() {
    run_test(async |api, _| {
        api.post(fresh("alpha"), "first").await?;
        let query = || page("searchMessages", None, &[("query", "alpha")]);
        let result = api.read(query()).await?;
        api.post(fresh("unrelated long message"), "second").await?;
        let mut frozen = query();
        frozen.query.insert(
            "snapshot_cursor".into(),
            result["snapshot_cursor"].as_str().unwrap().into(),
        );
        assert_eq!(api.read(frozen).await?["items"], result["items"]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn search_rank_counts_only_documents_in_the_authorized_session() {
    run_test(async |api, _| {
        let first = api.post(fresh("alpha"), "first").await?.body;
        let session = id(&first["session"]);
        let query = || {
            page(
                "searchMessages",
                None,
                &[("query", "alpha"), ("session_id", session)],
            )
        };
        let result = api.read(query()).await?;
        api.post(fresh("unrelated words in another session"), "second")
            .await?;
        assert_eq!(api.read(query()).await?["items"], result["items"]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn search_rank_matches_legacy_fts_for_unicode_frequencies_and_paging() {
    run_test(async |api, _| {
        let first = api.post(fresh("cafe one two"), "first").await?.body;
        let session = id(&first["session"]);
        api.post(follow(session, "cafe caf\u{e9} one two"), "second")
            .await?;
        for i in 0..4 {
            let term = format!("a b {i}");
            api.post(follow(session, &term), &format!("extra{i}"))
                .await?;
        }
        let expected = api
            .0
            .read(|db| {
                let mut q = db.prepare(
                    "SELECT rowid,-bm25(zeek_message_search) FROM zeek_message_search
                 WHERE zeek_message_search MATCH 'cafe AND one' ORDER BY 2 DESC,rowid",
                )?;
                let rows = q.query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, f64>(1)?)))?;
                Ok(rows.collect::<zeekagent_storage::rusqlite::Result<Vec<_>>>()?)
            })
            .await?;
        assert_eq!(expected.len(), 2);
        assert_eq!(expected[0].0, 2);
        let mut query = page(
            "searchMessages",
            None,
            &[("query", "cafe one"), ("limit", "1")],
        );
        for (index, (row, score)) in expected.into_iter().enumerate() {
            let found = api.read(query).await?;
            let item = &found["items"][0];
            assert_eq!(
                item["snippet"].as_str().unwrap().contains("caf\u{e9}"),
                row == 2
            );
            assert!((item["score"].as_f64().unwrap() - score).abs() < 1e-12);
            query = page("searchMessages", None, &[("query", "cafe one")]);
            if index == 0 {
                api.post(follow(session, "cafe one"), "late").await?;
                query.query.insert(
                    "cursor".into(),
                    found["next_cursor"].as_str().unwrap().into(),
                );
            } else {
                assert!(found["next_cursor"].is_null());
            }
        }
        Ok(())
    })
    .await
}
