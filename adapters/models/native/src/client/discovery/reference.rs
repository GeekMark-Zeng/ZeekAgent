//! Fill missing discovery evidence for exact model names. The references
//! cannot add an execution profile, select a model or authorize a request.
use super::*;
use serde::Deserialize;
use std::sync::OnceLock;

#[derive(Deserialize)]
struct Catalog {
    package: String,
    version: String,
    profiles: BTreeMap<String, Value>,
}

fn catalog(provider: &ProviderDefinition) -> Option<&'static Catalog> {
    static OPENAI: OnceLock<Option<Catalog>> = OnceLock::new();
    static ANTHROPIC: OnceLock<Option<Catalog>> = OnceLock::new();
    let route = provider.route();
    // Only host routes from core-sdk-routes.json used these packaged data.
    // A legacy isolated SDK can have a different version and model table.
    if route.legacy_worker_required || provider.as_json()["sdk_runtime_ref"].is_string() {
        return None;
    }
    let (slot, raw) = match route.protocol {
        Protocol::OpenaiChat | Protocol::OpenaiResponses => (
            &OPENAI,
            include_str!(
                "../../../../../../resources/providers/model-profiles/langchain-openai.json"
            ),
        ),
        Protocol::AnthropicMessages => (
            &ANTHROPIC,
            include_str!(
                "../../../../../../resources/providers/model-profiles/langchain-anthropic.json"
            ),
        ),
        _ => return None,
    };
    slot.get_or_init(|| serde_json::from_str(raw).ok()).as_ref()
}

pub(super) fn effort(value: &Value) -> bool {
    value.as_str().is_some_and(|label| {
        (1..=32).contains(&label.len())
            && label.as_bytes()[0].is_ascii_lowercase()
            && label
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'_' | b'-'))
    })
}

fn modalities(profile: &Value, side: &str, vision: Option<bool>) -> Option<Value> {
    let mut known = false;
    let mut list = vec![];
    for kind in ["text", "image", "audio", "video", "pdf"] {
        if let Some(value) = profile[format!("{kind}_{side}s")].as_bool() {
            known = true;
            if value && (kind != "image" || vision.is_none()) {
                list.push(kind);
            }
        }
    }
    if vision == Some(true) {
        list.push("image");
    }
    known.then(|| json!(list))
}

struct Merge<'a> {
    item: &'a mut Value,
    applied: Vec<&'static str>,
}

impl Merge<'_> {
    fn insert(&mut self, field: &'static str, value: Value) {
        if self.item[field].is_null() && !value.is_null() {
            self.item[field] = value;
            self.applied.push(field);
        }
    }

    fn capabilities(&mut self, profile: &Value) {
        let vision = self.item["vision"].as_bool();
        if let Some(inputs) = modalities(profile, "input", vision) {
            self.insert("input_modalities", inputs);
        }
        if let Some(outputs) = modalities(profile, "output", None) {
            self.insert("output_modalities", outputs);
        }
        if profile["text_outputs"] == false {
            return;
        }
        if let Some(limit) = positive(&profile["max_input_tokens"])
            && self.item["context_window_tokens"].is_null()
        {
            self.insert("context_window_tokens", json!(limit));
            self.insert("context_window_kind", json!("shared"));
        }
        self.insert(
            "max_output_tokens",
            json!(positive(&profile["max_output_tokens"])),
        );
        for (field, key) in [
            ("vision", "image_inputs"),
            ("tool_calling", "tool_calling"),
            ("structured_output", "structured_output"),
            ("reasoning", "reasoning_output"),
        ] {
            self.insert(field, json!(profile[key].as_bool()));
        }
        if self.item["reasoning"] != true {
            return;
        }
        if let Some(levels) = profile["reasoning_effort_levels"].as_array()
            && levels.iter().all(effort)
        {
            let mut unique = vec![];
            for label in levels {
                if !unique.contains(label) {
                    unique.push(label.clone());
                }
            }
            self.insert("reasoning_effort_levels", Value::Array(unique));
        }
        let default = &profile["reasoning_effort_default"];
        if effort(default)
            && self.item["reasoning_effort_levels"]
                .as_array()
                .is_none_or(|values| values.contains(default))
        {
            self.insert("reasoning_effort_default", default.clone());
        }
    }
}

pub(super) fn enrich(provider: &ProviderDefinition, name: &str, item: &mut Value) {
    let Some(reference) = catalog(provider) else {
        return;
    };
    let Some(profile) = reference.profiles.get(name) else {
        return;
    };
    let mut merge = Merge {
        item,
        applied: vec![],
    };
    merge.capabilities(profile);
    if !merge.applied.is_empty()
        && let Some(sources) = merge.item["metadata_sources"].as_array_mut()
    {
        sources.push(json!({"kind":"sdk","label":reference.package,
            "version":reference.version,"fields":merge.applied}));
    }
}
