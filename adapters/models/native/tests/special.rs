//! Real HTTP at loopback only. The mock server does not select the endpoint or parse client secrets.
mod support;

use serde_json::{Value, json};
use std::sync::Mutex;
use std::time::Duration;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
    time::timeout,
};
use zeekagent_models::client::{
    Access, Authority, Cancellation, Client, ClientOptions, Denied, Exchange, Invocation, Material,
    Outcome, RequestError,
};
use zeekagent_models::{
    Completion, Message, ModelRequest, Parameter, Protocol, ToolDefinition, Usage,
};

struct Gate(Mutex<Vec<u32>>);
impl Authority for Gate {
    async fn resolve(&self, a: &Access<'_>) -> Result<Material, Denied> {
        assert_eq!(a.endpoint.host_str(), Some("127.0.0.1"));
        assert!(a.proxy.is_none());
        if a.credential_ref != Some("credential_fixture") {
            return Err(Denied::Scope);
        }
        Ok(Material::credential("local-test-only".into(), 3))
    }
    async fn admit(&self, a: &Access<'_>, rev: u64) -> Result<(), Denied> {
        assert_eq!(rev, 3);
        let mut used = self.0.lock().unwrap();
        if used.contains(&a.ordinal) {
            return Err(Denied::Duplicate);
        }
        used.push(a.ordinal);
        Ok(())
    }
}

type Record = (String, Value);

async fn execute(
    protocol: Protocol,
    id: &str,
    replies: Vec<Value>,
    input: ModelRequest,
) -> (Result<Exchange, RequestError>, Vec<Record>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = listener.local_addr().unwrap();
    let cancel = Cancellation::new();
    let stop = cancel.clone();
    let server = tokio::spawn(async move {
        let mut calls = Vec::new();
        for value in replies {
            let (mut socket, _) = listener.accept().await.unwrap();
            let mut bytes = Vec::new();
            while !bytes.ends_with(b"\r\n\r\n") {
                assert!(bytes.len() < 16384);
                bytes.push(socket.read_u8().await.unwrap());
            }
            let header = String::from_utf8(bytes).unwrap();
            let lower = header.to_ascii_lowercase();
            assert!(lower.contains("authorization: bearer local-test-only\r\n"));
            let line = header.lines().next().unwrap().replace(" HTTP/1.1", "");
            let len = lower
                .lines()
                .find_map(|s| s.strip_prefix("content-length: "))
                .unwrap_or("0")
                .parse::<usize>()
                .unwrap();
            let mut data = vec![0; len];
            socket.read_exact(&mut data).await.unwrap();
            calls.push((
                line,
                if len > 0 {
                    serde_json::from_slice(&data).unwrap()
                } else {
                    Value::Null
                },
            ));
            if value.is_null() {
                stop.cancel();
                continue;
            }
            let content = value.to_string();
            let frame = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{content}",
                content.len()
            );
            socket.write_all(frame.as_bytes()).await.unwrap();
        }
        calls
    });
    let mut config = support::config(protocol, Some(id), &format!("http://{address}/v1"));
    if protocol == Protocol::RunpodJobs {
        config["model_profiles"][0]["name"] = json!("model-1");
    }
    config["credential_ref"] = json!("credential_fixture");
    let binding = if protocol == Protocol::RunpodJobs {
        zeekagent_models::Binding::freeze(
            zeekagent_models::ProviderDefinition::parse(&config).unwrap(),
            zeekagent_models::ProviderSource {
                id: "example".into(),
                version: 3,
                workspace_id: None,
            },
            Some("model-1"),
        )
        .unwrap()
    } else {
        support::binding(&config)
    };
    let client = Client::open(
        binding,
        Gate(Mutex::new(Vec::new())),
        ClientOptions::default(),
    )
    .unwrap();
    let invocation = Invocation {
        session_id: Some("session_local".into()),
        workspace_id: None,
        operation_id: "op_controlled".into(),
        generation: 1,
    };
    let result = timeout(
        Duration::from_secs(6),
        client.generate(&invocation, &input, &[], None, &cancel),
    )
    .await
    .unwrap();
    let captured = timeout(Duration::from_secs(2), server)
        .await
        .unwrap()
        .unwrap();
    (result, captured)
}
fn prompt() -> ModelRequest {
    ModelRequest::chat(vec![Message::user("Describe")])
}

