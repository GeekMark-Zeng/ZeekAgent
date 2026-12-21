//! A real loopback exchange, isolated synthetic credential and a late authorization change.
use serde_json::json;
use std::sync::Arc;
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};
use zeekagent_models::{Message, ModelRequest, client::Cancellation};
use zeekagent_storage::{
    Call, RequestKey, Result, Store, conversations,
    execution::{self, InvocationSpec, Limits},
    inference::run,
    providers,
};

const VARIABLE: &str = "ZEEKAGENT_LOOPBACK_TEST_CREDENTIAL";
const SECRET: &str = "local-synthetic-only";

#[test]
fn credential_revocation_discards_pending_output_without_losing_billed_usage() {
    // Never touch the parent process' environment or operating-system vault.
    if std::env::var(VARIABLE).as_deref() != Ok(SECRET) {
        let status = std::process::Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "credential_revocation_discards_pending_output_without_losing_billed_usage",
            ])
            .env(VARIABLE, SECRET)
            .status()
            .unwrap();
        assert!(status.success());
        return;
    }
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    runtime.block_on(async {
        tokio::time::timeout(std::time::Duration::from_secs(10), exercise())
            .await
            .unwrap()
            .unwrap()
    });
}

async fn serve(listener: TcpListener) {
    let (socket, _) = listener.accept().await.unwrap();
    let mut io = BufReader::new(socket);
    let mut authenticated = false;
    let mut size = 0;
    loop {
        let mut line = String::new();
        assert!(io.read_line(&mut line).await.unwrap() > 0);
        if line == "\r\n" {
            break;
        }
        let lower = line.to_ascii_lowercase();
        if let Some(value) = lower.strip_prefix("content-length: ") {
            size = value.trim().parse().unwrap();
        }
        if lower.trim() == format!("authorization: bearer {SECRET}") {
            authenticated = true;
        }
    }
    assert!(authenticated);
    assert!(size > 0 && size < 16384);
    io.read_exact(&mut vec![0; size]).await.unwrap();
    let body=json!({"id":"reply","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"Done"}}],
        "usage":{"prompt_tokens":12,"completion_tokens":3,"total_tokens":15}}).to_string();
    let reply = format!(
        "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
        body.len()
    );
    io.get_mut().write_all(reply.as_bytes()).await.unwrap();
}

async fn exercise() -> Result<()> {
    let dir = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(dir.path().join("profile")).await?);
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base_url = format!("http://{}/v1", listener.local_addr().unwrap());
    let upstream = tokio::spawn(serve(listener));
    let mut credential = Call::new("createCredential");
    credential.body = json!({"source":"env","env_var":VARIABLE,"kind":"provider_api_key","write_scope":{"scope":"user"}});
    let token = RequestKey::new("POST", "/credentials", "key", &credential)?;
    let secret = providers::dispatch(&store, credential, Some(token))
        .await?
        .body;
    let mut provider = Call::new("createProvider");
    provider.body = json!({"write_scope":{"scope":"user"},"enabled":true,
        "definition":{"name":"fixture","protocol":"openai_chat","base_url":base_url,"credential_ref":secret["id"],
            "model_profiles":[{"name":"model","vision":false,"tool_calling":true,"structured_output":false,
            "context_window_tokens":32000,"max_output_tokens":4096}]}});
    let key = RequestKey::new("POST", "/providers", "provider", &provider)?;
    providers::dispatch(&store, provider, Some(key)).await?;
    let mut start = Call::new("createSessionFromMessage");
    start.body = json!({"execution_mode":"trusted_local","permission_level":"workspace_readonly",
        "workspace_id":null,"model_ref":"fixture/model","input":{"content_blocks":[{"type":"text","text":"Hello"}]}});
    let key = RequestKey::new("POST", "/sessions", "start", &start)?;
    store
        .mutate(start, key, conversations::prepare, conversations::handle)
        .await?;
    let mut req = Call::new("claim");
    req.epoch = store.epoch().into();
    let ready = store
        .write(move |db| {
            let lease = execution::claim(db, &req, "worker", Limits::new(1))?.unwrap();
            let row = execution::begin_invocation(
                db,
                &req,
                &lease,
                &InvocationSpec::main("main", "fixture/model"),
            )?;
            run::prepare_run(
                db,
                &req,
                Arc::new(lease),
                row.snapshot["id"].as_str().unwrap(),
                "model/1",
            )
        })
        .await?;
    let request = ModelRequest::chat(vec![Message::user("Hello")]);
    let pending = ready
        .generate(store.clone(), &request, &[], None, &Cancellation::new())
        .await;
    upstream.await.unwrap();
    let mut revoke = Call::new("deleteCredential");
    revoke.version = secret["version"].as_i64();
    revoke.path.insert(
        "credential_id".into(),
        secret["id"].as_str().unwrap().into(),
    );
    providers::dispatch(&store, revoke, None).await?;
    let mut req = Call::new("settle");
    req.epoch = store.epoch().into();
    let result = store.write(move |db| pending.settle(db, &req)).await?;
    match result {
        run::Reply::Failed {
            diagnostic,
            uncertain,
        } => {
            assert!(!uncertain);
            assert_eq!(diagnostic["code"], "permission_denied");
        }
        run::Reply::Completed(_) => {
            panic!("A revoked credential still published a pending response")
        }
    }
    let count: i64 = store
        .read(|db| Ok(db.query_row("SELECT count(*) FROM zeek_usage_records", [], |r| r.get(0))?))
        .await?;
    assert_eq!(count, 1);
    Arc::into_inner(store).unwrap().shutdown().await
}
