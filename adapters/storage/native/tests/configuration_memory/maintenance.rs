use super::*;
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};
use zeekagent_models::client::Cancellation;

#[path = "extraction.rs"]
mod extraction_contract;

async fn claim(store: &Arc<Store>) -> Result<execution::JobLease> {
    let req = call(store, "claim");
    Ok(store
        .write(move |db| execution::claim_job(db, &req, "memory-operator", memory::JOB_KINDS))
        .await?
        .unwrap())
}

async fn run(store: &Arc<Store>, job: execution::JobLease) -> Result<Value> {
    memory::execute_job(store.clone(), job, Cancellation::new()).await
}

async fn list(store: &Arc<Store>, op: &str, filter: Option<(&str, &str)>) -> Result<Vec<Value>> {
    let mut req = call(store, op);
    if let Some((key, name)) = filter {
        req.query.insert(key.into(), name.into());
    }
    let reply = memory::dispatch(store, req, None).await?;
    Ok(reply.body["items"].as_array().unwrap().clone())
}

#[tokio::test]
async fn a_rebuild_counts_only_the_accepted_versions_and_rejects_a_substituted_owner() {
    isolated(async |store, root| {
        let first = manual(store, "keep", "Leave this version intact.").await?;
        let other = manual(store, "change", "A mutable fact.").await?;
        let workspace = workspace(store, &root.join("hidden")).await?;
        post(
            store,
            "createMemory",
            "private",
            json!({"content":"Project only.","category":"constraint",
            "scope":"workspace","workspace_id":workspace["id"]}),
        )
        .await?;
        let op = post(
            store,
            "rebuildMemoryIndex",
            "index",
            json!({"index_name":"memory_keyword"}),
        )
        .await?;
        let job = claim(store).await?;
        assert_eq!(job.job_id, op["job_id"]);
        assert_eq!(job.payload["sources"].as_array().unwrap().len(), 2);
        let mut changed = job.clone();
        changed.payload["scope_id"] = workspace["id"].clone();
        assert!(run(store, changed).await.is_err());
        request(
            store,
            "patchMemory",
            &other,
            json!({"content":"A later version."}),
        )
        .await?;
        let finished = run(store, job).await?;
        assert_eq!(finished["status"], "succeeded", "{finished}");
        assert_eq!(finished["result"]["items_skipped"], 1);
        assert_eq!(finished["result"]["items_indexed"], 1);
        assert_eq!(
            search(store, "intact").await?[0]["memory"]["id"],
            first["id"]
        );
        assert_eq!(
            list(store, "listMemoryIndexJobs", Some(("status", "succeeded"))).await?,
            vec![finished]
        );
        assert!(
            list(
                store,
                "listMemoryIndexJobs",
                Some(("index_name", "memory_semantic"))
            )
            .await?
            .is_empty()
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cancellation_is_bound_to_the_job_revision_and_is_replayable() {
    isolated(async |store, _| {
        let op = post(
            store,
            "rebuildMemoryIndex",
            "index",
            json!({"index_name":"memory_keyword"}),
        )
        .await?;
        let job = list(store, "listMemoryIndexJobs", None)
            .await?
            .pop()
            .unwrap();
        assert_eq!(job["id"], op["job_id"]);
        let send = async |v: i64| {
            let mut req = call(store, "cancelMemoryIndexJob");
            req.version = Some(v);
            req.path.insert("job_id".into(), id(&job).into());
            req.body = json!({"expected_version":v});
            let key = RequestKey::new("POST", "/cancel", &format!("stop-{v}"), &req)?;
            memory::dispatch(store, req, Some(key)).await
        };
        let v = job["version"].as_i64().unwrap();
        assert_eq!(send(v + 1).await.unwrap_err().status, 412);
        let done = send(v).await?.body;
        assert_eq!(done["status"], "cancelled");
        assert_eq!(done, send(v).await?.body);
        Ok(())
    })
    .await
}

async fn settings(store: &Arc<Store>, memory: Value) -> Result<()> {
    let prior = configuration::dispatch(store, call(store, "getServiceSettings"), None)
        .await?
        .body;
    let mut req = call(store, "patchServiceSettings");
    req.body = json!({"memory":memory});
    req.version = prior["version"].as_i64();
    let token = RequestKey::new(
        "PATCH",
        "settings",
        &format!("patch-{}", prior["version"]),
        &req,
    )?;
    configuration::dispatch(store, req, Some(token)).await?;
    Ok(())
}

async fn configure(store: &Arc<Store>, listener: &TcpListener, automatic: bool) -> Result<()> {
    memory::install_model_limiter(store, Arc::new(tokio::sync::Semaphore::new(1)))?;
    let url = format!("http://{}/v1", listener.local_addr().unwrap());
    post(store,"createProvider","local",json!({"write_scope":{"scope":"user"},"enabled":true,
        "definition":{"name":"fixture","protocol":"openai_chat","base_url":url,
            "model_profiles":[{"name":"test","vision":false,"tool_calling":true,"structured_output":false,
                "context_window_tokens":32000,"max_output_tokens":4096}],
            "embedding_profile":{"model":"lookup","base_url":url,"dimensions":16}}})).await?;
    settings(
        store,
        json!({"embedding_provider_ref":"fixture","automatic_extraction":automatic}),
    )
    .await
}

async fn respond(listener: &TcpListener, path: &str, reply: impl FnOnce(&Value) -> Value) -> Value {
    respond_after(listener, path, async move |body| reply(body)).await
}

async fn respond_after(
    listener: &TcpListener,
    path: &str,
    reply: impl AsyncFnOnce(&Value) -> Value,
) -> Value {
    let (socket, _) = listener.accept().await.unwrap();
    let mut stream = BufReader::new(socket);
    let mut length = None;
    let mut first = String::new();
    stream.read_line(&mut first).await.unwrap();
    assert!(first.starts_with(&format!("POST /v1/{path} ")), "{first}");
    loop {
        let mut line = String::new();
        assert_ne!(stream.read_line(&mut line).await.unwrap(), 0);
        if line == "\r\n" {
            break;
        }
        if let Some(v) = line.to_lowercase().strip_prefix("content-length:") {
            length = Some(v.trim().parse::<usize>().unwrap());
        }
    }
    let mut bytes = vec![0; length.unwrap()];
    stream.read_exact(&mut bytes).await.unwrap();
    let request: Value = serde_json::from_slice(&bytes).unwrap();
    let text = reply(&request).await.to_string();
    let header = format!(
        "HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n",
        text.len()
    );
    stream.write_all(header.as_bytes()).await.unwrap();
    stream.write_all(text.as_bytes()).await.unwrap();
    stream.flush().await.unwrap();
    request
}

fn vector(body: &Value) -> Value {
    let items = body["input"]
        .as_array()
        .unwrap()
        .iter()
        .enumerate()
        .map(|(i, v)| {
            let mut result = vec![0.0; 16];
            result[usize::from(v.as_str().unwrap().contains("yellow"))] = 1.0;
            json!({"index":i,"embedding":result})
        })
        .collect::<Vec<_>>();
    json!({"data":items,"usage":{"prompt_tokens":12,"total_tokens":12}})
}

async fn semantic(store: &Arc<Store>, query: &str) -> Result<Value> {
    let mut req = call(store, "searchMemories");
    req.body = json!({"query":query,"scope":"user","mode":"semantic"});
    Ok(memory::dispatch(store, req, None).await?.body)
}

#[tokio::test]
async fn ambiguous_embedding_alias_never_sends_the_query_to_the_decoded_provider() {
    isolated(async |store, _| {
        let deadline = std::time::Duration::from_secs(10);
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        configure(store, &http, false).await?;
        manual(store, "note", "A synthetic note.").await?;
        settings(store, json!({"embedding_provider_ref":"fixt%75re"})).await?;
        post(store, "rebuildMemoryIndex", "index", json!({"index_name":"memory_semantic"})).await?;
        let lease = claim(store).await?;
        let (finished, _) = tokio::time::timeout(deadline, async {
            tokio::join!(run(store, lease), respond(&http, "embeddings", vector))
        }).await.expect("The unique alias must reach the local provider");
        assert_eq!(finished?["status"], "succeeded");
        let url = format!("http://{}/v1", http.local_addr().unwrap());
        let literal = post(store, "createProvider", "literal", json!({
            "write_scope":{"scope":"user"},"enabled":true,
            "definition":{"name":"fixt%75re","protocol":"openai_chat","base_url":url,
                "model_profiles":[], "embedding_profile":{"model":"lookup","base_url":url,"dimensions":16}}
        })).await?;
        let denied = tokio::select! {
            result = semantic(store, "confidential search probe") => result.unwrap_err(),
            _ = http.accept() => panic!("Ambiguous selection opened an outbound connection"),
        };
        assert_eq!(denied.status, 409);
        assert!(!format!("{denied:?}").contains("confidential search"));
        settings(store, json!({"embedding_provider_ref":id(&literal)})).await?;
        let responses = async {
            respond(&http, "embeddings", vector).await;
            respond(&http, "embeddings", vector).await
        };
        let (result, request) = tokio::time::timeout(deadline, async {
            tokio::join!(semantic(store, "chosen by id"), responses)
        }).await.expect("An explicit resource ID must remain usable");
        assert_eq!(request["input"], json!(["chosen by id"]));
        assert_eq!(result?["items"].as_array().unwrap().len(), 1);
        Ok(())
    }).await
}

#[tokio::test]
async fn approved_semantic_rebuild_reuses_current_vectors_and_charges_only_the_query_at_search() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        configure(store, &http, false).await?;
        let item = manual(store, "one", "Use a yellow pen.").await?;
        manual(store, "two", "Use a black pen.").await?;
        let server = tokio::spawn(async move {
            let batch = respond(&http, "embeddings", vector).await;
            assert_eq!(batch["input"].as_array().unwrap().len(), 2);
            let query = respond(&http, "embeddings", vector).await;
            assert_eq!(query["input"], json!(["yellow flowers"]));
        });
        post(
            store,
            "rebuildMemoryIndex",
            "index",
            json!({"index_name":"memory_semantic"}),
        )
        .await?;
        let job = run(store, claim(store).await?).await?;
        assert_eq!(job["status"], "succeeded", "{job}");
        assert_eq!(job["result"]["usage"]["input_tokens"], 12);
        let result = semantic(store, "yellow flowers").await?;
        assert_eq!(result["usage"]["input_tokens"], 12);
        assert_eq!(result["items"][0]["memory"]["id"], item["id"]);
        assert_eq!(result["items"][1]["score"], 0.0);
        server.await.unwrap();
        Ok(())
    })
    .await
}

#[tokio::test]
async fn embedding_failure_does_not_expose_the_query_or_payload_in_diagnostics() {
    isolated(async |store, _| {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        configure(store, &listener, false).await?;
        manual(store, "private", "Sensitive local detail.").await?;
        let server = tokio::spawn(async move {
            respond(&listener, "embeddings", vector).await;
            respond(
                &listener,
                "embeddings",
                |body| json!({"error":{"message":body["input"]}}),
            )
            .await;
        });
        let failure = semantic(store, "private query redaction probe")
            .await
            .unwrap_err();
        assert_eq!(failure.status, 503);
        let view = format!("{failure:?}");
        assert!(!view.contains("private query") && !view.contains("Sensitive"));
        server.await.unwrap();
        Ok(())
    })
    .await
}

async fn extraction(store: &Arc<Store>) -> Result<execution::JobLease> {
    let (lease, actor) = begin(store, "I prefer short summaries.").await?;
    finish_conversation(store, lease, actor).await
}

async fn finish_conversation(
    store: &Arc<Store>,
    lease: execution::Lease,
    actor: String,
) -> Result<execution::JobLease> {
    let req = call(store, "finished");
    store
        .write(move |db| {
            execution::finish_invocation(db, &req, &lease, &actor, "succeeded", None, None)?;
            execution::record_disposition(
                db,
                &req,
                &lease,
                "not_required",
                "intent:chat",
                json!({"kind":"conversation"}),
            )?;
            execution::apply(
                db,
                &req,
                &lease,
                execution::Action::Finish {
                    outcome: execution::Outcome::Succeeded,
                    reason: None,
                },
            )?;
            Ok(())
        })
        .await?;
    claim(store).await
}

async fn complete(http: TcpListener, source: String) {
    let fact = json!({"content":"Use concise summaries.","category":"preference","scope":"user",
        "confidence":0.92,"source_ids":[source]});
    let text = json!({"summary":"A durable preference.","facts":[fact]}).to_string();
    let payload = respond(&http, "chat/completions", |_| {
        json!({"id":"reply","choices":[
        {"finish_reason":"stop","message":{"role":"assistant","content":text}}],
        "usage":{"prompt_tokens":13,"completion_tokens":7,"total_tokens":20}})
    })
    .await;
    assert!(
        payload["messages"]
            .to_string()
            .contains("I prefer short summaries.")
    );
}

#[tokio::test]
async fn automatic_extraction_publishes_only_an_approved_message_version_and_real_model_receipt() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        configure(store, &http, true).await?;
        let lease = extraction(store).await?;
        assert!(
            !lease
                .payload
                .to_string()
                .contains("I prefer short summaries.")
        );
        let source = id(&lease.payload["sources"][0]).to_owned();
        let responder = tokio::spawn(complete(http, source.clone()));
        let job = run(store, lease).await?;
        assert_eq!(job["status"], "succeeded", "{job}");
        responder.await.unwrap();
        let items = search(store, "concise").await?;
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["memory"]["source_ids"][0], source);
        assert_eq!(job["result"]["usage"]["total_tokens"], 20);
        assert_eq!(job["result"]["memory_ids"][0], items[0]["memory"]["id"]);
        assert_eq!(list(store, "listMemoryJobs", None).await?, vec![job]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn an_unrelated_message_citation_rejects_the_entire_extraction_and_preserves_its_receipt() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        configure(store, &http, true).await?;
        let lease = extraction(store).await?;
        let responder = tokio::spawn(complete(http, "msg_other_session".into()));
        let job = run(store, lease).await?;
        assert_eq!(job["status"], "failed", "{job}");
        responder.await.unwrap();
        assert!(search(store, "concise").await?.is_empty());
        let count: i64 = store
            .read(|db| {
                Ok(db.query_row(
                    "SELECT count(*) FROM zeek_model_requests
            WHERE receipt_json IS NOT NULL",
                    [],
                    |r| r.get(0),
                )?)
            })
            .await?;
        assert_eq!(count, 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn disabling_automatic_extraction_after_enqueue_prevents_any_request() {
    isolated(async |store, _| {
        let http = TcpListener::bind("127.0.0.1:0").await.unwrap();
        configure(store, &http, true).await?;
        let lease = extraction(store).await?;
        settings(store, json!({"automatic_extraction":false})).await?;
        let job = run(store, lease).await?;
        assert_eq!(job["status"], "failed");
        let count: i64 = store
            .read(|db| {
                Ok(db.query_row("SELECT count(*) FROM zeek_model_requests", [], |r| r.get(0))?)
            })
            .await?;
        assert_eq!(count, 0);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn model_completion_keeps_the_versioned_reference_without_sending_private_connection_configuration()
 {
    isolated(async |store, _| {
        let source = model(store).await?;
        let mut req = call(store, "getCatalog");
        req.path.insert("kind".into(), "models".into());
        req.query.insert("query".into(), "FiXtuRe".into());
        let response = configuration::dispatch(store, req, None).await?.body;
        let item = &response["items"][0];
        assert_eq!(item["name"], "fixture/test");
        assert_eq!(item["qualified_name"], format!("{}/test", id(&source)));
        assert_eq!(item["available"], true);
        assert!(!item.to_string().contains("127.0.0.1"));
        Ok(())
    })
    .await
}
