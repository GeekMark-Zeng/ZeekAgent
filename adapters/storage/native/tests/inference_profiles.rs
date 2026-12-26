//! Admitted requests keep their original model parameters. The endpoint,
//! permissions and provider identity must remain continuously authorized.
use std::{sync::Arc, time::Duration};

use serde_json::{Value, json};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
    time::timeout,
};
use zeekagent_models::{
    Message, ModelRequest,
    client::{Cancellation, Purpose},
};
use zeekagent_storage::{
    Call, Error, RequestKey, Result, Store, configuration, context, conversations,
    execution::{self, InvocationSpec, Limits},
    inference::run,
    providers,
};

struct Fixture {
    store: Arc<Store>,
    listener: Arc<TcpListener>,
    provider: Value,
    root: tempfile::TempDir,
}

impl Fixture {
    async fn open() -> Result<Self> {
        let root = tempfile::tempdir().unwrap();
        let store = Arc::new(Store::open(root.path().join("profile")).await?);
        let listener = Arc::new(TcpListener::bind("127.0.0.1:0").await.unwrap());
        let endpoint = format!("http://{}/v1", listener.local_addr().unwrap());
        let mut create = Call::new("createProvider");
        create.body = json!({"write_scope":{"scope":"user"},"enabled":true,
        "definition":{"name":"fixture","protocol":"openai_chat","base_url":endpoint,"model_profiles":[{
            "name":"model","context_window_tokens":32000,"max_output_tokens":4096,
            "vision":false,"tool_calling":true,"structured_output":false,"reasoning":true,
            "reasoning_effort":"high","reasoning_effort_levels":["low","high"]
        }]}});
        let key = RequestKey::new("POST", "/providers", "fixture", &create)?;
        let provider = providers::dispatch(&store, create, Some(key)).await?.body;
        Ok(Self {
            store,
            listener,
            provider,
            root,
        })
    }

    async fn enqueue(&self, key: &str) -> Result<()> {
        let mut start = Call::new("createSessionFromMessage");
        start.body = json!({"execution_mode":"trusted_local","permission_level":"workspace_readonly",
            "workspace_id":null,"model_ref":"fixture/model","harness_mode":"sim",
            "input":{"content_blocks":[{"type":"text","text":key}]}});
        let token = RequestKey::new("POST", "/sessions", key, &start)?;
        self.store
            .mutate(start, token, conversations::prepare, conversations::handle)
            .await?;
        Ok(())
    }

    async fn patch(&mut self, change: Value) -> Result<()> {
        let mut update = Call::new("patchProvider");
        update.path.insert(
            "provider_id".into(),
            self.provider["id"].as_str().unwrap().into(),
        );
        update.version = self.provider["version"].as_i64();
        update.body = change;
        self.provider = providers::dispatch(&self.store, update, None).await?.body;
        Ok(())
    }

    async fn adjust(&mut self) -> Result<()> {
        let mut definition = self.provider["definition"].clone();
        definition["model_profiles"][0]["reasoning_effort"] = json!("low");
        definition["model_profiles"][0]["max_output_tokens"] = json!(1024);
        self.patch(json!({"definition":definition})).await
    }

    async fn claim(&self) -> Result<Option<execution::Lease>> {
        let mut req = Call::new("claim");
        req.epoch = self.store.epoch().into();
        self.store
            .write(move |db| execution::claim(db, &req, "worker", Limits::new(4)))
            .await
    }

    async fn prepare(&self) -> Result<run::Prepared> {
        let lease = self
            .claim()
            .await?
            .ok_or_else(|| Error::invalid("Expected an admitted run."))?;
        self.prepare_lease(Arc::new(lease)).await
    }

    async fn prepare_lease(&self, lease: Arc<execution::Lease>) -> Result<run::Prepared> {
        let mut req = Call::new("worker");
        req.epoch = self.store.epoch().into();
        self.store
            .write(move |db| {
                let invocation = execution::begin_invocation(
                    db,
                    &req,
                    &lease,
                    &InvocationSpec::main("main", "fixture/model"),
                )?;
                let id = invocation.snapshot["id"].as_str().unwrap();
                let ready = run::prepare_run(db, &req, lease.clone(), id, "request")?;
                context::Capture::new(&ModelRequest::chat(vec![Message::user("Hello")]))?.record(
                    db,
                    &req,
                    &lease,
                    id,
                    ready.attempt_id(),
                    ready.model(),
                )?;
                Ok(ready)
            })
            .await
    }

    async fn generate(&self, ready: run::Prepared) -> (run::Pending, Value) {
        let request = ModelRequest::chat(vec![Message::user("Hello")]);
        let incoming = tokio::spawn(receive(self.listener.clone()));
        let pending = ready
            .generate(
                self.store.clone(),
                &request,
                &[],
                None,
                &Cancellation::new(),
            )
            .await;
        let sent = timeout(Duration::from_secs(3), incoming)
            .await
            .expect("expected a loopback request")
            .unwrap();
        (pending, sent)
    }

