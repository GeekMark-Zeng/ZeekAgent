use url::Url;

use crate::binding::Result;
use crate::{Binding, ConfigError, Protocol};

fn literal(name: &str) -> Result<&str> {
    if !name.is_empty()
        && !matches!(name, "." | "..")
        && !name.contains(['/', '\\', '?', '#', '%'])
        && !name.chars().any(|c| c.is_control() || c.is_whitespace())
    {
        Ok(name)
    } else {
        Err(ConfigError::Endpoint)
    }
}

pub(crate) fn append(base: &Url, suffix: &str) -> Result<Url> {
    let mut url = base.clone();
    let prefix = base.path().trim_end_matches('/');
    // Never join a provider-supplied URL or accept authority-changing path syntax.
    if !suffix.starts_with('/')
        || suffix.contains(['?', '#', '\\'])
        || suffix.starts_with("//")
        || suffix.split('/').any(|v| matches!(v, "." | ".."))
    {
        return Err(ConfigError::Endpoint);
    }
    url.set_path(&format!("{prefix}{suffix}"));
    if url.origin() != base.origin() || !url.path().starts_with(&format!("{prefix}/")) {
        return Err(ConfigError::Endpoint);
    }
    Ok(url)
}

// Anthropic deployments accept an API root or a base that already ends
// at its version. Keep every gateway segment and append only to that base.
pub(crate) fn anthropic(base: &Url, path: &str) -> Result<Url> {
    if base.path().trim_end_matches('/').ends_with("/v1") {
        append(base, path)
    } else {
        append(base, &format!("/v1{path}"))
    }
}

pub(super) fn chat(binding: &Binding) -> Result<Url> {
    let def = binding.definition();
    let route = def.route();
    let base = def.base()?;
    let raw = def.as_json();
    let model = binding.model().ok_or(ConfigError::Profile)?.name.as_str();
    let target = |path: &str| append(base, path);
    match route.protocol {
        Protocol::OpenaiChat => match route.id {
            Some("azurechatopenai") => {
                let mut url = target(&format!(
                    "/openai/deployments/{}/chat/completions",
                    literal(model)?
                ))?;
                url.query_pairs_mut().append_pair(
                    "api-version",
                    raw["azure_openai"]["api_version"]
                        .as_str()
                        .ok_or(ConfigError::Definition)?,
                );
                Ok(url)
            }
            Some("chatcloudflareworkersai") => {
                let account = raw["cloudflare"]["account_id"]
                    .as_str()
                    .ok_or(ConfigError::Definition)?;
                target(&format!("/accounts/{account}/ai/v1/chat/completions"))
            }
            Some("chatgroq") => target("/openai/v1/chat/completions"),
            Some("chatwriter") => target("/v1/chat"),
            Some("chatseekrflow") => target("/inference/chat/completions"),
            Some(
                "chatkserve" | "chatgradient" | "chatxinference" | "chatsarvam" | "chatfireworks",
            ) => target("/v1/chat/completions"),
            _ => target("/chat/completions"),
        },
        Protocol::OpenaiResponses => target(if route.id == Some("chatperplexity") {
            "/v1/responses"
        } else {
            "/responses"
        }),
        Protocol::AnthropicMessages => anthropic(base, "/messages"),
        Protocol::CohereChat => target("/v2/chat"),
        Protocol::OllamaChat => target("/api/chat"),
        Protocol::GoogleGenai => {
            let mut url = target(&format!(
                "/v1beta/models/{}:streamGenerateContent",
                literal(model.strip_prefix("models/").unwrap_or(model))?
            ))?;
            url.query_pairs_mut().append_pair("alt", "sse");
            Ok(url)
        }
        Protocol::AnthropicVertex | Protocol::GoogleVertex => {
            let vertex = &raw["vertex"];
            let prop = |key: &str| vertex[key].as_str().ok_or(ConfigError::Definition);
            let google = route.protocol == Protocol::GoogleVertex;
            let (publisher, method) = if google {
                ("google", "streamGenerateContent")
            } else {
                ("anthropic", "streamRawPredict")
            };
            let mut url = target(&format!(
                "/{}/projects/{}/locations/{}/publishers/{publisher}/models/{}:{method}",
                prop("api_version")?,
                prop("project")?,
                prop("location")?,
                literal(model)?
            ))?;
            if google {
                url.query_pairs_mut().append_pair("alt", "sse");
            }
            Ok(url)
        }
        Protocol::WatsonxChat => {
            let config = &raw["watsonx"];
            let mut url = if config["mode"] == "deployment" {
                target(&format!(
                    "/ml/v1/deployments/{}/text/chat_stream",
                    literal(model)?
                ))?
            } else {
                target("/ml/v1/text/chat_stream")?
            };
            url.query_pairs_mut().append_pair(
                "version",
                config["api_version"]
                    .as_str()
                    .ok_or(ConfigError::Definition)?,
            );
            Ok(url)
        }
        Protocol::KineticaSql => target("/chat/completions"),
        Protocol::ContextualGenerate => target("/generate"),
        Protocol::RunpodJobs => target(&format!("/{}/run", literal(model)?)),
        Protocol::KalibrRouter => target("/api/v1/routing/decide"),
        Protocol::OciChat => target("/20231130/actions/chat"),
        Protocol::OciDeployment => target("/predict"),
        Protocol::BedrockConverse => {
            let mut url = base.clone();
            url.path_segments_mut()
                .map_err(|_| ConfigError::Endpoint)?
                .pop_if_empty()
                .extend(["model", model, "converse-stream"]);
            Ok(url)
        }
        Protocol::AppleFoundation | Protocol::Spendguard => Err(ConfigError::Unsupported),
    }
}
