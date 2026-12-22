//! The only provider is a loopback socket. A structured return value cannot
//! dispatch a tool, become a chat message, or create a second billable call.
use super::*;
use std::time::Duration;
use tokio::time::timeout;

const NAME: &str = "ExtractedMemories";
const LIMIT: Duration = Duration::from_secs(15);

async fn arrange(
    store: &Arc<Store>,
    http: &TcpListener,
    kind: &str,
) -> Result<execution::JobLease> {
    configure(store, http, true).await?;
    if kind != "auto" {
        let mut definition = json!({"name":"writer","protocol":"openai_chat",
            "base_url":format!("http://{}/v1",http.local_addr().unwrap()),
            "model_profiles":[{"name":"result","vision":false,"tool_calling":kind!="text",
                "structured_output":kind=="schema","context_window_tokens":32000,"max_output_tokens":4096}]});
        if kind == "named" {
            definition["integration_id"] = json!("chatopenai");
        }
        post(
            store,
            "createProvider",
            "writer",
            json!({
                "write_scope":{"scope":"user"},"enabled":true,"definition":definition
            }),
        )
        .await?;
        settings(store, json!({"extraction_model_ref":"writer/result"})).await?;
    }
    extraction(store).await
}

fn response(source: &str, names: &[&str]) -> Value {
    let document = json!({"summary":"Presentation.","facts":[{"content":"Prefer concise summaries.",
        "category":"preference","scope":"user","confidence":0.8,"source_ids":[source]}]});
    let mut result = json!({"id":"answer","choices":[{"finish_reason":"stop",
        "message":{"role":"assistant","content":document.to_string()}}],
        "usage":{"prompt_tokens":13,"completion_tokens":7,"total_tokens":20}});
    if !names.is_empty() {
        let choice = &mut result["choices"][0];
        choice["finish_reason"] = json!("tool_calls");
        choice["message"]["content"] = Value::Null;
        choice["message"]["tool_calls"] = Value::Array(
            names
                .iter()
                .enumerate()
                .map(|(n, name)| {
                    json!({"id":format!("result-{n}"),"type":"function",
                "function":{"name":name,"arguments":document.to_string()}})
                })
                .collect(),
        );
    }
    result
}

async fn exchange(
    store: &Arc<Store>,
    listener: &TcpListener,
    lease: execution::JobLease,
    reply: Value,
) -> Result<(Value, Value)> {
    let (job, payload) = timeout(LIMIT, async {
        tokio::join!(
            run(store, lease),
            respond(listener, "chat/completions", |_| reply)
        )
    })
    .await
    .expect("The authorized request must reach the loopback listener");
    Ok((job?, payload))
}

async fn counts(store: &Arc<Store>) -> Result<(i64, i64, i64)> {
    store
        .read(|db| {
            Ok(db.query_row(
                "SELECT
        (SELECT count(*) FROM zeek_messages),
        (SELECT count(*) FROM zeek_model_requests),
        (SELECT count(*) FROM zeek_model_requests WHERE receipt_json IS NOT NULL)",
                [],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )?)
        })
        .await
}

#[tokio::test]
async fn the_tool_only_model_returns_a_single_owned_document_without_changing_chat() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "auto").await?;
        let source = id(&lease.payload["sources"][0]).to_owned();
        let before = counts(store).await?;
        let (job, request) =
            exchange(store, &http, lease.clone(), response(&source, &[NAME])).await?;
        assert_eq!(job["status"], "succeeded");
        assert_eq!(request["tools"].as_array().unwrap().len(), 1);
        let function = &request["tools"][0]["function"];
        assert_eq!(function["name"], NAME);
        assert_eq!(
            function["parameters"]["properties"]["facts"]["items"]["properties"]["scope"]["enum"],
            json!(["user"])
        );
        assert!(request.get("response_format").is_none());
        assert_eq!(job["result"]["usage"]["total_tokens"], 20);
        let saved = search(store, "concise").await?;
        assert_eq!(saved.len(), 1);
        assert_eq!(saved[0]["memory"]["source_ids"], json!([source]));
        assert_eq!(
            saved[0]["memory"]["source_digest"],
            job["result"]["source_digest"]
        );
        assert!(run(store, lease).await.is_err());
        assert_eq!(counts(store).await?, (before.0, 1, 1));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_forced_return_uses_the_frozen_designated_model() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "named").await?;
        let reply = response(id(&lease.payload["sources"][0]), &[NAME]);
        let (job, request) = exchange(store, &http, lease, reply).await?;
        assert_eq!(request["model"], "result");
        assert_eq!(request["tool_choice"]["function"]["name"], NAME);
        assert_eq!(job["status"], "succeeded");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn native_schema_wins_when_both_output_modes_are_available() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "schema").await?;
        let reply = response(id(&lease.payload["sources"][0]), &[]);
        let (job, request) = exchange(store, &http, lease, reply).await?;
        assert_eq!(request["response_format"]["json_schema"]["name"], NAME);
        assert!(request.get("tools").is_none());
        assert_eq!(job["status"], "succeeded");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn text_only_extraction_keeps_the_local_json_validator() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "text").await?;
        let reply = response(id(&lease.payload["sources"][0]), &[]);
        let (job, request) = exchange(store, &http, lease, reply).await?;
        assert!(request.get("response_format").is_none() && request.get("tools").is_none());
        assert_eq!(job["status"], "succeeded");
        assert_eq!(search(store, "concise").await?.len(), 1);
        Ok(())
    })
    .await
}

