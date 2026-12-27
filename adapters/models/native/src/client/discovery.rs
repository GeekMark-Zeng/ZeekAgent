//! Every page is authorized independently against the original catalog endpoint.
//! No discovered entry becomes executable until the user creates a concrete profile.
use std::collections::{BTreeMap, BTreeSet};

mod metadata;
mod reference;

use serde_json::{Value, json};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

use super::{
    Authority, Cancellation, Client, Failure, Invocation, Outcome, Purpose, Receipt, RequestError,
    Result, Url, transfer::Operation,
};
use crate::{
    ConfigError, Protocol, ProviderDefinition,
    catalog::Discovery,
    payload::target::{anthropic, append},
};

pub struct Listing {
    pub models: Vec<Value>,
    pub receipts: Vec<Receipt>,
}

fn endpoint(def: &ProviderDefinition, page: u32, cursor: Option<&str>) -> Option<Url> {
    let base = def.base().ok()?;
    let route = def.route();
    let raw = def.as_json();
    let mut url = match route.id {
        Some("chatcloudflareworkersai") => {
            let account = raw["cloudflare"]["account_id"].as_str()?;
            let mut url = append(base, &format!("/accounts/{account}/ai/models/search")).ok()?;
            url.query_pairs_mut()
                .append_pair("page", &page.to_string())
                .append_pair("per_page", "100");
            return Some(url);
        }
        Some("chatgroq") => append(base, "/openai/v1/models"),
        Some("chatsarvam" | "chatwriter" | "chatgradient" | "chatkserve" | "chatxinference") => {
            append(base, "/v1/models")
        }
        Some("chatseekrflow") => append(base, "/flow/pt-models"),
        _ if route.protocol == Protocol::AnthropicMessages => anthropic(base, "/models"),
        _ => append(
            base,
            match route.protocol {
                Protocol::GoogleGenai => "/v1beta/models",
                Protocol::OllamaChat => "/api/tags",
                Protocol::CohereChat => "/v1/models",
                Protocol::WatsonxChat => "/ml/v1/foundation_model_specs",
                _ => "/models",
            },
        ),
    }
    .ok()?;
    let key = match route.protocol {
        Protocol::WatsonxChat => {
            let version = raw["watsonx"]["api_version"].as_str()?;
            if let Some(next) = cursor {
                let resolved = url.join(next).ok()?;
                if resolved.origin() != url.origin()
                    || resolved.path() != url.path()
                    || !resolved.username().is_empty()
                    || resolved.password().is_some()
                    || resolved.fragment().is_some()
                {
                    return None;
                }
                let mut seen = BTreeSet::new();
                for (name, value) in resolved.query_pairs() {
                    if !seen.insert(name.to_string()) {
                        return None;
                    }
                    match name.as_ref() {
                        "version" if value == version => (),
                        "limit" if value.parse::<u32>().is_ok_and(|n| (1..=1000).contains(&n)) => {}
                        "start" if !value.is_empty() => (),
                        _ => return None,
                    }
                }
                return seen.contains("version").then_some(resolved);
            }
            url.query_pairs_mut()
                .append_pair("version", version)
                .append_pair("limit", "100");
            return Some(url);
        }
        Protocol::GoogleGenai => {
            url.query_pairs_mut().append_pair("pageSize", "100");
            "pageToken"
        }
        Protocol::CohereChat => {
            url.query_pairs_mut()
                .append_pair("endpoint", "chat")
                .append_pair("page_size", "100");
            "page_token"
        }
        Protocol::AnthropicMessages => "after_id",
        _ => "after",
    };
    if let Some(value) = cursor {
        url.query_pairs_mut().append_pair(key, value);
    }
    Some(url)
}

fn identifier(value: &Value) -> Option<&str> {
    value
        .as_str()
        .filter(|s| !s.trim().is_empty() && s.len() <= 4096 && !s.chars().any(char::is_control))
}

fn text_list(value: &Value) -> Option<&Vec<Value>> {
    value
        .as_array()
        .filter(|items| items.iter().all(|v| identifier(v).is_some()))
}

fn created_at(value: &Value) -> Option<String> {
    let parsed = if let Some(unix) = value.as_i64() {
        if unix.unsigned_abs() > 20_000_000_000 {
            OffsetDateTime::from_unix_timestamp_nanos(i128::from(unix) * 1_000_000).ok()?
        } else {
            OffsetDateTime::from_unix_timestamp(unix).ok()?
        }
    } else {
        OffsetDateTime::parse(value.as_str()?, &Rfc3339).ok()?
    };
    parsed.format(&Rfc3339).ok()
}

fn positive(value: &Value) -> Option<u64> {
    value
        .as_u64()
        .filter(|n| (1..=9_007_199_254_740_991).contains(n))
}