#[tokio::test]
async fn context_preserves_system_order_and_unknown_usage() {
    let messages = vec![
        Message::System("One".into()),
        Message::user("Q"),
        Message::Assistant {
            text: "A".into(),
            calls: vec![],
        },
        Message::System("Two".into()),
        Message::user("Next"),
    ];
    let (result, calls) = execute(
        Protocol::ContextualGenerate,
        "chatcontextual",
        vec![json!({"response":"OK"})],
        ModelRequest::chat(messages),
    )
    .await;
    let answer = result.unwrap();
    assert_eq!(answer.response.usage, Usage::default());
    assert_eq!(answer.response.text, "OK");
    assert_eq!(calls[0].0, "POST /v1/generate");
    let body = &calls[0].1;
    assert_eq!(body["system_prompt"], "One\n\nTwo");
    assert_eq!(
        body["messages"],
        json!([{"role":"user","content":"Q"},{"role":"assistant","content":"A"},
        {"role":"user","content":"Next"}])
    );
    assert_eq!(body["max_new_tokens"], 128000);
    assert!(!body.as_object().unwrap().contains_key("stream"));
}
fn with_tool() -> ModelRequest {
    let mut input = prompt();
    input.tools.push(ToolDefinition {
        name: "double".into(),
        description: "Double".into(),
        parameters: json!({"type":"object"}).as_object().unwrap().clone(),
        strict: Parameter::Omitted,
    });
    input
}
fn proposal() -> Value {
    json!({"id":"call_1","type":"function","function":{"name":"double","arguments":"{\"n\":3}"}})
}

#[tokio::test]
async fn extension_tools_are_checked_before_exposure() {
    let (result, _) = execute(
        Protocol::ContextualGenerate,
        "chatcontextual",
        vec![json!({"response":"","tool_calls":[proposal()]})],
        with_tool(),
    )
    .await;
    assert_eq!(result.unwrap().response.tool_calls()[0].arguments["n"], 3);
}
#[tokio::test]
async fn unoffered_tool_on_special_provider_is_denied() {
    let (result, _) = execute(
        Protocol::ContextualGenerate,
        "chatcontextual",
        vec![json!({"response":"","tool_calls":[proposal()]})],
        prompt(),
    )
    .await;
    assert!(matches!(
        result.unwrap().response.completion,
        Completion::Failed { .. }
    ));
}
#[tokio::test]
async fn truncation_on_custom_provider_never_issues_tools() {
    let (result, _) = execute(
        Protocol::ContextualGenerate,
        "chatcontextual",
        vec![json!({"response":"","finish_reason":"length","tool_calls":[proposal()]})],
        with_tool(),
    )
    .await;
    assert!(matches!(
        result.unwrap().response.completion,
        Completion::Incomplete { .. }
    ));
}
fn sql() -> Value {
    json!({"status":"OK","data":{"status":"OK","data":{"id":"sql-assist",
    "choices":[{"message":{"role":"assistant","content":"SELECT 1"},"finish_reason":"stop"}],
    "usage":{"prompt_tokens":2,"completion_tokens":1,"total_tokens":3}}}})
}
#[tokio::test]
async fn sql_generation_returns_text_without_execution() {
    let (result, calls) =
        execute(Protocol::KineticaSql, "chatkinetica", vec![sql()], prompt()).await;
    let answer = result.unwrap();
    assert_eq!(calls[0].0, "POST /v1/chat/completions");
    assert_eq!(answer.response.text, "SELECT 1");
    assert_eq!(answer.response.usage.total_tokens, Some(3));
    assert!(answer.response.tool_calls().is_empty());
}
#[tokio::test]
async fn sql_requires_both_success_envelopes() {
    let mut broken = sql();
    broken["data"]["status"] = json!("FAILED");
    let (result, _) = execute(
        Protocol::KineticaSql,
        "chatkinetica",
        vec![broken],
        prompt(),
    )
    .await;
    assert_eq!(result.err().unwrap().outcome, Outcome::Received);
}

