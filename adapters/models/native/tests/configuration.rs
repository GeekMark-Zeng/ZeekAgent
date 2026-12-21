mod support;

use serde_json::json;
use support::{binding, config};
use zeekagent_models::{ConfigError, Protocol, ProviderDefinition};

const URL: &str = "https://example.invalid/v1";

#[test]
fn profile_capacity_preserves_input_and_shared_semantics() {
    let mut raw = config(Protocol::OpenaiChat, None, URL);
    let shared = binding(&raw);
    assert_eq!(
        shared.model().unwrap().input_capacity(128_000),
        Some(922_000)
    );
    assert_eq!(shared.model().unwrap().input_capacity(128_001), None);
    raw["model_profiles"][0]["context_window_kind"] = json!("input");
    let independent = binding(&raw);
    assert_eq!(
        independent.model().unwrap().input_capacity(128_000),
        Some(1_050_000)
    );
    assert_ne!(shared.fingerprint(), independent.fingerprint());
    assert_eq!(shared.model_ref().as_deref(), Some("example/gpt-6.1-terra"));
}

#[test]
fn invalid_profiles_do_not_publish_partial_bindings() {
    for patch in [
        json!({"max_output_tokens":1_050_000}),
        json!({"reasoning":false}),
        json!({"reasoning_effort_levels":["low"]}),
        json!({"reasoning_effort_levels":["high","high"]}),
        json!({"tool_calling":1}),
        json!({"vision":null}),
        json!({"uncontrolled_endpoint":"other"}),
    ] {
        let mut raw = config(Protocol::OpenaiResponses, None, URL);
        raw["model_profiles"][0]
            .as_object_mut()
            .unwrap()
            .extend(patch.as_object().unwrap().clone());
        assert_eq!(
            ProviderDefinition::parse(&raw).err(),
            Some(ConfigError::Profile)
        );
    }
}

#[test]
fn invalid_provider_urls_do_not_change_the_request_origin() {
    for url in [
        "ftp://test/",
        "https://a@b/",
        "https://@example.com/",
        "https://test:0/",
        "http://test/?proxy=x",
        "https://test/#fragment",
        "https://test/body\\relative",
        "https://test/path/../../outside",
        "https://test/path/%2E%2e/outside",
        "http://test/root%2f..",
        "http://test/root%255c",
        "http://test/space path",
    ] {
        assert_eq!(
            ProviderDefinition::parse(&config(Protocol::OpenaiChat, None, url)).err(),
            Some(ConfigError::Endpoint),
            "{url}"
        );
    }
}

#[test]
fn an_embedding_cannot_borrow_the_chat_endpoint_or_another_vector_width() {
    let mut raw = config(Protocol::OpenaiChat, None, URL);
    raw["embedding_profile"] = json!({"model":"vec","base_url":"https://vectors.invalid/v1","dimensions":384,
        "credential_ref":"credential_embeddings","request_dimensions":384});
    let valid = ProviderDefinition::parse(&raw).unwrap();
    assert_eq!(
        valid.embedding().unwrap().credential_ref.as_deref(),
        Some("credential_embeddings")
    );
    raw["embedding_profile"]["request_dimensions"] = json!(32);
    assert_eq!(
        ProviderDefinition::parse(&raw).err(),
        Some(ConfigError::Profile)
    );
}

#[test]
fn cloud_identity_fields_are_scoped_to_the_matching_provider() {
    let mut raw = config(Protocol::OpenaiChat, Some("azurechatopenai"), URL);
    raw["azure_openai"] = json!({"api_version":"2025-03-01-preview"});
    raw["cloud_identity"] =
        json!({"mode":"azure_client_secret","tenant_id":"tenant","client_id":"client"});
    assert_eq!(
        ProviderDefinition::parse(&raw).err(),
        Some(ConfigError::Identity)
    );
    raw["credential_ref"] = json!("credential_secret");
    assert!(ProviderDefinition::parse(&raw).is_ok());
    raw["cloud_identity"]["profile"] = json!("other");
    assert_eq!(
        ProviderDefinition::parse(&raw).err(),
        Some(ConfigError::Identity)
    );
    raw["cloud_identity"] = json!({"mode":"aws_keys"});
    assert_eq!(
        ProviderDefinition::parse(&raw).err(),
        Some(ConfigError::Identity)
    );
}

#[test]
fn a_managed_identity_cannot_inherit_an_unrelated_key() {
    let mut raw = config(Protocol::GoogleVertex, Some("chatvertexai"), URL);
    raw["vertex"] = json!({"project":"p","location":"us-east1"});
    raw["cloud_identity"] = json!({"mode":"google_adc"});
    let accepted = ProviderDefinition::parse(&raw).unwrap();
    assert_eq!(accepted.as_json()["vertex"]["api_version"], "v1");
    raw["credential_ref"] = json!("wrong");
    assert_eq!(
        ProviderDefinition::parse(&raw).err(),
        Some(ConfigError::Identity)
    );
}

#[test]
fn no_inline_keys_or_unrecognized_provider_options_survive_validation() {
    let mut raw = config(Protocol::OpenaiChat, None, URL);
    raw["api_key"] = json!("not a real key");
    assert_eq!(
        ProviderDefinition::parse(&raw).err(),
        Some(ConfigError::Definition)
    );
    raw.as_object_mut().unwrap().remove("api_key");
    raw["cloudflare"] = json!({"account_id":"a".repeat(32)});
    assert_eq!(
        ProviderDefinition::parse(&raw).err(),
        Some(ConfigError::Definition)
    );
}

#[test]
fn azure_deployments_are_literal_segments_and_versions_are_calendar_dates() {
    let mut raw = config(Protocol::OpenaiChat, Some("azurechatopenai"), URL);
    raw["azure_openai"] = json!({"api_version":"2025-02-29"});
    assert!(ProviderDefinition::parse(&raw).is_err());
    raw["azure_openai"]["api_version"] = json!("2024-02-29");
    assert!(ProviderDefinition::parse(&raw).is_ok());
    raw["model_profiles"][0]["name"] = json!("a/%2e%2e");
    assert!(ProviderDefinition::parse(&raw).is_err());
}