    async fn settle(&self, pending: run::Pending) -> Result<run::Reply> {
        let mut req = Call::new("settle");
        req.epoch = self.store.epoch().into();
        self.store.write(move |db| pending.settle(db, &req)).await
    }

    async fn close(self) -> Result<()> {
        Arc::into_inner(self.store).unwrap().shutdown().await
    }
}

async fn receive(listener: Arc<TcpListener>) -> Value {
    let (socket, _) = listener.accept().await.unwrap();
    let mut io = BufReader::new(socket);
    let mut size = 0;
    loop {
        let mut line = String::new();
        assert_ne!(io.read_line(&mut line).await.unwrap(), 0);
        if line == "\r\n" {
            break;
        }
        let header = line.to_ascii_lowercase();
        assert!(!header.starts_with("authorization:"));
        if let Some(value) = header.strip_prefix("content-length: ") {
            size = value.trim().parse().unwrap();
        }
    }
    assert!((1..16384).contains(&size));
    let mut data = vec![0; size];
    io.read_exact(&mut data).await.unwrap();
    let body = json!({"id":"reply","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"OK"}}],
        "usage":{"prompt_tokens":12,"completion_tokens":3,"total_tokens":15}}).to_string();
    let reply = format!(
        "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
        body.len()
    );
    io.get_mut().write_all(reply.as_bytes()).await.unwrap();
    serde_json::from_slice(&data).unwrap()
}

#[tokio::test]
async fn queued_and_new_runs_send_their_own_effort_and_output_limit() -> Result<()> {
    let mut fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    fixture.adjust().await?;
    let old = fixture.prepare().await?;
    assert_eq!(
        old.model().model().unwrap().reasoning_effort.as_deref(),
        Some("high")
    );
    let (pending, first) = fixture.generate(old).await;
    assert_eq!(first["reasoning_effort"], "high");
    assert_eq!(first["max_completion_tokens"], 4096);
    assert!(matches!(
        fixture.settle(pending).await?,
        run::Reply::Completed(_)
    ));
    fixture.enqueue("after").await?;
    let (pending, second) = fixture.generate(fixture.prepare().await?).await;
    assert_eq!(second["reasoning_effort"], "low");
    assert_eq!(second["max_completion_tokens"], 1024);
    assert!(matches!(
        fixture.settle(pending).await?,
        run::Reply::Completed(_)
    ));
    fixture.close().await
}

#[tokio::test]
async fn removing_only_a_profile_keeps_admitted_parameters_without_relisting_the_model()
-> Result<()> {
    let mut fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    let mut definition = fixture.provider["definition"].clone();
    definition["model_profiles"] = json!([]);
    fixture.patch(json!({"definition":definition})).await?;
    let (pending, first) = fixture.generate(fixture.prepare().await?).await;
    assert_eq!(first["reasoning_effort"], "high");
    assert!(matches!(
        fixture.settle(pending).await?,
        run::Reply::Completed(_)
    ));
    assert!(fixture.enqueue("after").await.is_err());
    fixture.close().await
}

#[tokio::test]
async fn a_profile_edit_after_dispatch_keeps_the_admitted_reply() -> Result<()> {
    let mut fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    let (pending, _) = fixture.generate(fixture.prepare().await?).await;
    fixture.adjust().await?;
    assert!(matches!(
        fixture.settle(pending).await?,
        run::Reply::Completed(_)
    ));
    fixture.close().await
}

#[tokio::test]
async fn direct_profile_edit_preserves_the_observed_context_and_stream_of_the_original_run()
-> Result<()> {
    let fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    let file = fixture.root.path().join("profile/config.yaml");
    let original = std::fs::read_to_string(&file).unwrap();
    let edited = original
        .replace("reasoning_effort: high", "reasoning_effort: low")
        .replace(
            r#""reasoning_effort": "high""#,
            r#""reasoning_effort": "low""#,
        );
    assert_ne!(edited, original);
    std::fs::write(&file, edited).unwrap();
    configuration::refresh(&fixture.store, None).await?;
    let lease = Arc::new(fixture.claim().await?.unwrap());
    let ready = fixture.prepare_lease(lease.clone()).await?;
    let preview = ready.stream_preview();
    let attempt_id = ready.attempt_id().to_owned();
    let (pending, sent) = fixture.generate(ready).await;
    assert_eq!(sent["reasoning_effort"], "high");
    let mut req = Call::new("preview");
    req.epoch = fixture.store.epoch().into();
    fixture
        .store
        .write(move |db| {
            preview.append(
                db,
                &req,
                &[execution::Delta {
                    attempt_id: attempt_id.clone(),
                    event_key: "first".into(),
                    block_id: "body".into(),
                    kind: "text".into(),
                    text: "OK".into(),
                }],
            )?;
            execution::finish_message(db, &req, &lease, &attempt_id, "completed")?;
            let mut get = Call::new("getSessionContext");
            get.path
                .insert("session_id".into(), lease.session_id.clone());
            let observed = context::handle(db, &get)?.body;
            assert_eq!(observed["reasoning_effort"], "high");
            let current = providers::load_binding(db, None, "fixture/model")?;
            assert_eq!(
                current.model().unwrap().reasoning_effort.as_deref(),
                Some("low")
            );
            Ok(())
        })
        .await?;
    assert!(matches!(
        fixture.settle(pending).await?,
        run::Reply::Completed(_)
    ));
    fixture.close().await
}

