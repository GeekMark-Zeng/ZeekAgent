//! A real HTTP request to an isolated model endpoint. The worker cannot see
//! another session or any turn after the selected message boundary.
use super::*;
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};
use zeekagent_models::client::Cancellation;
use zeekagent_storage::{inference, providers};

const VARIABLE: &str = "ZEEKAGENT_LOOPBACK_WORKFLOW_CREDENTIAL";
const TEST_TOKEN: &str = "synthetic-test-only";

#[derive(Clone, Copy, PartialEq)]
enum Case {
    Success,
    Code,
    Revoked,
}

fn verify_case(name: &str, case: Case) {
    if std::env::var(VARIABLE).as_deref() != Ok(TEST_TOKEN) {
        let status = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", &format!("draft::{name}")])
            .env(VARIABLE, TEST_TOKEN)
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
        tokio::time::timeout(std::time::Duration::from_secs(10), exercise(case))
            .await
            .unwrap()
            .unwrap()
    })
}
#[test]
fn frozen_conversation_produces_a_draft_without_publishing_or_execution() {
    verify_case(
        "frozen_conversation_produces_a_draft_without_publishing_or_execution",
        Case::Success,
    )
}
#[test]
fn generated_code_cannot_become_a_draft() {
    verify_case("generated_code_cannot_become_a_draft", Case::Code)
}
#[test]
fn a_revoked_session_prevents_the_worker_sending_the_frozen_prompt() {
    verify_case(
        "a_revoked_session_prevents_the_worker_sending_the_frozen_prompt",
        Case::Revoked,
    )
}

async fn serve(listener: TcpListener, case: Case) {
    let (socket, _) = listener.accept().await.unwrap();
    let mut channel = BufReader::new(socket);
    let mut size = 0;
    let mut authenticated = false;
    loop {
        let mut line = String::new();
        assert!(channel.read_line(&mut line).await.unwrap() > 0);
        if line == "\r\n" {
            break;
        }
        let header = line.to_ascii_lowercase();
        if let Some(value) = header.strip_prefix("content-length: ") {
            size = value.trim().parse::<usize>().unwrap()
        }
        if header.trim() == format!("authorization: bearer {TEST_TOKEN}") {
            authenticated = true
        }
    }
    assert!(authenticated && size > 0 && size < 1024 * 1024);
    let mut bytes = vec![0; size];
    channel.read_exact(&mut bytes).await.unwrap();
    let request: Value = serde_json::from_slice(&bytes).unwrap();
    assert!(!request.to_string().contains("Never part of this draft."));
    assert!(request.get("tools").is_none());
    let prompt = request["messages"].as_array().unwrap().last().unwrap()["content"]
        .as_str()
        .unwrap();
    let frozen: Value =
        serde_json::from_str(prompt.split_once("Frozen conversation data:\n").unwrap().1).unwrap();
    assert_eq!(frozen.as_array().unwrap().len(), 1);
    assert_eq!(frozen[0]["content"][0]["text"], "Draft approval.");
    let mut doc = document();
    if case == Case::Code {
        doc["nodes"]["approve"] = json!({"type":"code","code":"forbidden","language":"python"})
    }
    let answer = json!({"yaml":doc.to_string()}).to_string();
    let body=json!({"id":"draft","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":answer}}],
       "usage":{"prompt_tokens":17,"completion_tokens":5,"total_tokens":22}}).to_string();
    let response = format!(
        "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
        body.len()
    );
    channel
        .get_mut()
        .write_all(response.as_bytes())
        .await
        .unwrap();
}

pub(super) async fn configure(store: &Store, base_url: String) -> Result<()> {
    let mut credential = call(store, "createCredential");
    credential.body = json!({"source":"env","env_var":VARIABLE,"kind":"provider_api_key","write_scope":{"scope":"user"}});
    let key = RequestKey::new("POST", "createCredential", "token", &credential)?;
    let secret = providers::dispatch(store, credential, Some(key))
        .await?
        .body;
    let mut create = call(store, "createProvider");
    create.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{
       "name":"fixture","protocol":"openai_chat","base_url":base_url,"credential_ref":secret["id"],
       "model_profiles":[{"name":"draft","vision":false,"tool_calling":true,
           "structured_output":false,"context_window_tokens":64000,"max_output_tokens":4096}]}
    });
    let key = RequestKey::new("POST", "createProvider", "add", &create)?;
    providers::dispatch(store, create, Some(key)).await?;
    Ok(())
}

