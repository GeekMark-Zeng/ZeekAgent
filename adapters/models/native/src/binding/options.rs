//! Compatibility checks for provider-specific fields on frozen configurations.
//! No SDK, profile file or cloud credential is read during validation.

use std::path::Path;

use serde_json::{Value, json};
use time::{Date, format_description::well_known::Iso8601};

use super::{ConfigError, ModelProfile, Protocol, Result, Route, endpoint};
use crate::catalog::valid_sdk_reference;

pub(super) fn required<'a>(input: &'a Value, key: &str) -> Result<&'a str> {
    optional(input, key)?.ok_or(ConfigError::Definition)
}

pub(super) fn optional<'a>(input: &'a Value, key: &str) -> Result<Option<&'a str>> {
    match &input[key] {
        Value::Null => Ok(None),
        Value::String(v) if !v.trim().is_empty() && !v.chars().any(char::is_control) => Ok(Some(v)),
        _ => Err(ConfigError::Definition),
    }
}

fn allowed(obj: &Value, keys: &[&str]) -> Result<()> {
    check(
        obj.as_object()
            .is_some_and(|v| v.keys().all(|k| keys.contains(&k.as_str()))),
    )
}

fn check(condition: bool) -> Result<()> {
    condition.then_some(()).ok_or(ConfigError::Definition)
}

fn token(text: &str, max: usize, extra: &str) -> bool {
    text.len() <= max
        && text
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_alphanumeric)
        && text
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || extra.contains(char::from(b)))
}

fn hex_id(value: &str) -> bool {
    value.len() == 32
        && value
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn date(value: &str, preview: bool) -> Result<()> {
    let value = if preview {
        value.strip_suffix("-preview").unwrap_or(value)
    } else {
        value
    };
    check(value.len() == 10 && Date::parse(value, &Iso8601::DATE).is_ok())
}

fn profile_path(path: &str) -> bool {
    Path::new(path).is_absolute() || path.starts_with("~/") || path.starts_with("~\\")
}

fn default<'a>(object: &'a mut Value, key: &str, fallback: &str) -> Result<&'a str> {
    if object.get(key).is_none() {
        object[key] = json!(fallback);
    }
    required(object, key)
}

fn identity(config: &Value, route: Route<'_>) -> Result<()> {
    let Some(identity) = config.get("cloud_identity") else {
        return Ok(());
    };
    let mode = required(identity, "mode")?;
    let explicit = optional(identity, "sdk_runtime_ref")?;
    if explicit.is_some_and(|s| !valid_sdk_reference(s)) {
        return Err(ConfigError::Identity);
    }
    let fields: &[&str] = match mode {
        "azure_cli" => &["tenant_id", "scope", "config_path"],
        "azure_client_secret" => &["tenant_id", "client_id", "scope", "authority"],
        "azure_managed_identity" => &["client_id", "scope"],
        "google_adc" => &["config_path"],
        "google_service_account" | "aws_keys" => &[],
        "aws_profile" => &["profile", "config_path", "credentials_path"],
        "databricks_profile" => &["profile", "config_path"],
        "databricks_oauth" => &["client_id"],
        _ => return Err(ConfigError::Identity),
    };
    let matches = match mode.split('_').next() {
        Some("azure") => matches!(
            route.id,
            Some("azurechatopenai" | "azureaichatcompletionsmodel")
        ),
        Some("google") => matches!(
            route.protocol,
            Protocol::AnthropicVertex | Protocol::GoogleVertex
        ),
        Some("aws") => route.protocol == Protocol::BedrockConverse,
        Some("databricks") => route.id == Some("chatdatabricks"),
        _ => false,
    };
    let secret = matches!(
        mode,
        "azure_client_secret" | "google_service_account" | "aws_keys" | "databricks_oauth"
    );
    if !matches || secret != config.get("credential_ref").is_some_and(|v| !v.is_null()) {
        return Err(ConfigError::Identity);
    }
    for name in identity.as_object().ok_or(ConfigError::Identity)?.keys() {
        if !fields.contains(&name.as_str()) && !matches!(name.as_str(), "mode" | "sdk_runtime_ref")
        {
            return Err(ConfigError::Identity);
        }
        if let Some(v) = optional(identity, name)? {
            let valid = match name.as_str() {
                "scope" => {
                    v.starts_with("https://") && v.ends_with("/.default") && endpoint(v).is_ok()
                }
                "authority" => {
                    v.len() > 1 && token(v, 253, ".-") && v.bytes().all(|b| !b.is_ascii_uppercase())
                }
                "config_path" | "credentials_path" => profile_path(v),
                _ => true,
            };
            if !valid {
                return Err(ConfigError::Identity);
            }
        }
    }
    if matches!(mode, "azure_cli" | "azure_client_secret") {
        required(identity, "tenant_id")?;
    }
    if matches!(mode, "azure_client_secret" | "databricks_oauth") {
        required(identity, "client_id")?;
    }
    Ok(())
}

