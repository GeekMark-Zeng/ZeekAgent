//! Independently enumerate the historical matrix, then exercise every shared wire route on
//! loopback. Dedicated protocol tests cover the remaining rows, including negative availability.
use super::*;
use std::collections::BTreeSet;
use zeekagent_models::{Content, Parameter, ToolDefinition, catalog::Catalog};

const ROWS: &str = include_str!("../../compatibility.csv");

fn request() -> ModelRequest {
    let mut req = ModelRequest::chat(vec![Message::user("Review")]);
    req.messages.push(Message::User(vec![
        "Image".into(),
        Content::Image {
            detail: Default::default(),
            media_type: "image/png".into(),
            bytes: vec![0],
        },
    ]));
    req.tools.push(ToolDefinition {
        name: "inspect".into(),
        description: "Inspect one item.".into(),
        parameters: json!({"type":"object","properties":{"key":{"type":"string"}}})
            .as_object()
            .unwrap()
            .clone(),
        strict: Parameter::Omitted,
    });
    req
}

fn settings(id: &str, protocol: Protocol, url: &str) -> Value {
    let mut raw = config(protocol, Some(id), url);
    raw.as_object_mut().unwrap().remove("sdk_runtime_ref");
    raw["credential_ref"] = json!("credential_test");
    match id {
        "1claw" => raw["shroud"] = json!({"agent_id":"fixture","upstream_provider":"openai"}),
        "azurechatopenai" => raw["azure_openai"] = json!({"api_version":"2025-01-01"}),
        "chatabso" => raw["abso"] = json!({"fast_model":"fast","slow_model":"slow"}),
        "chatcloudflareworkersai" => raw["cloudflare"] = json!({"account_id":"a".repeat(32)}),
        "chatcohere" => raw["model_profiles"][0]["reasoning_effort"] = json!("enabled"),
        "chatwatsonx" => {
            raw["watsonx"] =
                json!({"project_id":"test","api_version":"2025-01-03","auth_mode":"bearer"})
        }
        "chatvertexai" | "chatanthropicvertex" => {
            raw["vertex"] = json!({"location":"us-east1","project":"project"})
        }
        _ => (),
    }
    raw
}

fn sample(protocol: Protocol, mime: &str, fixtures: &Value) -> Vec<u8> {
    if mime == "json" {
        return document(json!({
            "id":"response","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"Hello"}}],
            "usage":{"prompt_tokens":4,"completion_tokens":1,"total_tokens":5}
        }));
    }
    let key = match protocol {
        Protocol::OpenaiResponses => {
            return events(vec![json!({"type":"response.completed","response":{
                "id":"resp_fixture","status":"completed","output":[{
                    "type":"message","id":"msg1","role":"assistant","status":"completed",
                    "content":[{"type":"output_text","text":"Hello"}]
                }],"usage":{"input_tokens":4,"output_tokens":1,"total_tokens":5}
            }})]);
        }
        Protocol::OpenaiChat | Protocol::WatsonxChat => "openai_chat",
        Protocol::AnthropicMessages | Protocol::AnthropicVertex => "anthropic_messages",
        Protocol::GoogleGenai | Protocol::GoogleVertex => "google_genai",
        Protocol::CohereChat => "cohere_chat",
        Protocol::OllamaChat => "ollama_chat",
        _ => panic!("Unclassified route"),
    };
    let kind = if mime == "ndjson" {
        "application/x-ndjson"
    } else {
        "text/event-stream"
    };
    response(
        "200 OK",
        kind,
        "",
        fixtures[key]["text"].as_str().unwrap().as_bytes(),
    )
}

#[test]
fn every_integration_and_protocol_pair_has_an_explicit_offline_case_and_live_status() {
    let catalog = Catalog::builtin().unwrap();
    let mut pairs = BTreeSet::new();
    for row in ROWS.lines().skip(1) {
        let fields = row.split(',').collect::<Vec<_>>();
        assert_eq!(fields.len(), 13, "{row}");
        let protocol: Protocol = serde_json::from_value(json!(fields[1])).unwrap();
        let route = catalog.resolve(Some(fields[0]), protocol).unwrap();
        assert!(pairs.insert((fields[0], protocol)));
        assert_eq!(fields[2], route.bundled.to_string(), "{row}");
        assert_eq!(fields[3], json!(route.auth).as_str().unwrap(), "{row}");
        assert_eq!(fields[4], json!(route.discovery).as_str().unwrap(), "{row}");
        assert_eq!(fields[10], route.native_schema.to_string(), "{row}");
        assert_eq!(fields[11] == "restricted", route.restriction().is_some());
        assert_eq!(fields[12], "unverified");
    }
    assert_eq!(
        pairs,
        catalog
            .routes()
            .map(|route| (route.id.unwrap(), route.protocol))
            .collect()
    );
}

#[tokio::test]
async fn common_adapters_replay_each_registered_route_with_image_tool_authentication_usage_and_exact_limit()
 {
    let fixtures: Value =
        serde_json::from_str(include_str!("../fixtures/provider_streams.json")).unwrap();
    let mut observed = 0;
    for row in ROWS.lines().skip(1) {
        let columns = row.split(',').collect::<Vec<_>>();
        if columns[11] != "inventory" {
            continue;
        }
        let id = columns[0];
        let protocol: Protocol = serde_json::from_value(json!(columns[1])).unwrap();
        let stub = Stub::serve(vec![sample(protocol, columns[5], &fixtures)]).await;
        let raw = settings(id, protocol, &stub.url);
        let client = client(&raw, Gate::default());
        let outcome = client
            .generate(
                &invocation("turn"),
                &request(),
                &[],
                None,
                &Cancellation::new(),
            )
            .await
            .unwrap_or_else(|e| panic!("{id}: {e:?}"));
        assert_eq!(outcome.response.text, "Hello", "{id}");
        assert_eq!(outcome.response.usage.input_tokens, Some(4), "{id}");
        assert_eq!(outcome.response.usage.output_tokens, Some(1), "{id}");
        assert_eq!(outcome.response.usage.total_tokens, Some(5), "{id}");
        let wire = stub.done().await;
        let sent = &wire[0];
        let path = sent
            .original
            .split_whitespace()
            .nth(1)
            .unwrap()
            .split('?')
            .next()
            .unwrap();
        assert_eq!(path, columns[6], "{id}");
        let expected = match columns[3] {
            "authorization_bearer" | "cloud_identity" | "watsonx" => {
                "authorization: bearer synthetic"
            }
            "authorization_raw" => "authorization: synthetic",
            "api_key" => "api-key: synthetic",
            "subscription_key" => "api-subscription-key: synthetic",
            "x_api_key" => "x-api-key: synthetic",
            "google_key" => "x-goog-api-key: synthetic",
            "shroud_agent" => "x-shroud-agent-key: fixture:synthetic",
            _ => panic!("Missing auth case for {id}"),
        };
        assert!(sent.header.contains(expected), "{id}");
        let body = sent.body.to_string();
        assert!(!body.contains("synthetic"), "{id}");
        assert!(body.contains("inspect"), "{id}");
        assert!(body.contains("AA=="), "{id}");
        assert!(body.contains("128000"), "{id}");
        observed += 1;
    }
    assert_eq!(observed, 77);
}
