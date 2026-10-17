use serde_json::{Value, json};
use std::{
    sync::{Arc, Mutex},
    time::Duration,
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};

pub async fn model_server(
    requests: Arc<Mutex<Vec<Value>>>,
) -> (String, tokio::task::JoinHandle<()>) {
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
                let title_request = request["messages"]
                    .to_string()
                    .contains("Generate a concise conversation title");
                let intent_request = request["response_format"].to_string().contains("IntentDecision");
                if request["stream"] == true {
                    let _=stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n").await;
                    let chunks = if title_request {
                        vec![r#"{"title":"Native session title"}"#]
                    } else if intent_request {
                        vec![r#"{"intent":"question","complexity":"simple","estimated_files":0,"needs_verification":false,"reason":"The fixture asks for a native channel response.","task_constraint":{"action":"keep","evidence":"","write_scope":null,"release_ids":[],"question":""}}"#]
                    } else {
                        vec![
                            "## Native channel\n\n",
                            "A real CoreService response.\n\n",
                            "```typescript\n",
                            "const verified = true;\n",
                            "```\n",
                        ]
                    };
                    for chunk in chunks {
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
                    let body=json!({"id":"chatcmpl-studio","object":"chat.completion","created":1789171200,"model":"studio-model","choices":[{"index":0,"message":{"role":"assistant","content":if title_request {r#"{"title":"Native session title"}"#} else {"Connected"}},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}).to_string();
                    let _=stream.write_all(format!("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",body.len()).as_bytes()).await;
                }
            });
        }
    });
    (endpoint, task)
}