fn waiting() -> Value {
    json!({"status":"IN_QUEUE","id":"job-1"})
}
fn cancelled() -> Value {
    json!({"status":"CANCELLED","id":"job-1"})
}
#[tokio::test]
async fn job_polls_the_submitted_identity_without_resending() {
    let done = json!({"id":"job-1","status":"COMPLETED","output":{"text":"Answer","usage":{"total_tokens":6}}});
    let (result, calls) = execute(
        Protocol::RunpodJobs,
        "chatrunpod",
        vec![waiting(), done],
        prompt(),
    )
    .await;
    let answer = result.unwrap();
    assert_eq!(calls[0].0, "POST /v1/model-1/run");
    assert_eq!(calls[0].1["input"]["prompt"], "User: Describe");
    assert_eq!(calls[0].1["input"]["max_tokens"], 128000);
    assert_eq!(calls[0].1["policy"]["executionTimeout"], 120000);
    assert_eq!(calls[1].0, "GET /v1/model-1/status/job-1");
    assert_eq!(answer.response.text, "Answer");
    assert_eq!(answer.response.usage.total_tokens, Some(6));
    // The completed response arrived on the first poll, not on submission.
    assert_eq!(answer.receipt.ordinal, 256);
}
#[tokio::test]
async fn substituted_job_is_never_followed() {
    let wrong = json!({"id":"other","status":"COMPLETED","output":"unrelated"});
    let (result, calls) = execute(
        Protocol::RunpodJobs,
        "chatrunpod",
        vec![waiting(), wrong, cancelled()],
        prompt(),
    )
    .await;
    assert!(result.is_err());
    assert_eq!(calls[2].0, "POST /v1/model-1/cancel/job-1");
}
#[tokio::test]
async fn cancelled_poll_only_stops_its_own_job() {
    let (result, calls) = execute(
        Protocol::RunpodJobs,
        "chatrunpod",
        vec![waiting(), Value::Null, cancelled()],
        prompt(),
    )
    .await;
    assert!(result.is_err());
    assert_eq!(calls[2].0, "POST /v1/model-1/cancel/job-1");
}
#[tokio::test]
async fn malformed_job_identifier_never_becomes_a_path() {
    let mut altered = waiting();
    altered["id"] = json!("../unrelated");
    let (result, _) = execute(Protocol::RunpodJobs, "chatrunpod", vec![altered], prompt()).await;
    assert_eq!(result.err().unwrap().outcome, Outcome::Unknown);
}
#[tokio::test]
async fn failed_jobs_cannot_return_partial_success_or_disclose_body() {
    let failure =
        json!({"id":"job","status":"FAILED","error":"internal-example","output":"partial"});
    let (result, _) = execute(Protocol::RunpodJobs, "chatrunpod", vec![failure], prompt()).await;
    let err = result.err().unwrap();
    assert!(!format!("{err:?}").contains("internal-example"));
    assert_eq!(err.outcome, Outcome::Received);
}

#[tokio::test]
async fn inconsistent_contextual_envelopes_do_not_publish_tool_calls() {
    for fields in [
        json!({"status":"failed"}),
        json!({"status":"incomplete"}),
        json!({"incomplete_details":{"reason":"length"}}),
        json!({"refusal":"denied"}),
    ] {
        let mut value = json!({"response":"","tool_calls":[proposal()]});
        value
            .as_object_mut()
            .unwrap()
            .extend(fields.as_object().unwrap().clone());
        let (result, _) = execute(
            Protocol::ContextualGenerate,
            "chatcontextual",
            vec![value],
            with_tool(),
        )
        .await;
        assert!(result.is_err() || result.unwrap().response.tool_calls().is_empty());
    }
}

#[tokio::test]
async fn inconsistent_job_envelopes_cannot_override_outer_truncation() {
    let job = json!({"id":"job","status":"COMPLETED","output":{"finish_reason":"length",
        "choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","tool_calls":[proposal()]}}]}});
    let (result, _) = execute(Protocol::RunpodJobs, "chatrunpod", vec![job], with_tool()).await;
    assert!(result.is_err() || result.unwrap().response.tool_calls().is_empty());
}

#[tokio::test]
async fn inconsistent_job_choice_identity_is_not_a_completion() {
    let job = json!({"id":"job","status":"COMPLETED","output":{"choices":[{"index":1,
        "message":{"role":"assistant","content":"unrelated"}}]}});
    let (result, _) = execute(Protocol::RunpodJobs, "chatrunpod", vec![job], prompt()).await;
    assert!(result.is_err());
}
