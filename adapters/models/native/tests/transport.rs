#[path = "transport/cloud.rs"]
mod cloud;
mod gateway;
#[path = "transport/inventory.rs"]
mod inventory;
#[path = "transport/router.rs"]
mod router;
#[path = "transport/routing.rs"]
mod routing;
mod support;

use std::time::Duration;

use gateway::*;
use serde_json::{Value, json};
use support::{binding, config};
use zeekagent_models::{
    Completion, ConfigError, Message, ModelEvent, ModelRequest, Protocol, ToolDefinition,
    client::{Cancellation, Client, ClientOptions, Denied, Failure, Outcome, Purpose},
};

fn client(config: &Value, gate: Gate) -> Client<Gate> {
    Client::open(
        binding(config),
        gate,
        ClientOptions {
            timeout: Duration::from_secs(3),
            approved_proxy: Some("http://127.0.0.1:1".into()),
            ..ClientOptions::default()
        },
    )
    .unwrap()
}

fn openai(url: &str) -> Value {
    let mut raw = config(Protocol::OpenaiChat, None, url);
    raw["credential_ref"] = json!("credential_test");
    raw
}

fn mistral_text() -> Vec<Value> {
    vec![
        json!({"id":"reply","choices":[{"index":0,"delta":{"role":"assistant","content":"Hello"},
            "finish_reason":null}]}),
        json!({"id":"reply","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}),
        json!({"id":"reply","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],
            "usage":{"prompt_tokens":4,"completion_tokens":1,"total_tokens":5}}),
    ]
}

async fn chat_stream_result(
    integration: Option<&str>,
    frames: Vec<Value>,
) -> Result<zeekagent_models::ModelResponse, Failure> {
    let stub = Stub::serve(vec![events(frames)]).await;
    let mut raw = config(Protocol::OpenaiChat, integration, &stub.url);
    raw["credential_ref"] = json!("credential_test");
    let result = client(&raw, Gate::default())
        .generate(
            &invocation("stream"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await;
    assert_eq!(stub.done().await.len(), 1);
    result.map(|out| out.response).map_err(|err| err.reason)
}

#[tokio::test]
async fn only_mistral_accepts_the_empty_stop_choice_on_the_usage_trailer() {
    let reply = chat_stream_result(Some("chatmistralai"), mistral_text())
        .await
        .unwrap();
    assert!(matches!(reply.completion, Completion::Completed { .. }));
    assert_eq!(reply.text, "Hello");
    assert_eq!(reply.usage.total_tokens, Some(5));
    assert!(reply.tool_calls().is_empty());
    assert!(matches!(
        chat_stream_result(None, mistral_text()).await,
        Err(Failure::Protocol(_))
    ));
}

#[tokio::test]
async fn mistral_usage_trailer_cannot_supply_new_output_or_change_termination() {
    let mut malformed = vec![];
    for (key, value) in [
        ("id", json!("another")),
        ("id", Value::Null),
        ("usage", Value::Null),
        (
            "usage",
            json!({"prompt_tokens":4,"completion_tokens":1,"total_tokens":7}),
        ),
    ] {
        let mut frames = mistral_text();
        frames[2][key] = value;
        malformed.push(frames);
    }
    for delta in [json!({"content":"extra"}), json!({"tool_calls":[]})] {
        let mut frames = mistral_text();
        frames[2]["choices"][0]["delta"] = delta;
        malformed.push(frames);
    }
    for reason in ["unknown", "length", "tool_calls"] {
        let mut frames = mistral_text();
        frames[1]["choices"][0]["finish_reason"] = json!(reason);
        malformed.push(frames);
    }
    let mut twice = mistral_text();
    twice.push(twice[2].clone());
    malformed.push(twice);
    for frames in malformed {
        assert!(matches!(
            chat_stream_result(Some("chatmistralai"), frames).await,
            Err(Failure::Protocol(_))
        ));
    }
}

#[tokio::test]
async fn thalam_preserves_its_adapter_header_without_sending_a_credential_in_the_body() {
    let stub = Stub::serve(vec![answer("OK")]).await;
    let mut raw = config(Protocol::OpenaiChat, Some("chatthalam"), &stub.url);
    raw["credential_ref"] = json!("credential_test");
    client(&raw, Gate::default())
        .generate(
            &invocation("thalam"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .unwrap();
    let wire = stub.done().await;
    assert!(
        wire[0]
            .header
            .contains("x-thalam-provider-sdk: langchain-thalam")
    );
    assert!(!wire[0].body.to_string().contains("synthetic"));
}

#[tokio::test]
async fn synthetic_call_ids_are_unique_across_recovered_generations() {
    let reply = || {
        events(vec![json!({"candidates":[{"content":{"parts":[
        {"functionCall":{"name":"inspect","args":{}}}
    ]},"finishReason":"STOP"}]})])
    };
    let stub = Stub::serve(vec![reply(), reply()]).await;
    let raw = config(
        Protocol::GoogleGenai,
        Some("chatgooglegenerativeai"),
        &stub.url,
    );
    let client = client(&raw, Gate::default());
    let mut request = chat();
    request.tools.push(ToolDefinition {
        name: "inspect".into(),
        description: "Look up".into(),
        parameters: json!({"type":"object","properties":{}})
            .as_object()
            .unwrap()
            .clone(),
        strict: Default::default(),
    });
    let cancel = Cancellation::new();
    let mut attempt = invocation("operation");
    let first = client
        .generate(&attempt, &request, &[], None, &cancel)
        .await
        .unwrap();
    attempt.generation += 1;
    let second = client
        .generate(&attempt, &request, &[], None, &cancel)
        .await
        .unwrap();
    assert_ne!(
        first.response.tool_calls()[0].call_id,
        second.response.tool_calls()[0].call_id
    );
    stub.done().await;
}

#[tokio::test]
async fn gemini_continuation_preserves_native_call_identity_and_bound_signature() {
    let stub=Stub::serve(vec![
        events(vec![json!({"candidates":[{"content":{"role":"model","parts":[
            {"thought":true,"text":"do not expose"},
            {"functionCall":{"id":"call_provider","name":"inspect","args":{"key":"a"}},"thoughtSignature":"opaque"}
        ]},"finishReason":"STOP"}]})]),
        events(vec![json!({"candidates":[{"content":{"role":"model","parts":[{"text":"Done"}]},"finishReason":"STOP"}]})]),
    ]).await;
    let mut raw = config(
        Protocol::GoogleGenai,
        Some("chatgooglegenerativeai"),
        &stub.url,
    );
    raw["credential_ref"] = json!("credential_test");
    let client = client(&raw, Gate::default());
    let mut request = chat();
    request.tools.push(ToolDefinition {
        name: "inspect".into(),
        description: "Look up".into(),
        parameters: json!({"type":"object","properties":{"key":{"type":"string"}}})
            .as_object()
            .unwrap()
            .clone(),
        strict: Default::default(),
    });
    let cancel = Cancellation::new();
    let first = client
        .generate(&invocation("initial"), &request, &[], None, &cancel)
        .await
        .unwrap();
    assert!(first.response.text.is_empty());
    let prior = first.continuation.as_ref().unwrap();
    let calls = first.response.tool_calls().to_vec();
    let next = ModelRequest::chat(vec![
        Message::user("Hello"),
        Message::Assistant {
            text: "".into(),
            calls,
        },
        Message::Tool {
            call_id: "call_provider".into(),
            content: vec!["ok".into()],
            failed: false,
        },
    ]);
    let mut other = invocation("next");
    other.session_id = Some("unrelated".into());
    let error = client
        .generate(&other, &next, &[prior], None, &cancel)
        .await
        .err()
        .unwrap();
    assert_eq!(error.reason, Failure::Config(ConfigError::Identity));
    let mut changed = next.clone();
    if let Message::Assistant { calls, .. } = &mut changed.messages[1] {
        calls[0].arguments.insert("key".into(), json!("b"));
    }
    let error = client
        .generate(&invocation("next"), &changed, &[prior], None, &cancel)
        .await
        .err()
        .unwrap();
    assert_eq!(error.reason, Failure::Config(ConfigError::Identity));
    let result = client
        .generate(&invocation("next"), &next, &[prior], None, &cancel)
        .await
        .unwrap();
    assert_eq!(result.response.text, "Done");
    let sent = stub.done().await;
    assert!(sent[0].header.contains("x-goog-api-key: synthetic"));
    let contents = &sent[1].body["contents"];
    assert_eq!(contents[1]["parts"][0]["thoughtSignature"], "opaque");
    assert_eq!(
        contents[1]["parts"][0]["functionCall"]["id"],
        "call_provider"
    );
    assert_eq!(
        contents[2]["parts"][0]["functionResponse"]["id"],
        "call_provider"
    );
}

#[tokio::test]
async fn opaque_continuation_is_bound_to_database_issuing_session_model_and_entire_call_batch() {
    use zeekagent_models::client::Continuation;
    let stub=Stub::serve(vec![
        events(vec![json!({"candidates":[{"content":{"role":"model","parts":[
            {"functionCall":{"id":"call_a","name":"inspect","args":{"key":"a"}},"thoughtSignature":"sensitive-token"},
            {"functionCall":{"id":"call_b","name":"inspect","args":{"key":"b"}}}
        ]},"finishReason":"STOP"}]})]),
        events(vec![json!({"candidates":[{"content":{"role":"model","parts":[{"text":"Done"}]},"finishReason":"STOP"}]})]),
    ]).await;
    let raw = config(
        Protocol::GoogleGenai,
        Some("chatgooglegenerativeai"),
        &stub.url,
    );
    let client = client(&raw, Gate::default());
    let mut request = chat();
    request.tools.push(ToolDefinition {
        name: "inspect".into(),
        description: "Look up".into(),
        parameters: json!({"type":"object","properties":{"key":{"type":"string"}}})
            .as_object()
            .unwrap()
            .clone(),
        strict: Default::default(),
    });
    let cancel = Cancellation::new();
    let issued = invocation("original");
    let response = client
        .generate(&issued, &request, &[], None, &cancel)
        .await
        .unwrap();
    let calls = response.response.tool_calls();
    let checkpoint = response.continuation.unwrap();
    let key = [17; 32];
    let current = client.binding();
    let data = checkpoint
        .seal_for_checkpoint(current, &issued, calls, &key)
        .unwrap();
    assert!(
        !data
            .windows(b"sensitive-token".len())
            .any(|part| part == b"sensitive-token")
    );
    assert_ne!(
        checkpoint
            .seal_for_checkpoint(current, &issued, calls, &key)
            .unwrap(),
        data
    );
    assert!(
        checkpoint
            .seal_for_checkpoint(current, &issued, &calls[..1], &key)
            .is_err()
    );
    let mut altered = issued.clone();
    altered.generation += 1;
    assert!(Continuation::unseal_from_checkpoint(current, &altered, calls, &key, &data).is_err());
    let mut other = issued.clone();
    other.session_id = Some("other".into());
    assert!(Continuation::unseal_from_checkpoint(current, &other, calls, &key, &data).is_err());
    assert!(
        Continuation::unseal_from_checkpoint(current, &issued, calls, &[19; 32], &data).is_err()
    );
    assert!(
        Continuation::unseal_from_checkpoint(current, &issued, calls, &key, &data[..31]).is_err()
    );
    let mut corrupt = data.clone();
    *corrupt.last_mut().unwrap() ^= 1;
    assert!(Continuation::unseal_from_checkpoint(current, &issued, calls, &key, &corrupt).is_err());
    let mut changed = raw.clone();
    changed["base_url"] = json!("http://127.0.0.1:1/alternate");
    assert!(
        Continuation::unseal_from_checkpoint(&binding(&changed), &issued, calls, &key, &data)
            .is_err()
    );
    let mut swapped = calls.to_vec();
    swapped.reverse();
    assert!(Continuation::unseal_from_checkpoint(current, &issued, &swapped, &key, &data).is_err());
    let mut changed = calls.to_vec();
    changed[1].arguments.insert("key".into(), json!("c"));
    assert!(Continuation::unseal_from_checkpoint(current, &issued, &changed, &key, &data).is_err());
    let restored =
        Continuation::unseal_from_checkpoint(current, &issued, calls, &key, &data).unwrap();
    let next = ModelRequest::chat(vec![
        Message::user("Hello"),
        Message::Assistant {
            text: "".into(),
            calls: calls.to_vec(),
        },
        Message::Tool {
            call_id: "call_a".into(),
            content: vec!["ok".into()],
            failed: false,
        },
        Message::Tool {
            call_id: "call_b".into(),
            content: vec!["done".into()],
            failed: false,
        },
    ]);
    let result = client
        .generate(&invocation("next"), &next, &[&restored], None, &cancel)
        .await
        .unwrap();
    assert_eq!(result.response.text, "Done");
    let sent = stub.done().await;
    assert_eq!(
        sent[1].body["contents"][1]["parts"][0]["thoughtSignature"],
        "sensitive-token"
    );
    assert!(sent[1].body["contents"][1]["parts"][1]["thoughtSignature"].is_null());
}

#[tokio::test]
async fn watsonx_iam_keeps_the_source_credential_out_of_model_requests_and_reuses_only_bound_tokens()
 {
    let issuer = Stub::serve(vec![document(
        json!({"access_token":"fresh","token_type":"Bearer","expires_in":300}),
    )])
    .await;
    let provider = Stub::serve(vec![answer("First"), answer("Second")]).await;
    let mut raw = config(Protocol::WatsonxChat, Some("chatwatsonx"), &provider.url);
    raw["credential_ref"] = json!("credential_test");
    raw["watsonx"] = json!({"project_id":"project","api_version":"2025-01-15","auth_mode":"iam_api_key",
        "iam_url":format!("{}/identity/token",issuer.url)});
    let gate = Gate::default();
    let client = client(&raw, gate.clone());
    for name in ["first", "second"] {
        let result = client
            .generate(&invocation(name), &chat(), &[], None, &Cancellation::new())
            .await
            .unwrap();
        assert_eq!(result.response.text.to_lowercase(), name);
    }
    let grants = issuer.done().await;
    assert!(grants[0].header.starts_with("post /identity/token "));
    assert!(
        grants[0]
            .body
            .as_str()
            .unwrap()
            .contains("apikey=synthetic")
    );
    assert_eq!(gate.seen.lock().unwrap().len(), 2);
    for request in provider.done().await {
        assert!(request.header.contains("authorization: bearer fresh"));
        assert!(!request.header.contains("synthetic"));
        assert!(!request.body.to_string().contains("synthetic"));
    }
}

#[tokio::test]
async fn databricks_machine_grant_uses_only_the_selected_workspace_origin() {
    let service = Stub::serve(vec![
        document(json!({"access_token":"bound","expires_in":300})),
        answer("ok"),
    ])
    .await;
    let mut raw = config(
        Protocol::OpenaiChat,
        Some("chatdatabricks"),
        &format!("{}/serving-endpoints", service.url),
    );
    raw["credential_ref"] = json!("credential_test");
    raw["cloud_identity"] = json!({"mode":"databricks_oauth","client_id":"service"});
    let client = client(&raw, Gate::default());
    client
        .generate(
            &invocation("test"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .unwrap();
    let requests = service.done().await;
    assert!(requests[0].header.starts_with("post /oidc/v1/token "));
    assert!(requests[0].header.contains("authorization: basic "));
    assert!(
        requests[0]
            .body
            .as_str()
            .unwrap()
            .contains("grant_type=client_credentials")
    );
    assert!(
        requests[1]
            .header
            .starts_with("post /serving-endpoints/chat/completions ")
    );
    assert!(requests[1].header.contains("authorization: bearer bound"));
}

#[tokio::test]
async fn invalid_iam_response_is_not_forwarded_or_reported_as_a_paid_request() {
    for response in [
        document(json!({"access_token":"fresh","expires_in":0})),
        document(json!({"access_token":"fresh","expires_in":300,"token_type":"not-bearer"})),
        document(json!({"access_token":"fresh","expires_in":300,"error":"invalid"})),
        response(
            "307 Temporary Redirect",
            "application/json",
            "Location: http://127.0.0.1:1/\r\n",
            b"{}",
        ),
    ] {
        let issuer = Stub::serve(vec![response]).await;
        let mut raw = config(
            Protocol::WatsonxChat,
            Some("chatwatsonx"),
            "http://127.0.0.1:1",
        );
        raw["credential_ref"] = json!("credential_test");
        raw["watsonx"] =
            json!({"space_id":"space","api_version":"2025-01-15","iam_url":issuer.url});
        let gate = Gate::default();
        let error = client(&raw, gate.clone())
            .generate(
                &invocation("test"),
                &chat(),
                &[],
                None,
                &Cancellation::new(),
            )
            .await
            .err()
            .unwrap();
        assert_eq!(error.outcome, Outcome::NotSent);
        assert_eq!(
            error.reason,
            Failure::Authority(Denied::IdentityUnavailable)
        );
        assert!(gate.seen.lock().unwrap().is_empty());
        issuer.done().await;
    }
}

#[tokio::test]
async fn scope_lost_at_admission_never_sends_credentials() {
    let mut gate = Gate::default();
    gate.reject_at = Some(0);
    let client = client(&openai("http://127.0.0.1:1/v1"), gate);
    let error = client
        .generate(
            &invocation("call"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .err()
        .unwrap();
    assert_eq!(error.outcome, Outcome::NotSent);
    assert_eq!(error.reason, Failure::Authority(Denied::Changed));
}

#[tokio::test]
async fn fragmented_live_response_delivers_preview_and_one_verified_receipt() {
    let stub=Stub::serve(vec![events(vec![
        json!({"id":"response","choices":[{"delta":{"role":"assistant","content":"Hello "}}]}),
        json!({"id":"response","choices":[{"delta":{"content":"world"},"finish_reason":"stop"}]}),
        json!({"id":"response","choices":[],"usage":{"prompt_tokens":17,"completion_tokens":2,"total_tokens":19,
                "prompt_tokens_details":{"cached_tokens":9}}}),
    ])]).await;
    let gate = Gate::default();
    let client = client(&openai(&format!("{}/v1", stub.url)), gate.clone());
    let (events, mut reader) = tokio::sync::mpsc::channel(8);
    let cancel = Cancellation::new();
    let exchange = client
        .generate(&invocation("call"), &chat(), &[], Some(&events), &cancel)
        .await
        .unwrap();
    assert_eq!(exchange.response.text, "Hello world");
    assert!(matches!(reader.recv().await,Some(ModelEvent::ResponseStarted{id}) if id=="response"));
    assert_eq!(exchange.response.usage.cache_read_tokens, Some(9));
    assert_eq!(
        exchange.receipt.provider_request_id.as_deref(),
        Some("request_test")
    );
    assert_eq!(exchange.receipt.purpose, Purpose::Inference);
    assert!(exchange.receipt.request_digest.starts_with("sha256:"));
    assert!(exchange.receipt.response_digest.starts_with("sha256:"));
    let sent = stub.done().await;
    assert!(sent[0].header.starts_with("post /v1/chat/completions "));
    assert!(sent[0].header.contains("authorization: bearer synthetic"));
    assert!(!sent[0].body.to_string().contains("synthetic"));
    let repeated = client
        .generate(&invocation("call"), &chat(), &[], None, &cancel)
        .await
        .err()
        .unwrap();
    assert_eq!(repeated.reason, Failure::Authority(Denied::Duplicate));
}

#[tokio::test]
async fn undeclared_tool_is_never_exposed_as_executable() {
    let doc = json!({"id":"response","choices":[{"message":{"role":"assistant","tool_calls":[
        {"id":"1","type":"function","function":{"name":"unknown","arguments":"{}"}}
    ]},"finish_reason":"tool_calls"}]});
    let stub = Stub::serve(vec![document(doc)]).await;
    let result = client(&openai(&stub.url), Gate::default())
        .generate(
            &invocation("call"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .unwrap();
    assert!(matches!(
        result.response.completion,
        Completion::Failed { .. }
    ));
    assert!(result.response.tool_calls().is_empty());
    stub.done().await;
}

#[tokio::test]
async fn schema_rejection_exposes_a_category_but_no_error_body() {
    let stub = Stub::serve(vec![response(
        "400 Bad Request",
        "application/json",
        "",
        br#"{"error":{"message":"private input","param":"text.format.schema","code":"invalid_json_schema"}}"#,
    )]).await;
    let error = client(&openai(&stub.url), Gate::default())
        .generate(
            &invocation("call"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .err()
        .unwrap();
    assert_eq!(error.outcome, Outcome::Rejected);
    assert_eq!(error.status, Some(400));
    assert!(!format!("{error:?}").contains("private input"));
    assert_eq!(error.reason, Failure::SchemaRejected);
    stub.done().await;
}

#[tokio::test]
async fn untrusted_parameter_names_do_not_enter_a_failure_record() {
    let stub = Stub::serve(vec![response(
        "422 Unprocessable Entity",
        "application/json",
        "",
        br#"{"error":{"param":"some private value","code":"private code","message":"another value"}}"#,
    )]).await;
    let error = client(&openai(&stub.url), Gate::default())
        .generate(
            &invocation("call"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .err()
        .unwrap();
    assert_eq!(error.reason, Failure::Http(422));
    assert_eq!(error.outcome, Outcome::Rejected);
    stub.done().await;
}

#[tokio::test]
async fn unsafe_redirect_cannot_resend_a_paid_request_or_echo_secrets() {
    let stub = Stub::serve(vec![response(
        "307 Temporary Redirect",
        "text/html",
        "Location: http://127.0.0.1:1/other\r\nx-request-id: bad id\r\n",
        b"synthetic",
    )])
    .await;
    let error = client(&openai(&stub.url), Gate::default())
        .generate(
            &invocation("call"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .err()
        .unwrap();
    assert_eq!(error.reason, Failure::Redirect);
    assert_eq!(error.outcome, Outcome::Unknown);
    assert!(error.provider_request_id.is_none());
    assert!(!format!("{error:?}").contains("synthetic"));
    stub.done().await;
}

#[tokio::test]
async fn pre_cancelled_attempt_never_resolves_or_admits() {
    let gate = Gate::default();
    let cancel = Cancellation::new();
    cancel.cancel();
    let result = client(&openai("http://127.0.0.1:1"), gate.clone())
        .generate(&invocation("call"), &chat(), &[], None, &cancel)
        .await
        .err()
        .unwrap();
    assert_eq!(result.outcome, Outcome::NotSent);
    assert!(gate.seen.lock().unwrap().is_empty());
}

#[tokio::test]
async fn cancelling_an_admitted_transaction_keeps_outcome_unknown() {
    let mut stub = Stub::serve(vec![vec![]]).await;
    let client = client(&openai(&stub.url), Gate::default());
    let cancel = Cancellation::new();
    let task = async {
        (&mut stub.connected).await.unwrap();
        cancel.cancel();
    };
    let action = async {
        client
            .generate(&invocation("call"), &chat(), &[], None, &cancel)
            .await
    };
    let (_, result) = tokio::join!(task, action);
    let error = result.err().unwrap();
    assert_eq!(error.outcome, Outcome::Unknown);
    assert_eq!(error.reason, Failure::Cancelled);
    stub.done().await;
}

#[tokio::test]
async fn a_missing_model_answer_fails_the_chat_probe() {
    let stub = Stub::serve(vec![answer("")]).await;
    let report = client(&openai(&stub.url), Gate::default())
        .test(&invocation("call"), false, &Cancellation::new())
        .await
        .unwrap();
    assert!(!report.valid);
    stub.done().await;
}

fn harmless() -> Vec<u8> {
    document(json!({
        "id":"tool","choices":[{"finish_reason":"tool_calls","message":{
            "role":"assistant","content":null,
            "tool_calls":[{"id":"wire_call","type":"function","function":{
                "name":"provider_capability_probe","arguments":"{}"
            }}]
        }}],"usage":{"prompt_tokens":6,"completion_tokens":2,"total_tokens":8}
    }))
}

#[tokio::test]
async fn explicit_probe_requires_harmless_tool_continuation_and_one_valid_schema_result() {
    let stub = Stub::serve(vec![
        answer("OK"),
        harmless(),
        answer("OK"),
        answer(r#"{"status":"ok"}"#),
    ])
    .await;
    let report = client(&openai(&stub.url), Gate::default())
        .test(&invocation("probe"), false, &Cancellation::new())
        .await
        .unwrap();
    assert!(report.valid);
    assert_eq!(report.diagnostics.len(), 3);
    assert_eq!(
        report
            .receipts
            .iter()
            .map(|r| r.ordinal)
            .collect::<Vec<_>>(),
        vec![0, 1, 2, 3]
    );
    assert_eq!(report.usage.total_tokens, Some(53));

    assert_eq!(report.usage.cache_read_tokens, None);
    let requests = stub.done().await;
    assert_eq!(
        requests[1].body["tools"][0]["function"]["name"],
        "provider_capability_probe"
    );
    assert_eq!(
        requests[2].body["messages"][1]["tool_calls"][0]["id"],
        "wire_call"
    );
    assert_eq!(requests[2].body["messages"][2]["tool_call_id"], "wire_call");
    assert_eq!(requests[3].body["response_format"]["type"], "json_schema");
}

#[tokio::test]
async fn synthetic_probe_text_cannot_stand_in_for_required_tool_execution() {
    let stub = Stub::serve(vec![answer("OK"), answer("provider_capability_probe({})")]).await;
    let report = client(&openai(&stub.url), Gate::default())
        .test(&invocation("probe"), false, &Cancellation::new())
        .await
        .unwrap();
    assert!(!report.valid);
    assert_eq!(report.receipts.len(), 2);
    assert_eq!(
        report.diagnostics.last().unwrap()["details"]["stage"],
        "tool_call"
    );
    stub.done().await;
}

#[tokio::test]
async fn a_later_malformed_probe_reply_does_not_discard_or_misbind_completed_receipts() {
    let stub = Stub::serve(vec![
        answer("OK"),
        response("200 OK", "application/json", "", b"{"),
    ])
    .await;
    let gate = Gate::default();
    let error = client(&openai(&stub.url), gate.clone())
        .test(&invocation("probe"), false, &Cancellation::new())
        .await
        .err()
        .unwrap();
    assert_eq!(error.outcome, Outcome::Received);
    stub.done().await;
    let seen = gate.seen.lock().unwrap();
    let receipts = gate.observed.lock().unwrap();
    assert_eq!(receipts.len(), 2);
    for (index, receipt) in receipts.iter().enumerate() {
        assert_eq!(receipt.operation_id, "probe");
        assert_eq!(receipt.ordinal, index as u32);
        assert_eq!(
            receipt.request_digest,
            format!(
                "sha256:{}",
                seen[index]
                    .3
                    .iter()
                    .map(|b| format!("{b:02x}"))
                    .collect::<String>()
            )
        );
    }
    assert_ne!(receipts[0].response_digest, receipts[1].response_digest);
}

#[tokio::test]
async fn even_a_text_only_profile_rejects_ambiguous_json_probe_results() {
    let stub = Stub::serve(vec![
        answer("OK"),
        answer(r#"{"status":"wrong","status":"ok"}"#),
    ])
    .await;
    let mut raw = openai(&stub.url);
    raw["model_profiles"][0]["tool_calling"] = json!(false);
    raw["model_profiles"][0]["structured_output"] = json!(false);
    let report = client(&raw, Gate::default())
        .test(&invocation("probe"), false, &Cancellation::new())
        .await
        .unwrap();
    assert!(!report.valid);
    assert_eq!(
        report.diagnostics.last().unwrap()["details"]["stage"],
        "structured_output"
    );
    let requests = stub.done().await;
    assert!(requests[1].body.get("response_format").is_none());
}

#[tokio::test]
async fn embedding_uses_an_independent_credential_endpoint_and_vector_dimensions() {
    let stub = Stub::serve(vec![document(json!({
        "data":[{"index":0,"embedding":[1,0]},{"index":1,"embedding":[0.2,-3.1]}],
        "usage":{"prompt_tokens":9,"total_tokens":9}
    }))])
    .await;
    let mut raw = openai("http://127.0.0.1:1/must-not-contact");
    raw["embedding_profile"] = json!({"base_url":format!("{}/vectors",stub.url),"model":"vector",
        "dimensions":2,"request_dimensions":2,"credential_ref":"credential_embedding"});
    let batch = client(&raw, Gate::default())
        .embed(
            &invocation("embed"),
            &["A".into(), "B".into()],
            &Cancellation::new(),
        )
        .await
        .unwrap();
    assert_eq!(batch.vectors, vec![vec![1.0, 0.0], vec![0.2, -3.1]]);
    assert_eq!(batch.usage.input_tokens, Some(9));
    assert_eq!(batch.receipt.purpose, Purpose::Embedding);
    let messages = stub.done().await;
    assert!(messages[0].header.starts_with("post /vectors/embeddings "));
    assert!(
        messages[0]
            .header
            .contains("authorization: bearer embedding")
    );
    assert_eq!(messages[0].body["dimensions"], 2);
}

#[tokio::test]
async fn embedding_rejects_reordered_non_numeric_and_incomplete_vectors() {
    for data in [
        json!([{"index":1,"embedding":[1,0]}]),
        json!([{"index":0,"embedding":[true,0]}]),
        json!([{"index":0,"embedding":[1]}]),
        json!([]),
    ] {
        let stub = Stub::serve(vec![document(json!({"data":data}))]).await;
        let mut raw = openai("http://127.0.0.1:1");
        raw["embedding_profile"] = json!({"base_url":stub.url,"model":"vector","dimensions":2});
        let error = client(&raw, Gate::default())
            .embed(&invocation("embed"), &["A".into()], &Cancellation::new())
            .await
            .err()
            .unwrap();
        assert_eq!(error.reason, Failure::InvalidResponse);
        stub.done().await;
    }
}

#[tokio::test]
async fn discovery_retains_provider_limits_modalities_and_effort_on_compatible_endpoints() {
    let stub = Stub::serve(vec![document(json!({"data":[{
        "id":"acme.chat", "context_window":96000, "max_output_tokens":8192,
        "input_modalities":["text","image"], "image_media_types":["image/jpeg"],
        "capabilities":{"tool_calling":true,"structured_output":false,"reasoning":true},
        "reasoning_effort_levels":["low","high"],"reasoning_effort_default":"high"
    }]}))])
    .await;
    let listing = client(&openai(&stub.url), Gate::default())
        .discover(&invocation("discover"), &Cancellation::new())
        .await
        .unwrap();
    let model = &listing.models[0];
    assert_eq!(model["context_window_tokens"], 96000);
    assert_eq!(model["max_output_tokens"], 8192);
    assert_eq!(model["vision"], true);
    assert_eq!(model["image_media_types"], json!(["image/jpeg"]));
    assert_eq!(model["structured_output"], false);
    assert_eq!(model["tool_calling"], true);
    assert_eq!(model["reasoning_effort_default"], "high");
    assert_eq!(model["reasoning_effort_levels"], json!(["low", "high"]));
    assert_eq!(model["metadata_sources"][0]["kind"], "provider");
    stub.done().await;
}

#[tokio::test]
async fn discovery_maps_capability_lists_without_treating_omissions_as_refusals() {
    let stub = Stub::serve(vec![document(json!({"data":[{
        "id":"acme.research","capabilities":["vision","tools","thinking"],
        "supported_parameters":["structured_outputs"],"limit":{"input":12000,"output":9000}
    },{"id":"acme.text","capabilities":["tools"],"max_tokens":1000}]}))])
    .await;
    let listing = client(&openai(&stub.url), Gate::default())
        .discover(&invocation("discover"), &Cancellation::new())
        .await
        .unwrap();
    let model = &listing.models[0];
    assert_eq!(model["vision"], true);
    assert_eq!(model["tool_calling"], true);
    assert_eq!(model["structured_output"], true);
    assert_eq!(model["reasoning"], true);
    assert_eq!(model["context_window_kind"], "input");
    assert!(listing.models[1]["vision"].is_null());
    assert!(listing.models[1]["max_output_tokens"].is_null());
    stub.done().await;
}

#[tokio::test]
async fn discovery_follows_only_encoded_tokens_and_preserves_explicit_api_observations() {
    let stub=Stub::serve(vec![
        document(json!({"data":[{"id":"model-b","max_input_tokens":10000,"max_tokens":9000,"capabilities":{
            "image_input":{"supported":true},"thinking":{"supported":false}
        }}],"has_more":true,"last_id":"cursor&unsafe?x=1"})),
        document(json!({"data":[{"id":"model-a"}],"has_more":false})),
    ]).await;
    let mut raw = config(Protocol::AnthropicMessages, None, &stub.url);
    raw["credential_ref"] = json!("credential_test");
    let listing = client(&raw, Gate::default())
        .discover(&invocation("discover"), &Cancellation::new())
        .await
        .unwrap();
    assert_eq!(listing.receipts.len(), 2);
    assert_eq!(listing.models[0]["name"], "model-a");
    assert!(listing.models[0]["tool_calling"].is_null());
    assert_eq!(listing.models[1]["context_window_kind"], "input");
    assert_eq!(listing.models[1]["context_window_tokens"], 10000);
    assert_eq!(listing.models[1]["reasoning"], false);
    assert_eq!(listing.models[1]["vision"], true);
    let sent = stub.done().await;
    assert!(
        sent[1]
            .header
            .starts_with("get /v1/models?after_id=cursor%26unsafe%3fx%3d1 ")
    );
    assert!(sent[1].header.contains("anthropic-version: 2026-10-21"));
    assert!(sent[1].header.contains("x-api-key: synthetic"));
    assert!(!sent[1].header.contains("authorization:"));
}

#[tokio::test]
async fn repeated_discovery_pages_are_never_partially_published() {
    let data = json!({"models":[{"name":"models/entry"}],"nextPageToken":"again"});
    let stub = Stub::serve(vec![document(data.clone()), document(data)]).await;
    let raw = config(
        Protocol::GoogleGenai,
        Some("chatgooglegenerativeai"),
        &stub.url,
    );
    let error = client(&raw, Gate::default())
        .discover(&invocation("discover"), &Cancellation::new())
        .await
        .err()
        .unwrap();
    assert_eq!(error.reason, Failure::InvalidResponse);
    stub.done().await;
}

#[tokio::test]
async fn discovery_rechecks_scope_between_pages() {
    let stub = Stub::serve(vec![document(
        json!({"data":[{"id":"model-a"}],"has_more":true,"last_id":"next"}),
    )])
    .await;
    let mut gate = Gate::default();
    gate.reject_at = Some(1);
    let error = client(&openai(&stub.url), gate)
        .discover(&invocation("discover"), &Cancellation::new())
        .await
        .err()
        .unwrap();
    assert_eq!(error.reason, Failure::Authority(Denied::Changed));
    stub.done().await;
}

#[tokio::test]
async fn sdk_listing_routes_do_not_invent_capabilities_or_use_untrusted_base_urls() {
    for (protocol, id, body, path) in [
        (
            Protocol::OpenaiChat,
            "chatgroq",
            json!({"data":[{"id":"a","context_window":8192}]}),
            "/openai/v1/models",
        ),
        (
            Protocol::OpenaiChat,
            "chatwriter",
            json!({"models":[{"id":"a","name":"Display"}]}),
            "/v1/models",
        ),
        (
            Protocol::OpenaiChat,
            "chatseekrflow",
            json!({"data":[{"id":"a","name":"Display"}]}),
            "/flow/pt-models",
        ),
        (
            Protocol::CohereChat,
            "chatcohere",
            json!({"models":[{"name":"a"}]}),
            "/v1/models?endpoint=chat&page_size=100",
        ),
        (
            Protocol::OllamaChat,
            "chatollama",
            json!({"models":[{"model":"a"}]}),
            "/api/tags",
        ),
        (
            Protocol::GoogleGenai,
            "chatgooglegenerativeai",
            json!({"models":[{"name":"a"}]}),
            "/v1beta/models?pagesize=100",
        ),
    ] {
        let stub = Stub::serve(vec![document(body)]).await;
        let raw = config(protocol, Some(id), &stub.url);
        let listing = client(&raw, Gate::default())
            .discover(&invocation("discover"), &Cancellation::new())
            .await
            .unwrap();
        assert_eq!(listing.models[0]["name"], "a");
        assert!(listing.models[0]["tool_calling"].is_null());
        let requests = stub.done().await;
        assert!(requests[0].header.starts_with(&format!("get {path} ")));
    }
}