fn observe(def: &ProviderDefinition, row: &Value) -> Option<Value> {
    let route = def.route();
    let name = match route.protocol {
        Protocol::WatsonxChat => identifier(&row["model_id"]),
        Protocol::OllamaChat => identifier(&row["model"]).or_else(|| identifier(&row["name"])),
        Protocol::GoogleGenai | Protocol::CohereChat => identifier(&row["name"]),
        _ if route.id == Some("chatcloudflareworkersai") => identifier(&row["name"]),
        _ => identifier(&row["id"]),
    }?;
    let mut item = json!({
        "kind":"discovered","name":name,"display_name":null,"created_at":null,
        "metadata_sources":[],"capability_source":"discovered","source":"provider",
    });
    item["created_at"] =
        json!(created_at(&row["created_at"]).or_else(|| created_at(&row["created"])));
    let capacity = match route.id {
        Some("chatgroq") => Some("context_window"),
        Some("chatmistralai") => Some("max_context_length"),
        Some("chatopenrouter") => Some("context_length"),
        _ => None,
    };
    if let Some(n) = capacity.and_then(|key| positive(&row[key])) {
        item["context_window_tokens"] = json!(n);
        item["context_window_kind"] = json!("shared");
    }
    match route.protocol {
        Protocol::AnthropicMessages => {
            item["display_name"] = json!(identifier(&row["display_name"]));
            item["max_input_tokens"] = json!(positive(&row["max_input_tokens"]));
            item["max_output_tokens"] = json!(positive(&row["max_tokens"]));
            for (target, key) in [
                ("vision", "image_input"),
                ("structured_output", "structured_outputs"),
                ("reasoning", "thinking"),
            ] {
                item[target] = json!(row["capabilities"][key]["supported"].as_bool());
            }
            let effort = &row["capabilities"]["effort"];
            if effort["supported"] == true {
                item["reasoning_effort_levels"] = json!(
                    ["low", "medium", "high", "xhigh", "max"]
                        .into_iter()
                        .filter(|key| effort[*key]["supported"] == true)
                        .collect::<Vec<_>>()
                );
            }
        }
        Protocol::GoogleGenai => {
            item["display_name"] = json!(identifier(&row["displayName"]));
            item["max_input_tokens"] = json!(positive(&row["inputTokenLimit"]));
            item["max_output_tokens"] = json!(positive(&row["outputTokenLimit"]));
            item["reasoning"] = json!(row["thinking"].as_bool());
        }
        Protocol::WatsonxChat => item["display_name"] = json!(identifier(&row["label"])),
        _ if matches!(route.id, Some("chatwriter" | "chatseekrflow")) => {
            item["display_name"] = json!(identifier(&row["name"]))
        }
        _ if route.id == Some("chatmistralai") => {
            item["vision"] = json!(row["capabilities"]["vision"].as_bool());
            item["tool_calling"] = json!(row["capabilities"]["function_calling"].as_bool());
        }
        _ if route.id == Some("chatopenrouter") => {
            item["max_output_tokens"] =
                json!(positive(&row["top_provider"]["max_completion_tokens"]));
            for direction in ["input_modalities", "output_modalities"] {
                if let Some(values) = text_list(&row["architecture"][direction]) {
                    item[direction] = json!(values);
                    if direction == "input_modalities" {
                        item["vision"] = json!(values.iter().any(|v| v == "image"));
                    }
                }
            }
            if let Some(values) = text_list(&row["supported_parameters"]) {
                let contains = |key: &str| values.iter().any(|v| v == key);
                item["tool_calling"] = json!(contains("tools"));
                item["structured_output"] = json!(contains("structured_outputs"));
                item["reasoning"] = json!(contains("reasoning") || contains("reasoning_effort"));
            }
        }
        _ => (),
    }
    metadata::fill(row, &mut item);
    if item["max_input_tokens"].is_u64() && item["context_window_tokens"].is_null() {
        item["context_window_tokens"] = item["max_input_tokens"].clone();
        item["context_window_kind"] = json!("input");
    }
    let mut fields = Vec::new();
    for key in [
        "context_window_tokens",
        "context_window_kind",
        "max_input_tokens",
        "max_output_tokens",
        "vision",
        "tool_calling",
        "structured_output",
        "reasoning",
        "reasoning_effort_levels",
        "reasoning_effort_default",
        "image_media_types",
        "input_modalities",
        "output_modalities",
    ] {
        if item[key].is_null() {
            item[key] = Value::Null;
        } else {
            fields.push(key);
        }
    }
    if !fields.is_empty() {
        item["metadata_sources"] = json!([{"kind":"provider","label":"Provider model API","version":null,"fields":fields}]);
    }
    reference::enrich(def, name, &mut item);
    Some(item)
}

fn next_token(value: &Value) -> Option<Option<String>> {
    if value.is_null() || value == "" {
        return Some(None);
    }
    Some(Some(identifier(value)?.to_owned()))
}

