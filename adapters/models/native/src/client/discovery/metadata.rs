//! Common model metadata extensions. Protocol-specific observations take
//! precedence. Do not interpret a request's max_tokens as a model ceiling.
use super::{Value, json, positive, reference::effort, text_list};

fn set(item: &mut Value, key: &str, value: Value) {
    if item[key].is_null() && !value.is_null() {
        item[key] = value;
    }
}

fn capability(row: &Value, keys: &[&str]) -> Option<bool> {
    for source in [row, &row["capabilities"]] {
        for key in keys {
            let field = &source[*key];
            if let Some(flag) = field.as_bool().or_else(|| field["supported"].as_bool()) {
                return Some(flag);
            }
        }
    }
    for list in [&row["capabilities"], &row["supported_parameters"]] {
        if list.as_array().is_some_and(|values| {
            values
                .iter()
                .filter_map(Value::as_str)
                .any(|v| keys.contains(&v))
        }) {
            return Some(true);
        }
    }
    None
}

pub(super) fn fill(row: &Value, item: &mut Value) {
    let limits = &row["limit"];
    let first = |fields: &[&Value]| fields.iter().find_map(|v| positive(v));
    if item["context_window_tokens"].is_null() && item["max_input_tokens"].is_null() {
        let shared = first(&[
            &row["context_window_tokens"],
            &row["context_window"],
            &row["context_length"],
            &row["max_context_length"],
            &row["max_model_len"],
            &limits["context"],
        ]);
        if let Some(n) = shared {
            let kind = if row["context_window_kind"] == "input" {
                "input"
            } else {
                "shared"
            };
            item["context_window_tokens"] = json!(n);
            item["context_window_kind"] = json!(kind);
        }
        set(
            item,
            "max_input_tokens",
            json!(first(&[
                &row["max_input_tokens"],
                &row["inputTokenLimit"],
                &limits["input"]
            ])),
        );
    }
    set(
        item,
        "max_output_tokens",
        json!(first(&[
            &row["max_output_tokens"],
            &row["max_completion_tokens"],
            &row["outputTokenLimit"],
            &limits["output"],
            &row["top_provider"]["max_completion_tokens"]
        ])),
    );
    for (field, side) in [
        ("input_modalities", "input"),
        ("output_modalities", "output"),
    ] {
        let values = text_list(&row[field])
            .or_else(|| text_list(&row["modalities"][side]))
            .or_else(|| text_list(&row["architecture"][field]));
        set(item, field, json!(values));
    }
    for (field, aliases) in [
        ("vision", &["vision", "image_input", "supports_vision"][..]),
        (
            "tool_calling",
            &[
                "tool_calling",
                "tools",
                "tool_call",
                "function_calling",
                "supports_tools",
            ],
        ),
        (
            "structured_output",
            &[
                "structured_output",
                "structured_outputs",
                "supports_structured_output",
            ],
        ),
        (
            "reasoning",
            &[
                "reasoning",
                "thinking",
                "supports_reasoning",
                "reasoning_effort",
            ],
        ),
    ] {
        set(item, field, json!(capability(row, aliases)));
    }
    if let Some(inputs) = text_list(&item["input_modalities"])
        && !inputs.is_empty()
    {
        let accepts_image = inputs.iter().any(|v| v == "image");
        set(item, "vision", json!(accepts_image));
    }
    if let Some(types) = text_list(&row["image_media_types"])
        && item["vision"] != false
    {
        if !types.is_empty() {
            set(item, "vision", json!(true));
        }
        set(item, "image_media_types", json!(types));
    }
    if item["reasoning"] == false {
        item["reasoning_effort_levels"] = Value::Null;
        return;
    }
    if let Some(values) = row["reasoning_effort_levels"]
        .as_array()
        .or_else(|| row["reasoning"]["effort_levels"].as_array())
        && values.len() <= 64
        && values.iter().all(effort)
    {
        let mut unique = vec![];
        for value in values {
            if !unique.contains(&value) {
                unique.push(value);
            }
        }
        set(item, "reasoning_effort_levels", json!(unique));
    }
    let levels = item["reasoning_effort_levels"].as_array();
    let default = [
        &row["reasoning_effort_default"],
        &row["default_reasoning_effort"],
        &row["reasoning"]["default_effort"],
    ]
    .into_iter()
    .find(|v| effort(v) && levels.is_none_or(|values| values.is_empty() || values.contains(v)));
    if default.is_some() || levels.is_some_and(|v| !v.is_empty()) {
        set(item, "reasoning", json!(true));
        set(item, "reasoning_effort_default", json!(default));
    }
}