async fn rejected(mode: &str, names: &[&str], mismatch: bool) {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, mode).await?;
        let source = if mismatch {
            "msg_unrelated"
        } else {
            id(&lease.payload["sources"][0])
        };
        let reply = response(source, names);
        let before = counts(store).await?;
        let (job, _) = exchange(store, &http, lease, reply).await?;
        assert_eq!(job["status"], "failed");
        assert!(search(store, "concise").await?.is_empty());
        assert_eq!(counts(store).await?, (before.0, 1, 1));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_named_return_cannot_be_downgraded_to_text() {
    rejected("named", &[], false).await
}

#[tokio::test]
async fn multiple_answers_are_rejected_without_a_second_request() {
    rejected("auto", &[NAME, NAME], false).await
}

#[tokio::test]
async fn a_result_tool_cannot_write_a_fact_about_another_session() {
    rejected("auto", &[NAME], true).await
}

#[tokio::test]
async fn an_execution_tool_is_never_dispatched_by_extraction() {
    rejected("auto", &["remember_memory"], false).await
}

#[tokio::test]
async fn revocation_in_flight_records_the_actual_receipt_without_publishing_the_fact() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "auto").await?;
        let reply = response(id(&lease.payload["sources"][0]), &[NAME]);
        let before = counts(store).await?;
        let hook = async |_request: &Value| {
            settings(store, json!({"automatic_extraction":false}))
                .await
                .unwrap();
            reply
        };
        let (job, _) = timeout(LIMIT, async {
            tokio::join!(
                run(store, lease),
                respond_after(&http, "chat/completions", hook)
            )
        })
        .await
        .unwrap();
        assert_eq!(job?["status"], "failed");
        assert!(search(store, "concise").await?.is_empty());
        assert_eq!(counts(store).await?, (before.0, 1, 1));
        Ok(())
    })
    .await
}

async fn later(store: &Arc<Store>, session: &str) -> Result<execution::JobLease> {
    follow(store, session, "follow", "I prefer metric units.").await
}

async fn follow(
    store: &Arc<Store>,
    session: &str,
    token: &str,
    text: &str,
) -> Result<execution::JobLease> {
    let mut req = call(store, "createTurn");
    req.path.insert("session_id".into(), session.into());
    req.body = json!({"development_action":"new","model_ref":"fixture/test",
        "input":{"content_blocks":[{"type":"text","text":text}]}});
    let key = RequestKey::new("POST", "/turns", token, &req)?;
    let (req, key) = conversations::refresh_for_admission(store, req, key)
        .await?
        .unwrap();
    store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await?;
    let req = call(store, "execute");
    let (lease, actor) = store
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
        .await?;
    finish_conversation(store, lease, actor).await
}

async fn unsent(store: &Arc<Store>, lease: execution::JobLease) -> Result<()> {
    // A worker failed before registering a model operation. The source
    // remains eligible on a later approved turn with the exact same target.
    let req = call(store, "reconcile");
    store
        .write(move |db| {
            execution::complete_job(
                db,
                &req,
                &lease,
                "failed",
                Value::Null,
                vec![json!({"severity":"error","code":"dependency_unavailable",
                "message":"Temporary transport failure.","details":{}})],
            )?;
            Ok(())
        })
        .await
}