fn page(
    def: &ProviderDefinition,
    raw: &Value,
    number: u32,
) -> Option<(Vec<Value>, Option<String>)> {
    let route = def.route();
    let cloudflare = route.id == Some("chatcloudflareworkersai");
    if !raw["error"].is_null() {
        return None;
    }
    let data = match route.protocol {
        Protocol::GoogleGenai | Protocol::CohereChat | Protocol::OllamaChat => &raw["models"],
        Protocol::WatsonxChat => &raw["resources"],
        _ if cloudflare => &raw["result"],
        _ if route.id == Some("chatwriter") => &raw["models"],
        _ => &raw["data"],
    }
    .as_array()?;
    let next = match route.protocol {
        Protocol::GoogleGenai => next_token(&raw["nextPageToken"])?,
        Protocol::CohereChat => next_token(&raw["next_page_token"])?,
        Protocol::WatsonxChat => next_token(&raw["next"]["href"])?,
        Protocol::OllamaChat => None,
        _ if cloudflare => {
            if raw["success"] != true
                || (!raw["errors"].is_null() && !raw["errors"].as_array()?.is_empty())
            {
                return None;
            }
            let info = &raw["result_info"];
            if !info.is_null() && !info.is_object()
                || info.get("page").is_some_and(|v| v != number)
                || info.get("count").is_some_and(|v| v != data.len())
            {
                return None;
            }
            let last = if info.get("total_pages").is_some() {
                Some(info["total_pages"].as_u64()?)
            } else {
                None
            };
            if data.is_empty() {
                if last.is_some_and(|n| n > number as u64) {
                    return None;
                }
                None
            } else if last.is_some_and(|n| n < number as u64) {
                return None;
            } else if last == Some(number as u64) {
                None
            } else {
                Some((number + 1).to_string())
            }
        }
        _ => {
            let more = &raw["has_more"];
            if more == true
                || (more.is_null()
                    && route.protocol == Protocol::AnthropicMessages
                    && !raw["last_id"].is_null()
                    && raw["last_id"] != "")
            {
                let key = if route.protocol == Protocol::AnthropicMessages {
                    identifier(&raw["last_id"])?
                } else {
                    identifier(&raw["last_id"]).or_else(|| identifier(&data.last()?["id"]))?
                };
                Some(key.to_owned())
            } else if !more.is_null() && more != false {
                return None;
            } else {
                None
            }
        }
    };
    if next.is_some() && data.is_empty() {
        return None;
    }
    Some((
        data.iter()
            .map(|row| observe(def, row))
            .collect::<Option<Vec<_>>>()?,
        next,
    ))
}

impl<A: Authority> Client<A> {
    pub async fn discover(
        &self,
        invocation: &Invocation,
        cancel: &Cancellation,
    ) -> Result<Listing> {
        invocation.validate(&self.binding)?;
        let def = self.binding.definition();
        let route = def.route();
        if matches!(route.discovery, Discovery::ExplicitOnly | Discovery::System)
            || route.discovery == Discovery::FoundationOnly
                && def.as_json()["watsonx"]["mode"] == "deployment"
        {
            return Err(ConfigError::Unsupported.into());
        }
        let mut models = BTreeMap::new();
        let mut visited = BTreeSet::new();
        let mut receipts = Vec::new();
        let mut cursor: Option<String> = None;
        let pages = if route.protocol == Protocol::WatsonxChat {
            1_000
        } else {
            10_000
        };
        let mut bytes = 0;
        for ordinal in 0..pages {
            let target =
                endpoint(def, ordinal + 1, cursor.as_deref()).ok_or(ConfigError::Endpoint)?;
            if !visited.insert(target.as_str().to_owned()) {
                return Err(ConfigError::Endpoint.into());
            }
            let op = Operation {
                purpose: Purpose::Discovery,
                ordinal,
                method: reqwest::Method::GET,
                target,
                body: Vec::new(),
                accept: "application/json",
            };
            let (raw, receipt) = self
                .submit(invocation, op, cancel)
                .await?
                .document(cancel)
                .await?;
            let invalid = || receipt.error(Outcome::Received, Failure::InvalidResponse);
            bytes += receipt.body_bytes;
            if bytes > self.limits.max_bytes as u64 {
                return Err(receipt.error(Outcome::Received, Failure::Limit));
            }
            let (items, next) = page(def, &raw, ordinal + 1).ok_or_else(invalid)?;
            for item in items {
                let name = identifier(&item["name"]).ok_or_else(invalid)?.to_owned();
                if models.insert(name, item).is_some() {
                    return Err(invalid());
                }
                if models.len() > 10_000 {
                    return Err(receipt.error(Outcome::Received, Failure::Limit));
                }
            }
            receipts.push(receipt);
            cursor = next;
            if cursor.is_none() {
                return Ok(Listing {
                    models: models.into_values().collect(),
                    receipts,
                });
            }
        }
        Err(RequestError::new(Outcome::Received, Failure::Limit))
    }
}