fn cloud(config: &mut Value, profiles: &[ModelProfile]) -> Result<()> {
    if let Some(azure) = config.get("azure_openai") {
        allowed(azure, &["api_version"])?;
        date(required(azure, "api_version")?, true)?;
        check(profiles.iter().all(|m| {
            !matches!(m.name.as_str(), "." | "..")
                && !m.name.contains(['/', '\\', '?', '#', '%'])
                && !m.name.chars().any(char::is_whitespace)
        }))?;
    }
    if let Some(vertex) = config.get_mut("vertex") {
        allowed(vertex, &["project", "location", "api_version"])?;
        check(token(required(vertex, "project")?, 128, "._:-"))?;
        let location = required(vertex, "location")?;
        check(token(location, 63, "-") && !location.bytes().any(|b| b.is_ascii_uppercase()))?;
        check(matches!(
            default(vertex, "api_version", "v1")?,
            "v1" | "v1beta1"
        ))?;
        check(profiles.iter().all(|m| token(&m.name, 256, "._@:-")))?;
    }
    if let Some(bedrock) = config.get("bedrock") {
        allowed(bedrock, &["region", "base_model_id"])?;
        let mut parts = required(bedrock, "region")?.split('-');
        let Some(first) = parts.next() else {
            return Err(ConfigError::Definition);
        };
        let Some(last) = parts.next_back() else {
            return Err(ConfigError::Definition);
        };
        let middle = parts.collect::<Vec<_>>();
        check(
            first.len() == 2
                && first.bytes().all(|b| b.is_ascii_lowercase())
                && !last.is_empty()
                && last.bytes().all(|b| b.is_ascii_digit())
                && !middle.is_empty()
                && middle.iter().all(|s| {
                    !s.is_empty()
                        && s.bytes()
                            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
                }),
        )?;
        optional(bedrock, "base_model_id")?;
        check(profiles.iter().all(|m| {
            token(&m.name, 2048, ":/._-") && !m.name.split('/').any(|v| matches!(v, "." | ".."))
        }))?;
    }
    if let Some(watson) = config.get_mut("watsonx") {
        allowed(
            watson,
            &[
                "api_version",
                "project_id",
                "space_id",
                "mode",
                "auth_mode",
                "iam_url",
            ],
        )?;
        date(required(watson, "api_version")?, false)?;
        check(
            optional(watson, "project_id")?.is_some() != optional(watson, "space_id")?.is_some(),
        )?;
        match default(watson, "mode", "foundation")? {
            "deployment" => check(profiles.iter().all(|m| token(&m.name, 128, "._-")))?,
            "foundation" => {}
            _ => return Err(ConfigError::Definition),
        }
        check(matches!(
            default(watson, "auth_mode", "iam_api_key")?,
            "iam_api_key" | "bearer"
        ))?;
        endpoint(default(
            watson,
            "iam_url",
            "https://iam.cloud.ibm.com/identity/token",
        )?)?;
    }
    let explicit = !config["credential_ref"].is_null();
    if let Some(oci) = config.get_mut("oci") {
        allowed(
            oci,
            &[
                "compartment_id",
                "dialect",
                "auth_mode",
                "config_file",
                "profile",
            ],
        )?;
        required(oci, "compartment_id")?;
        check(matches!(
            default(oci, "dialect", "generic")?,
            "generic" | "cohere" | "google" | "openai" | "meta"
        ))?;
        default(oci, "profile", "DEFAULT")?;
        match default(oci, "auth_mode", "api_key")? {
            "profile" => check(!explicit && profile_path(required(oci, "config_file")?))?,
            "security_token" | "api_key" => check(optional(oci, "config_file")?.is_none())?,
            _ => return Err(ConfigError::Definition),
        }
    }
    Ok(())
}

