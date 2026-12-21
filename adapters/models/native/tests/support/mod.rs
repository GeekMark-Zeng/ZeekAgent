use serde_json::{Value, json};
use zeekagent_models::{Binding, Protocol, ProviderDefinition, ProviderSource};

pub fn config(protocol: Protocol, id: Option<&str>, url: &str) -> Value {
    let mut raw = json!({"name":"example","protocol":protocol,"base_url":url,
        "model_profiles":[{"name":"gpt-6.1-terra","context_window_tokens":1_050_000,
        "max_output_tokens":128_000,"vision":true,"tool_calling":true,"structured_output":true,
        "reasoning":true,"reasoning_effort":"high"}]});
    if let Some(id) = id {
        raw["integration_id"] = json!(id);
        raw["sdk_runtime_ref"] = json!(format!("sdk_{}", "c".repeat(64)));
    }
    raw
}

pub fn binding(config: &Value) -> Binding {
    let def = ProviderDefinition::parse(config).unwrap();
    let source = ProviderSource {
        id: "provider_e".into(),
        version: 5,
        workspace_id: None,
    };
    Binding::freeze(def, source, Some("gpt-6.1-terra")).unwrap()
}