#[tokio::test]
async fn the_run_exception_does_not_authorize_an_independent_use_of_a_stale_binding() -> Result<()>
{
    let mut fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    let ready = fixture.prepare().await?;
    let original = ready.model().clone();
    fixture.adjust().await?;
    let denied = fixture
        .store
        .read(move |db| providers::verify_access(db, &original, None, Purpose::Inference, 0))
        .await
        .unwrap_err();
    assert_eq!(denied.status, 409);
    let (pending, sent) = fixture.generate(ready).await;
    assert_eq!(sent["reasoning_effort"], "high");
    assert!(matches!(
        fixture.settle(pending).await?,
        run::Reply::Completed(_)
    ));
    fixture.close().await
}

#[tokio::test]
async fn disabling_before_delivery_still_revokes_the_response_after_a_profile_edit() -> Result<()> {
    let mut fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    fixture.adjust().await?;
    let (pending, _) = fixture.generate(fixture.prepare().await?).await;
    fixture.patch(json!({"enabled":false})).await?;
    let run::Reply::Failed { diagnostic, .. } = fixture.settle(pending).await? else {
        panic!("Disabled provider released an answer");
    };
    assert_eq!(diagnostic["code"], "permission_denied");
    fixture.close().await
}

#[tokio::test]
async fn reenabled_or_redirected_provider_cannot_revive_earlier_authority() -> Result<()> {
    for change in ["disabled", "endpoint", "fallback"] {
        let mut fixture = Fixture::open().await?;
        fixture.enqueue("before").await?;
        if change != "disabled" {
            let original = fixture.provider["definition"].clone();
            let mut changed = original.clone();
            if change == "endpoint" {
                changed["base_url"] = json!("http://127.0.0.1:1/v1");
            } else {
                let mut reserve = changed["model_profiles"][0].clone();
                reserve["name"] = json!("reserve");
                changed["model_profiles"]
                    .as_array_mut()
                    .unwrap()
                    .push(reserve);
                changed["fallback_model_refs"] = json!(["fixture/reserve"]);
            }
            fixture.patch(json!({"definition":changed})).await?;
            fixture.patch(json!({"definition":original})).await?;
        } else {
            fixture.patch(json!({"enabled":false})).await?;
            fixture.patch(json!({"enabled":true})).await?;
        }
        fixture.adjust().await?;
        assert!(fixture.claim().await?.is_none());
        fixture.close().await?;
    }
    Ok(())
}

#[tokio::test]
async fn deleted_and_recreated_source_cannot_supply_a_queued_request() -> Result<()> {
    let fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    let file = fixture.root.path().join("profile/config.yaml");
    let original = std::fs::read(&file).unwrap();
    std::fs::write(&file, "providers: {}\n").unwrap();
    configuration::refresh(&fixture.store, None).await?;
    std::fs::write(&file, original).unwrap();
    configuration::refresh(&fixture.store, None).await?;
    let fresh = fixture
        .store
        .read(|db| providers::load_binding(db, None, "fixture/model"))
        .await?;
    assert_eq!(fresh.source().id, fixture.provider["id"]);
    assert!(fresh.source().version > fixture.provider["version"].as_u64().unwrap());
    assert!(fixture.claim().await?.is_none());
    fixture.close().await
}

#[tokio::test]
async fn a_gap_in_retained_versions_cannot_certify_a_profile_only_edit() -> Result<()> {
    let mut fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    fixture.adjust().await?;
    let version = fixture.provider["version"].as_u64().unwrap();
    let mut definition = fixture.provider["definition"].clone();
    definition["model_profiles"][0]["max_output_tokens"] = json!(2048);
    fixture.patch(json!({"definition":definition})).await?;
    fixture
        .store
        .write(move |db| {
            assert_eq!(
                db.execute(
                    "DELETE FROM zeek_provider_versions WHERE version=?",
                    [version]
                )?,
                1
            );
            Ok(())
        })
        .await?;
    assert!(fixture.claim().await?.is_none());
    fixture.close().await
}

#[tokio::test]
async fn an_unidentified_provider_file_cannot_certify_its_profile_history() -> Result<()> {
    let mut fixture = Fixture::open().await?;
    fixture.enqueue("before").await?;
    fixture.adjust().await?;
    fixture.store.write(|db| {
        db.execute(
            "UPDATE zeek_providers SET root='',snapshot_json=json_set(snapshot_json,'$.source.path',null)",
            [],
        )?;
        db.execute(
            "UPDATE zeek_provider_versions SET snapshot_json=json_set(snapshot_json,'$.source.path',null)",
            [],
        )?;
        Ok(())
    }).await?;
    assert!(fixture.claim().await?.is_none());
    fixture.close().await
}
