use super::*;
use aws_smithy_eventstream::frame::write_message_to;
use aws_smithy_types::event_stream::{Header, HeaderValue, Message as Frame};
use base64::{Engine, engine::general_purpose::STANDARD};
use rsa::{
    RsaPrivateKey,
    pkcs8::{EncodePrivateKey, LineEnding},
};
use sha2::{Digest, Sha256};
use zeekagent_models::{
    Content, DecodeError, OutputFormat, Parameter, StreamDecoder, StreamLimits,
};

fn frame(kind: &str, body: Value) -> Vec<u8> {
    let mut message = Frame::new(body.to_string().into_bytes());
    for (key, value) in [
        (":message-type", "event"),
        (":content-type", "application/json"),
        (":event-type", kind),
    ] {
        message = message.add_header(Header::new(
            key,
            HeaderValue::String(value.to_owned().into()),
        ));
    }
    let mut bytes = Vec::new();
    write_message_to(&message, &mut bytes).unwrap();
    bytes
}

fn aws_frames(usage: Value) -> Vec<u8> {
    [
        frame("messageStart", json!({"role":"assistant"})),
        frame(
            "contentBlockDelta",
            json!({"contentBlockIndex":0,"delta":{"text":"First"}}),
        ),
        frame("contentBlockStop", json!({"contentBlockIndex":0})),
        frame("messageStop", json!({"stopReason":"end_turn"})),
        frame("metadata", json!({"usage":usage})),
    ]
    .concat()
}

fn decoder() -> StreamDecoder {
    StreamDecoder::new(
        Protocol::BedrockConverse,
        "attempt",
        StreamLimits::default(),
    )
    .unwrap()
}

fn schema() -> OutputFormat {
    OutputFormat::Schema {
        name: "Outcome".into(),
        strict: Parameter::Omitted,
        schema: json!({"type":"object","properties":{"snake_field":{"type":"integer"}},
            "required":["snake_field"],"additionalProperties":false})
        .as_object()
        .unwrap()
        .clone(),
    }
}

fn inspect() -> ToolDefinition {
    ToolDefinition {
        name: "inspect".into(),
        description: "Read a key".into(),
        strict: Parameter::Omitted,
        parameters: json!({"type":"object","properties":{"key":{"type":"string"}}})
            .as_object()
            .unwrap()
            .clone(),
    }
}

#[test]
fn bedrock_checks_prelude_payload_and_terminal_frames_even_on_one_byte_transport_chunks() {
    let bytes = aws_frames(json!({"inputTokens":10,"outputTokens":3,"totalTokens":18,
        "cacheReadInputTokens":4,"cacheWriteInputTokens":1}));
    let mut stream = decoder();
    for byte in &bytes {
        stream.push(&[*byte]).unwrap();
    }
    let response = stream.finish().unwrap();
    assert_eq!(response.usage.input_tokens, Some(15));
    assert_eq!(response.usage.cache_read_tokens, Some(4));
    assert_eq!(response.usage.cache_write_tokens, Some(1));
    assert_eq!(response.text, "First");
    for index in [8, bytes.len() - 1] {
        let mut changed = bytes.clone();
        changed[index] ^= 1;
        let mut stream = decoder();
        assert_eq!(stream.push(&changed).err(), Some(DecodeError::Encoding));
        assert_eq!(stream.finish().err(), Some(DecodeError::Encoding));
    }
    let mut missing = decoder();
    missing.push(&bytes[..bytes.len() - 1]).unwrap();
    assert_eq!(missing.finish().err(), Some(DecodeError::Interrupted));
}

#[test]
fn bedrock_cannot_issue_partial_tool_arguments_or_a_false_success_on_truncation() {
    let data = [
        frame("messageStart", json!({"role":"assistant"})),
        frame(
            "contentBlockStart",
            json!({"contentBlockIndex":1,"start":{
            "toolUse":{"toolUseId":"tool-1","name":"inspect"}}}),
        ),
        frame(
            "contentBlockDelta",
            json!({"contentBlockIndex":1,"delta":{"toolUse":{"input":"{\"key\":"}}}),
        ),
        frame(
            "contentBlockDelta",
            json!({"contentBlockIndex":1,"delta":{"toolUse":{"input":"\"a\"}"}}}),
        ),
    ]
    .concat();
    let terminal = frame("messageStop", json!({"stopReason":"tool_use"}));
    let mut unfinished = decoder();
    unfinished.push(&data).unwrap();
    unfinished.push(&terminal).unwrap();
    assert_eq!(unfinished.finish().err(), Some(DecodeError::Interrupted));
    let mut complete = decoder();
    complete.push(&data).unwrap();
    complete
        .push(&frame("contentBlockStop", json!({"contentBlockIndex":1})))
        .unwrap();
    complete.push(&terminal).unwrap();
    assert_eq!(
        complete.finish().unwrap().tool_calls()[0].arguments["key"],
        "a"
    );
    let mut cut = decoder();
    cut.push(&data).unwrap();
    cut.push(&frame("messageStop", json!({"stopReason":"max_tokens"})))
        .unwrap();
    let result = cut.finish().unwrap();
    assert!(matches!(result.completion, Completion::Incomplete { .. }));
    assert!(result.tool_calls().is_empty());
}