async fn selected(store: &Store) -> Result<String> {
    let req = call(store, "seed");
    store.write(move|db|{
        db.execute("INSERT INTO zeek_sessions(id,version,created_at,updated_at,title,permission_level,execution_mode,model_ref)
            VALUES(?1,1,?2,?2,'Workflow','workspace_readonly','trusted_local','fixture/draft')",[SESSION,&req.now])?;
        let item=conversations::append_message(db,&req,conversations::NewMessage{
           session_id:SESSION,turn_id:None,invocation_id:None,attempt_id:None,role:"user",agent_name:None,
           status:"completed",source_ids:vec![],blocks:vec![json!({"type":"text","text":"Draft approval."})]
        })?;
        Ok(item["id"].as_str().unwrap().to_owned())
    }).await
}

fn draft_request(boundary: &str) -> Call {
    request(
        "convertWorkflow",
        None,
        json!({"source":"conversation","target":"graph",
       "through_message_id":boundary,"session_id":SESSION}),
    )
}
async fn exercise(case: Case) -> Result<()> {
    let dir = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(dir.path().join("profile")).await?);
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    configure(
        &store,
        format!("http://{}/v1", listener.local_addr().unwrap()),
    )
    .await?;
    let boundary = selected(&store).await?;
    let first = apply(&store, draft_request(&boundary), "convert").await?;
    assert_eq!(first.status, 202);
    let req = call(&store, "newMessage");
    let job = store
        .write(move |db| {
            conversations::append_message(
                db,
                &req,
                conversations::NewMessage {
                    session_id: SESSION,
                    turn_id: None,
                    invocation_id: None,
                    attempt_id: None,
                    role: "user",
                    agent_name: None,
                    status: "completed",
                    source_ids: vec![],
                    blocks: vec![json!({"type":"text","text":"Never part of this draft."})],
                },
            )?;
            let job = execution::claim_job(db, &req, "draft", &["workflow_conversion"])?.unwrap();
            if case == Case::Revoked {
                db.execute(
                    "UPDATE zeek_sessions SET permission_revision=permission_revision+1 WHERE id=?",
                    [SESSION],
                )?;
            }
            Ok(job)
        })
        .await?;
    assert_eq!(first.body["job_id"], job.job_id);
    let local = (case != Case::Revoked).then(|| tokio::spawn(serve(listener, case)));
    let result = inference::execute_job(store.clone(), job, Cancellation::new()).await?;
    match case {
        Case::Success => {
            assert_eq!(result["status"], "succeeded", "{}", result["diagnostics"]);
            assert_eq!(result["result"]["draft"]["requires_confirmation"], true);
            assert_eq!(result["result"]["draft"]["document"]["id"], "approval");
            assert_eq!(result["result"]["usage"]["total_tokens"], 22);
        }
        Case::Code => {
            assert_eq!(result["status"], "failed");
            assert_eq!(result["diagnostics"][0]["code"], "node_type_not_supported");
        }
        Case::Revoked => assert_eq!(result["status"], "failed"),
    }
    if let Some(local) = local {
        local.await.unwrap()
    }
    assert_eq!(
        first,
        apply(&store, draft_request(&boundary), "convert").await?
    );
    let (requests,published,executions)=store.read(|db|Ok(db.query_row(
      "SELECT (SELECT count(*) FROM zeek_model_requests),(SELECT count(*) FROM zeek_workflows),
          (SELECT count(*) FROM zeek_runs)",[],|r|Ok((r.get::<_,u64>(0)?,r.get::<_,u64>(1)?,r.get::<_,u64>(2)?)))?)).await?;
    assert_eq!(
        (requests, published, executions),
        (u64::from(case != Case::Revoked), 0, 0)
    );
    Arc::into_inner(store).unwrap().shutdown().await
}

#[tokio::test]
async fn an_unknown_message_never_queues_draft_generation() {
    fixture(async |store| {
        configure(store, "http://127.0.0.1:1/v1".into()).await?;
        selected(store).await?;
        assert_eq!(
            apply(store, draft_request("missing"), "attempt")
                .await
                .unwrap_err()
                .status,
            404
        );
        let queued = store
            .read(|db| Ok(db.prepare_cached("SELECT 1 FROM zeek_jobs")?.exists([])?))
            .await?;
        assert!(!queued);
        Ok(())
    })
    .await
}