fn wrappers(raw: &Value) -> Result<()> {
    if let Some(guard) = raw.get("spendguard") {
        let fields = [
            "model_ref",
            "tenant_id",
            "socket_path",
            "budget_id",
            "window_instance_id",
            "claim_amount_atomic",
            "unit",
            "pricing",
        ];
        allowed(guard, &fields)?;
        for name in &fields[..6] {
            required(guard, name)?;
        }
        let amount = required(guard, "claim_amount_atomic")?;
        check(
            amount.len() <= 30
                && !amount.starts_with('0')
                && amount.bytes().all(|b| b.is_ascii_digit())
                && guard["unit"].is_object()
                && guard["pricing"].is_object()
                && required(guard, "socket_path")?.starts_with('/'),
        )?;
    }
    if let Some(kalibr) = raw.get("kalibr") {
        allowed(kalibr, &["tenant_id", "goal", "paths"])?;
        required(kalibr, "goal")?;
        required(kalibr, "tenant_id")?;
        let options = kalibr["paths"].as_object().ok_or(ConfigError::Definition)?;
        check(
            (1..=8).contains(&options.len())
                && options.iter().all(|(k, v)| {
                    !k.trim().is_empty() && v.as_str().is_some_and(|s| !s.trim().is_empty())
                }),
        )?;
    }
    Ok(())
}

pub(super) fn validate(raw: &mut Value, route: Route<'_>, profiles: &[ModelProfile]) -> Result<()> {
    let info = match route.id {
        Some("azurechatopenai") => Some("azure_openai"),
        Some("1claw") => Some("shroud"),
        Some("chatcloudflareworkersai") => Some("cloudflare"),
        Some("chatwatsonx") => Some("watsonx"),
        Some("chatocigenerativeai" | "chatocimodeldeployment") => Some("oci"),
        Some("chatkalibr") => Some("kalibr"),
        Some("spendguardchatmodel") => Some("spendguard"),
        Some("chatbedrock") => Some("bedrock"),
        Some("chatvertexai" | "chatanthropicvertex") => Some("vertex"),
        Some("chatabso") => Some("abso"),
        _ => None,
    };
    for key in [
        "azure_openai",
        "shroud",
        "cloudflare",
        "watsonx",
        "oci",
        "kalibr",
        "spendguard",
        "bedrock",
        "vertex",
        "abso",
    ] {
        check(raw.get(key).is_some() == (info == Some(key)))?;
    }
    identity(raw, route)?;
    cloud(raw, profiles)?;
    wrappers(raw)?;
    if let Some(shroud) = raw.get("shroud") {
        allowed(shroud, &["agent_id", "upstream_provider"])?;
        check(
            token(required(shroud, "agent_id")?, 256, "._-")
                && token(required(shroud, "upstream_provider")?, 64, "._-"),
        )?;
    }
    if let Some(cf) = raw.get("cloudflare") {
        allowed(cf, &["account_id"])?;
        check(hex_id(required(cf, "account_id")?))?;
    }
    if let Some(abso) = raw.get("abso") {
        allowed(abso, &["fast_model", "slow_model"])?;
        required(abso, "fast_model")?;
        required(abso, "slow_model")?;
    }
    if route.protocol == Protocol::AppleFoundation {
        check(profiles.iter().all(|p| p.name == "system"))?;
    }
    if route.protocol == Protocol::RunpodJobs {
        check(profiles.iter().all(|p| {
            p.name.len() <= 200
                && p.name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-_".contains(&b))
        }))?;
    }
    Ok(())
}