#[test]
fn bedrock_inconsistent_observed_counts_are_unknown_without_discarding_valid_text() {
    for usage in [
        json!({}),
        json!({"inputTokens":1}),
        json!({"inputTokens":2,"outputTokens":1,"totalTokens":12}),
    ] {
        let mut stream = decoder();
        stream.push(&aws_frames(usage)).unwrap();
        let result = stream.finish().unwrap();
        assert_eq!(result.text, "First");
        assert_eq!(result.usage, Default::default());
    }
}

#[test]
fn bedrock_bad_optional_reasoning_detail_does_not_discard_confirmed_primary_counts() {
    let mut stream = decoder();
    stream
        .push(&aws_frames(
            json!({"inputTokens":4,"outputTokens":1,"totalTokens":5,
        "reasoningTokens":-1}),
        ))
        .unwrap();
    let response = stream.finish().unwrap();
    assert_eq!(response.usage.total_tokens, Some(5));
    assert_eq!(response.usage.reasoning_tokens, None);
}

#[tokio::test]
async fn bedrock_binary_http_drives_native_signed_requests_with_schema_and_opaque_model_hint() {
    let bytes = aws_frames(json!({"inputTokens":1,"outputTokens":1,"totalTokens":2}));
    let stub = Stub::serve(vec![response(
        "200 OK",
        "application/vnd.amazon.eventstream",
        "x-amzn-requestid: fixture\r\n",
        &bytes,
    )])
    .await;
    let mut config = config(Protocol::BedrockConverse, Some("chatbedrock"), &stub.url);
    config["bedrock"] = json!({"region":"us-east-1","base_model_id":"anthropic.claude-test"});
    config["credential_ref"] = json!("credential_sign");
    config["cloud_identity"] = json!({"mode":"aws_keys"});
    let mut gate = Gate::default();
    gate.source = Some(
        json!({"access_key_id":"EXAMPLE","secret_access_key":"private-fixture",
        "session_token":"session-fixture"})
        .to_string(),
    );
    let mut request = ModelRequest::chat(vec![Message::User(vec![
        "Describe".into(),
        Content::Image {
            detail: Default::default(),
            media_type: "image/png".into(),
            bytes: vec![0],
        },
    ])]);
    request.output = schema();
    let client = client(&config, gate);
    let reply = client
        .generate(
            &invocation("aws"),
            &request,
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .unwrap();
    assert_eq!(
        reply.receipt.provider_request_id.as_deref(),
        Some("fixture")
    );
    let wire = stub.done().await;
    let first = &wire[0];
    assert!(
        first
            .header
            .starts_with("post /model/gpt-6.1-terra/converse-stream ")
    );
    assert!(
        first
            .header
            .contains("authorization: aws4-hmac-sha256 credential=example/")
    );
    assert!(!first.header.contains("private-fixture"));
    assert_eq!(
        first.body["messages"][0]["content"][1]["image"]["source"]["bytes"],
        "AA=="
    );
    assert_eq!(
        first.body["additionalModelRequestFields"]["output_config"]["effort"],
        "high"
    );
    let schema = first.body["outputConfig"]["textFormat"]["structure"]["jsonSchema"]["schema"]
        .as_str()
        .unwrap();
    assert_eq!(
        serde_json::from_str::<Value>(schema).unwrap()["required"],
        json!(["snake_field"])
    );
}

#[tokio::test]
async fn oci_generic_and_deployment_use_their_distinct_signed_requests_and_preserve_tool_identity()
{
    let pair = RsaPrivateKey::new(&mut rand::rngs::OsRng, 2048).unwrap();
    let pem = pair.to_pkcs8_pem(LineEnding::LF).unwrap();
    for deployment in [false, true] {
        let (protocol, integration, reply) = if deployment {
            (
                Protocol::OciDeployment,
                "chatocimodeldeployment",
                events(vec![
                    json!({"choices":[{"index":0,"delta":{"role":"assistant","tool_calls":[
                    {"type":"function","index":0,"id":"native","function":{"name":"inspect",
                        "arguments":"{\"key\":\"a\"}"}}
                ]},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":4,"completion_tokens":1,"total_tokens":5}}),
                ]),
            )
        } else {
            (
                Protocol::OciChat,
                "chatocigenerativeai",
                events(vec![
                    json!({"message":{"role":"ASSISTANT","content":[],"toolCalls":[
                        {"type":"FUNCTION","id":"native","name":"inspect","arguments":"{\"key\":\"a\"}"}
                    ]}}),
                    json!({"finishReason":"TOOL_CALLS","usage":{"promptTokens":4,"completionTokens":1,"totalTokens":5}}),
                ]),
            )
        };
        let follow = if deployment {
            answer("OK")
        } else {
            events(vec![
                json!({"message":{"role":"ASSISTANT","content":[{"type":"TEXT","text":"OK"}]}}),
                json!({"finishReason":"STOP"}),
            ])
        };
        let stub = Stub::serve(vec![reply, follow]).await;
        let mut config = config(protocol, Some(integration), &stub.url);
        config["oci"] = json!({"compartment_id":"ocid1.compartment.fixture","dialect":"generic"});
        config["credential_ref"] = json!("credential_sign");
        let mut gate = Gate::default();
        gate.source = Some(
            json!({"tenancy":"ocid1.tenant","user":"ocid1.user","fingerprint":"aa:bb",
            "private_key":pem.as_str()})
            .to_string(),
        );
        let client = client(&config, gate);
        let mut input = ModelRequest::chat(vec![Message::User(vec![
            "Describe".into(),
            Content::Image {
                detail: Default::default(),
                media_type: "image/png".into(),
                bytes: vec![0],
            },
        ])]);
        input.tools.push(inspect());
        let first = client
            .generate(&invocation("oci"), &input, &[], None, &Cancellation::new())
            .await
            .unwrap();
        assert_eq!(first.response.usage.total_tokens, Some(5));
        assert_eq!(first.response.tool_calls()[0].call_id, "native");
        input.messages.push(Message::Assistant {
            text: String::new(),
            calls: first.response.tool_calls().to_vec(),
        });
        input.messages.push(Message::Tool {
            call_id: "native".into(),
            content: vec!["value".into()],
            failed: false,
        });
        input.output = schema();
        let next = client
            .generate(&invocation("oci2"), &input, &[], None, &Cancellation::new())
            .await
            .unwrap();
        assert_eq!(next.response.text, "OK");
        let sent = stub.done().await;
        assert!(
            sent[0]
                .header
                .contains("authorization: signature version=\"1\"")
        );
        let digest = STANDARD.encode(Sha256::digest(sent[0].body.to_string()));
        assert!(
            sent[0]
                .original
                .contains(&format!("x-content-sha256: {digest}"))
        );
        assert!(!sent[0].original.contains("PRIVATE KEY"));
        assert!(
            sent[0]
                .body
                .to_string()
                .contains("data:image/png;base64,AA==")
        );
        if deployment {
            assert!(sent[0].header.contains("route: /v1/chat/completions"));
            assert_eq!(sent[0].body["max_tokens"], 128000);
            assert_eq!(sent[1].body["messages"][2]["tool_call_id"], "native");
            assert_eq!(
                sent[1].body["response_format"]["json_schema"]["schema"]["required"],
                json!(["snake_field"])
            );
        } else {
            assert!(sent[0].header.starts_with("post /20231130/actions/chat "));
            assert_eq!(sent[0].body["chatRequest"]["maxTokens"], 128000);
            assert_eq!(
                sent[1].body["chatRequest"]["messages"][2]["toolCallId"],
                "native"
            );
            assert_eq!(
                sent[1].body["chatRequest"]["responseFormat"]["jsonSchema"]["schema"]["required"],
                json!(["snake_field"])
            );
        }
    }
}

#[test]
fn oci_requires_explicit_finish_reason_and_consistent_usage() {
    let event=b"data: {\"message\":{\"role\":\"ASSISTANT\",\"content\":[{\"type\":\"TEXT\",\"text\":\"OK\"}]}}\n\n";
    let mut stream = StreamDecoder::new(Protocol::OciChat, "oci", StreamLimits::default()).unwrap();
    stream.push(event).unwrap();
    assert_eq!(stream.finish().err(), Some(DecodeError::Interrupted));
    let mut stream = StreamDecoder::new(Protocol::OciChat, "oci", StreamLimits::default()).unwrap();
    stream.push(event).unwrap();
    stream.push(b"data: {\"finishReason\":\"STOP\",\"usage\":{\"promptTokens\":1,\"completionTokens\":3,\"totalTokens\":9}}\n\n").unwrap();
    let reply = stream.finish().unwrap();
    assert_eq!(reply.usage, Default::default());
    assert_eq!(reply.text, "OK");
}