#[tokio::test]
async fn a_new_turn_keeps_an_unsubmitted_message_for_the_same_binding() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "auto").await?;
        let session = lease.session_id.clone().unwrap();
        let original = lease.payload["sources"][0].clone();
        unsent(store, lease).await?;
        let next = later(store, &session).await?;
        let sources = next.payload["sources"].as_array().unwrap();
        assert_eq!(sources.len(), 2);
        assert_eq!(sources[0], original);
        assert_eq!(counts(store).await?.1, 0);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_new_turn_cannot_export_an_unsubmitted_message_to_another_designated_model() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "named").await?;
        let session = lease.session_id.clone().unwrap();
        let original = lease.payload["sources"][0].clone();
        unsent(store, lease).await?;
        settings(store, json!({"extraction_model_ref":"fixture/test"})).await?;
        let next = later(store, &session).await?;
        assert_eq!(next.payload["model_ref"], "fixture/test");
        let sources = next.payload["sources"].as_array().unwrap();
        assert_eq!(sources.len(), 1);
        assert_ne!(sources[0], original);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_new_turn_does_not_retry_a_delivered_but_invalid_proposal() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "auto").await?;
        let session = lease.session_id.clone().unwrap();
        let original = lease.payload["sources"][0].clone();
        let (failed, _) = exchange(store, &http, lease, response("msg_unowned", &[])).await?;
        assert_eq!(failed["status"], "failed");
        let next = later(store, &session).await?;
        let sources = next.payload["sources"].as_array().unwrap();
        assert_eq!(sources.len(), 1);
        assert_ne!(sources[0], original);
        let reply = response(id(&sources[0]), &[NAME]);
        let (job, wire) = exchange(store, &http, next, reply).await?;
        assert_eq!(job["status"], "succeeded");
        assert!(wire["messages"].to_string().contains("metric units"));
        assert!(!wire["messages"].to_string().contains("short summaries"));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn restoring_the_switch_does_not_resubmit_a_withdrawn_extraction() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "auto").await?;
        let session = lease.session_id.clone().unwrap();
        let original = lease.payload["sources"][0].clone();
        settings(store, json!({"automatic_extraction":false})).await?;
        assert_eq!(run(store, lease).await?["status"], "failed");
        assert_eq!(counts(store).await?.1, 0);
        settings(store, json!({"automatic_extraction":true})).await?;
        let next = later(store, &session).await?;
        let sources = next.payload["sources"].as_array().unwrap();
        assert_eq!(sources.len(), 1);
        assert_ne!(sources[0], original);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn publication_rechecks_the_credential_revision_of_a_prepared_segment() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "schema").await?;
        let reply = response(id(&lease.payload["sources"][0]), &[]);
        // Fault injection in the isolated store only. The persisted result
        // is valid, but its receipt no longer proves current authorization.
        store
            .write(|db| {
                db.execute_batch(
                    "CREATE TEMP TRIGGER invalidate_binding AFTER UPDATE OF proposals
                ON zeek_memory_job_steps WHEN NEW.proposals IS NOT NULL BEGIN
                UPDATE zeek_model_requests SET credential_revision=credential_revision+1;
                END;",
                )?;
                Ok(())
            })
            .await?;
        let (failed, _) = exchange(store, &http, lease, reply).await?;
        assert_eq!(failed["status"], "failed");
        assert!(search(store, "concise").await?.is_empty());
        assert_eq!(counts(store).await?.2, 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn only_the_never_submitted_message_survives_an_interrupted_multi_segment_job() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let first = arrange(store, &http, "auto").await?;
        let session = first.session_id.clone().unwrap();
        let sent = first.payload["sources"][0].clone();
        unsent(store, first).await?;
        let next = follow(store, &session, "long", &"project. ".repeat(3400)).await?;
        let segments = next.payload["segments"].as_array().unwrap();
        assert!(segments.len() > 1);
        let pending = next.payload["sources"][1].clone();
        assert_eq!(segments[0]["ranges"][0]["id"], sent["id"]);
        assert_eq!(segments[1]["ranges"][0]["id"], pending["id"]);
        // Abort only the second request admission, before transport can start.
        store
            .write(|db| {
                db.execute_batch(
                    "CREATE TEMP TRIGGER fail_admission BEFORE INSERT ON zeek_model_requests
                 WHEN EXISTS(SELECT 1 FROM zeek_model_requests)
                 BEGIN SELECT RAISE(ABORT,'Temporary storage failure'); END;",
                )?;
                Ok(())
            })
            .await?;
        let (job, _) = exchange(store, &http, next, response(id(&sent), &[])).await?;
        assert_eq!(job["status"], "failed");
        assert_eq!(job["diagnostics"][0]["code"], "dependency_unavailable");
        assert_eq!(counts(store).await?.1, 1);
        let last = later(store, &session).await?;
        let selected = last.payload["sources"].as_array().unwrap();
        assert!(!selected.contains(&sent));
        assert!(selected.contains(&pending));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_lost_provider_reply_needs_reconciliation_and_cannot_be_sent_again() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "auto").await?;
        let interrupted = async {
            let (mut socket, _) = http.accept().await.unwrap();
            let mut first = [0; 1];
            socket.read_exact(&mut first).await.unwrap();
        };
        let (job, _) = timeout(LIMIT, async {
            tokio::join!(run(store, lease.clone()), interrupted)
        })
        .await
        .unwrap();
        let held = job?;
        assert_eq!(held["status"], "recovery_required");
        assert_eq!(run(store, lease).await?, held);
        let (_, issued, receipts) = counts(store).await?;
        assert_eq!((issued, receipts), (1, 0));
        assert!(search(store, "concise").await?.is_empty());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_cancelled_extraction_is_not_a_transient_transfer_failure() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let lease = arrange(store, &http, "auto").await?;
        let session = lease.session_id.clone().unwrap();
        let original = lease.payload["sources"][0].clone();
        let stop = Cancellation::new();
        stop.cancel();
        let cancelled = memory::execute_job(store.clone(), lease, stop).await?;
        assert_eq!(cancelled["status"], "cancelled");
        let next = later(store, &session).await?;
        let sources = next.payload["sources"].as_array().unwrap();
        assert_eq!(sources.len(), 1);
        assert_ne!(sources[0], original);
        assert_eq!(counts(store).await?.1, 0);
        Ok(())
    })
    .await
}
