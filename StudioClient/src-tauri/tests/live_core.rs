use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex},
    time::Duration,
};
use studio_client::transport::*;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};
use tokio_util::sync::CancellationToken;

struct CoreProcess(Child);
impl Drop for CoreProcess {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}
async fn call(
    client: &CoreClient,
    operation: &str,
    path: Vec<(&str, String)>,
    body: Option<Value>,
    version: Option<u64>,
) -> ServiceResponse {
    client
        .request(
            &ServiceRequest {
                request_id: uuid::Uuid::new_v4().to_string(),
                operation: operation.into(),
                path: path.into_iter().map(|(k, v)| (k.into(), v)).collect(),
                query: BTreeMap::new(),
                headers: version
                    .map(|v| BTreeMap::from([("If-Match".into(), format!("\"{v}\""))]))
                    .unwrap_or_default(),
                body,
            },
            &CancellationToken::new(),
        )
        .await
        .unwrap_or_else(|error| panic!("{operation}: {error:?}"))
}
async fn model_server(requests: Arc<Mutex<Vec<Value>>>) -> (String, tokio::task::JoinHandle<()>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let endpoint = format!("http://{}/v1", listener.local_addr().unwrap());
    let task = tokio::spawn(async move {
        loop {
            let Ok((mut stream, _)) = listener.accept().await else {
                break;
            };
            let requests = requests.clone();
            tokio::spawn(async move {
                let mut input = Vec::new();
                let mut length = None;
                loop {
                    let mut bytes = [0; 8192];
                    let Ok(count) = stream.read(&mut bytes).await else {
                        return;
                    };
                    if count == 0 {
                        return;
                    }
                    input.extend_from_slice(&bytes[..count]);
                    if let Some(end) = input.windows(4).position(|b| b == b"\r\n\r\n") {
                        let header = String::from_utf8_lossy(&input[..end]).to_lowercase();
                        length = Some((
                            end,
                            header
                                .lines()
                                .find_map(|line| {
                                    line.strip_prefix("content-length:")
                                        .and_then(|v| v.trim().parse::<usize>().ok())
                                })
                                .unwrap_or(0),
                        ));
                    }
                    if let Some((end, size)) = length {
                        if input.len() >= end + 4 + size {
                            break;
                        }
                    }
                }
                let (end, _) = length.unwrap();
                let request: Value =
                    serde_json::from_slice(&input[end + 4..]).unwrap_or(Value::Null);
                requests.lock().unwrap().push(request.clone());
                if request["stream"] == true {
                    let _=stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n").await;
                    for chunk in [
                        "## Native channel\n\n",
                        "A real CoreService response.\n\n",
                        "```typescript\n",
                        "const verified = true;\n",
                        "```\n",
                    ] {
                        let data=json!({"id":"chatcmpl-studio","object":"chat.completion.chunk","created":1789171200,"model":"studio-model","choices":[{"index":0,"delta":{"role":"assistant","content":chunk},"finish_reason":null}]}).to_string();
                        if stream
                            .write_all(format!("data: {data}\n\n").as_bytes())
                            .await
                            .is_err()
                        {
                            return;
                        }
                        tokio::time::sleep(Duration::from_millis(120)).await;
                    }
                    let end = json!({"id":"chatcmpl-studio","object":"chat.completion.chunk","created":1789171200,"model":"studio-model","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":50,"completion_tokens":25,"total_tokens":75}});
                    let _ = stream
                        .write_all(format!("data: {end}\n\ndata: [DONE]\n\n").as_bytes())
                        .await;
                } else {
                    let body=json!({"id":"chatcmpl-studio","object":"chat.completion","created":1789171200,"model":"studio-model","choices":[{"index":0,"message":{"role":"assistant","content":"Connected"},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}).to_string();
                    let _=stream.write_all(format!("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",body.len()).as_bytes()).await;
                }
            });
        }
    });
    (endpoint, task)
}

#[tokio::test]
#[ignore = "Starts an isolated installed CoreService and local model protocol fixture"]
async fn real_service_conversation_stream_and_versioned_resources() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
    let python = std::env::var_os("STUDIO_CORE_PYTHON")
        .map(PathBuf::from)
        .unwrap_or_else(|| root.join("CoreService/.venv/Scripts/python.exe"));
    assert!(
        python.is_file(),
        "Set STUDIO_CORE_PYTHON to the installed CoreService Python interpreter."
    );
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    drop(listener);
    let directory = tempfile::tempdir().unwrap();
    let mut command = Command::new(python);
    command
        .args([
            "-m",
            "zeekagent",
            "--host",
            "127.0.0.1",
            "--port",
            &port.to_string(),
            "--data-dir",
        ])
        .arg(directory.path())
        .env("STUDIO_TEST_KEY", "local-test-value")
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    let _process = CoreProcess(command.spawn().unwrap());
    let client = CoreClient::new(&format!("http://127.0.0.1:{port}")).unwrap();
    let health = ServiceRequest {
        request_id: uuid::Uuid::new_v4().to_string(),
        operation: "getHealth".into(),
        path: BTreeMap::new(),
        query: BTreeMap::new(),
        headers: BTreeMap::new(),
        body: None,
    };
    tokio::time::timeout(Duration::from_secs(45), async {
        loop {
            if client
                .request(&health, &CancellationToken::new())
                .await
                .is_ok()
            {
                break;
            }
            tokio::time::sleep(Duration::from_millis(250)).await;
        }
    })
    .await
    .expect("CoreService startup");
    let requests = Arc::new(Mutex::new(Vec::new()));
    let (model_url, model) = model_server(requests.clone()).await;
    let settings = call(&client, "getServiceSettings", vec![], None, None)
        .await
        .data;
    call(
        &client,
        "patchServiceSettings",
        vec![],
        Some(json!({"pipeline":{"enabled":false}})),
        settings["version"].as_u64(),
    )
    .await;
    let credential=call(&client,"createCredential",vec![],Some(json!({"source":"env","kind":"provider_api_key","env_var":"STUDIO_TEST_KEY","write_scope":{"scope":"user"}})),None).await.data;
    let provider=call(&client,"createProvider",vec![],Some(json!({"definition":{"name":"Studio protocol test","protocol":"openai_chat","base_url":model_url,"credential_ref":credential["id"],"model_profiles":[{"name":"studio-model","context_window_tokens":32768,"max_output_tokens":2048,"vision":false,"tool_calling":true,"structured_output":false,"reasoning":true,"reasoning_effort":"high","reasoning_effort_levels":["low","high"]}]},"write_scope":{"scope":"user"},"enabled":true})),None).await.data;
    let model_ref = format!("{}/studio-model", provider["id"].as_str().unwrap());
    let skills = call(&client, "listSkills", vec![], None, None).await.data;
    let skill = skills["items"]
        .as_array()
        .unwrap()
        .iter()
        .find(|item| item["definition"]["name"] == "zeek-debugging")
        .unwrap();
    assert_eq!(skill["source"]["scope"], "builtin");
    assert_eq!(skill["source"]["writable"], false);
    let disabled = call(
        &client,
        "patchSkill",
        vec![("skill_id", skill["id"].as_str().unwrap().into())],
        Some(json!({"enabled": false})),
        skill["version"].as_u64(),
    )
    .await
    .data;
    assert_eq!(disabled["enabled"], false);
    assert_eq!(disabled["definition"], skill["definition"]);
    call(
        &client,
        "patchSkill",
        vec![("skill_id", skill["id"].as_str().unwrap().into())],
        Some(json!({"enabled": true})),
        disabled["version"].as_u64(),
    )
    .await;
    let project = directory.path().join("project");
    std::fs::create_dir(&project).unwrap();
    let manifest = br#"{"name":"studio-context-test","scripts":{"test":"echo verification"}}"#;
    std::fs::write(project.join("package.json"), manifest).unwrap();
    let workspace = call(
        &client,
        "createWorkspace",
        vec![],
        Some(json!({"root_path": project, "name": "Context verification"})),
        None,
    )
    .await
    .data;
    let session=call(&client,"createSession",vec![],Some(json!({"workspace_id":workspace["id"],"execution_mode":"trusted_local","mode":"build","model_ref":model_ref,"title":"Studio native integration"})),None).await.data;
    let session_id = session["id"].as_str().unwrap().to_owned();
    let changed = call(
        &client,
        "patchSession",
        vec![("session_id", session_id.clone())],
        Some(json!({"title":"Verified native transport"})),
        session["version"].as_u64(),
    )
    .await;
    assert_eq!(changed.data["title"], "Verified native transport");
    let accepted=call(&client,"createTurn",vec![("session_id",session_id.clone())],Some(json!({"input":{"content_blocks":[{"type":"text","text":"Return Markdown and a TypeScript example."}]},"busy_action":"reject"})),None).await.data;
    let run_id = accepted["run_id"].as_str().unwrap().to_owned();
    let events = Arc::new(Mutex::new(Vec::new()));
    let observed = events.clone();
    let token = CancellationToken::new();
    let stop = token.clone();
    tokio::time::timeout(Duration::from_secs(45),client.subscribe(Subscription{subscription_id:"live".into(),session_id:None,run_id:Some(run_id.clone()),after:None},token,Arc::new(move|event|{
        if matches!(&event,BridgeEvent::StreamEvent{event,..}if event["type"]=="run.finished"){stop.cancel();}observed.lock().unwrap().push(event);true
    }))).await.expect("Run should finish");
    let run = call(
        &client,
        "getRun",
        vec![("run_id", run_id.clone())],
        None,
        None,
    )
    .await
    .data;
    assert_eq!(run["status"], "succeeded", "{run}");
    let deltas=events.lock().unwrap().iter().filter(|event|matches!(event,BridgeEvent::StreamEvent{event,..}if event["type"]=="message.delta")).count();
    assert!(
        deltas >= 2,
        "Expected native streaming deltas, received {deltas}"
    );
    let snapshot = call(
        &client,
        "getRunSnapshot",
        vec![("run_id", run_id)],
        None,
        None,
    )
    .await
    .data;
    let messages = snapshot["messages"].as_array().unwrap();
    let answer = messages.iter().find(|m| m["role"] == "assistant").unwrap();
    assert_eq!(answer["status"], "completed");
    assert!(answer["content_blocks"].to_string().contains("typescript"));
    assert!(
        snapshot["snapshot_cursor"]
            .as_str()
            .is_some_and(|s| !s.is_empty())
    );
    let context = call(
        &client,
        "getSessionContext",
        vec![("session_id", session_id)],
        None,
        None,
    )
    .await
    .data;
    assert!(context["message_ids"].is_array());
    assert_eq!(context["context_window_tokens"], 32768);
    assert_eq!(context["max_output_tokens"], 2048);
    assert_eq!(context["max_input_tokens"], 30720);
    assert_eq!(context["reasoning_effort"], "high");
    let diagnostics = context["diagnostics"].as_array().unwrap();
    let estimate = &diagnostics
        .iter()
        .find(|item| item["code"] == "context_token_estimate")
        .unwrap()["details"];
    assert_eq!(
        estimate["message_tokens"].as_u64().unwrap(),
        estimate["system_tokens"].as_u64().unwrap()
            + estimate["conversation_tokens"].as_u64().unwrap()
    );
    assert_eq!(estimate["tools_parameter_present"], true);
    assert!(
        estimate["tool_names"]
            .as_array()
            .unwrap()
            .iter()
            .any(|name| name == "read_file")
    );
    let brief = &diagnostics
        .iter()
        .find(|item| item["code"] == "project_brief")
        .expect("The actual input should include authorized project facts")["details"];
    assert!(
        brief["block_digest"]
            .as_str()
            .unwrap()
            .starts_with("sha256:")
    );
    assert_eq!(brief["snapshot"]["execution_mode"], "trusted_local");
    assert_eq!(brief["snapshot"]["shell_availability_probed"], false);
    let captured = brief["snapshot"]["manifests"]
        .as_array()
        .unwrap()
        .iter()
        .find(|item| item["path"] == "package.json")
        .unwrap();
    assert_eq!(captured["declared_name"], "studio-context-test");
    assert!(captured["digest"].as_str().unwrap().starts_with("sha256:"));
    assert!(requests.lock().unwrap().iter().any(|request| {
        request["messages"]
            .to_string()
            .contains("studio-context-test")
    }));
    assert!(
        provider["definition"]["model_profiles"][0]
            .get("max_input_tokens")
            .is_none()
    );
    assert!(
        requests
            .lock()
            .unwrap()
            .iter()
            .any(|request| request["reasoning_effort"] == "high"
                && (request["max_completion_tokens"] == 2048 || request["max_tokens"] == 2048))
    );
    model.abort();
}
