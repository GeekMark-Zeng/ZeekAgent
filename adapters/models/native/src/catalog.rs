//! Source catalog and legacy route requirements. These describe the compatibility surface.
//! Membership is not evidence of live support or authority to send a request.

use std::collections::{BTreeMap, BTreeSet};
use std::sync::OnceLock;

use serde::{Deserialize, Serialize};

use crate::Protocol;

const DEFINITIONS: &str =
    include_str!("../../../../resources/providers/provider_integrations.json");
const BUNDLED: &str = include_str!("../../../../resources/providers/bundled-provider-sdks.json");
const CORE: &str = include_str!("../../../../resources/providers/core-sdk-routes.json");

#[derive(Debug, thiserror::Error, Clone, Copy, PartialEq, Eq)]
pub enum CatalogError {
    #[error("invalid compiled integration catalog")]
    Invalid,
    #[error("unknown integration or protocol selection")]
    Unsupported,
    #[error("invalid legacy provider runtime binding")]
    Runtime,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum IntegrationKind {
    Protocol,
    NativeSdk,
    Alias,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Integration {
    pub id: String,
    pub name: String,
    pub built_in: bool,
    pub kind: IntegrationKind,
    pub package: String,
    pub import_path: String,
    pub documentation_url: String,
    pub implementation_status: String,
    pub supported_protocols: Vec<Protocol>,
    pub default_base_urls: BTreeMap<Protocol, String>,
    pub alias_of: Option<String>,
    pub constraints: Vec<String>,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Integrations {
    pub revision: String,
    pub source_url: String,
    pub items: Vec<Integration>,
}

#[derive(Debug)]
pub struct Catalog {
    definitions: Integrations,
    bundled: BTreeSet<String>,
    core_routes: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Copy, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum AuthScheme {
    AuthorizationBearer,
    AuthorizationRaw,
    ApiKey,
    XApiKey,
    GoogleKey,
    SubscriptionKey,
    ShroudAgent,
    CloudIdentity,
    Oci,
    Watsonx,
    Local,
}

#[derive(Debug, Clone, Copy, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Discovery {
    ExplicitOnly,
    List,
    FoundationOnly,
    System,
}

/// An unavailable local capability is never replaced by a remote model.
#[derive(Debug, Clone, Copy, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Restriction {
    AppleFoundation,
    SpendGuard,
    AzureCli,
}

impl Restriction {
    pub fn message(self) -> &'static str {
        match self {
            Self::AppleFoundation => {
                "Apple Foundation Models requires a verified macOS 26+ Apple Silicon bridge."
            }
            Self::SpendGuard => {
                "SpendGuard requires its authorized Unix sidecar and verified settlement protocol."
            }
            Self::AzureCli => concat!(
                "Azure CLI sign-in is disabled. This build cannot verify ",
                "the CLI and its modules. Select another Azure identity."
            ),
        }
    }
}

#[derive(Debug, Clone, Copy, Serialize)]
pub struct Route<'a> {
    pub id: Option<&'a str>,
    pub protocol: Protocol,
    pub kind: Option<IntegrationKind>,
    pub bundled: bool,
    pub legacy_worker_required: bool,
    pub default_url: Option<&'a str>,
    pub alias_of: Option<&'a str>,
    pub auth: AuthScheme,
    pub optional_cloud_identity: bool,
    pub discovery: Discovery,
    pub json_mode: bool,
    pub native_schema: bool,
    pub forced_tools: bool,
}

impl Catalog {
    pub fn builtin() -> Result<&'static Self, CatalogError> {
        static INSTANCE: OnceLock<Result<Catalog, CatalogError>> = OnceLock::new();
        INSTANCE
            .get_or_init(Self::load)
            .as_ref()
            .map_err(|err| *err)
    }

    fn load() -> Result<Self, CatalogError> {
        let definitions: Integrations =
            serde_json::from_str(DEFINITIONS).map_err(|_| CatalogError::Invalid)?;
        let bundled: Vec<String> =
            serde_json::from_str(BUNDLED).map_err(|_| CatalogError::Invalid)?;
        let bundled_count = bundled.len();
        let bundled: BTreeSet<_> = bundled.into_iter().collect();
        let core_routes: BTreeMap<String, String> =
            serde_json::from_str(CORE).map_err(|_| CatalogError::Invalid)?;
        let indexes: BTreeMap<_, _> = definitions.items.iter().map(|v| (&v.id, v)).collect();
        if indexes.len() != definitions.items.len()
            || bundled_count != bundled.len()
            || bundled
                .iter()
                .chain(core_routes.keys())
                .any(|id| !indexes.contains_key(id))
        {
            return Err(CatalogError::Invalid);
        }
        for item in &definitions.items {
            let protocols: BTreeSet<_> = item.supported_protocols.iter().copied().collect();
            if !item.built_in
                || protocols.len() != item.supported_protocols.len()
                || (item.implementation_status == "available") == protocols.is_empty()
                || item
                    .default_base_urls
                    .keys()
                    .any(|k| !protocols.contains(k))
                || (item.alias_of.is_some() != (item.kind == IntegrationKind::Alias))
            {
                return Err(CatalogError::Invalid);
            }
            if let Some(alias) = &item.alias_of {
                let target = indexes.get(alias).ok_or(CatalogError::Invalid)?;
                if target.alias_of.is_some()
                    || protocols
                        .iter()
                        .any(|p| !target.supported_protocols.contains(p))
                {
                    return Err(CatalogError::Invalid);
                }
            }
        }
        Ok(Self {
            definitions,
            bundled,
            core_routes,
        })
    }

    pub fn definitions(&self) -> &Integrations {
        &self.definitions
    }

    pub fn routes(&self) -> impl Iterator<Item = Route<'_>> {
        self.definitions.items.iter().flat_map(move |source| {
            source
                .supported_protocols
                .iter()
                .map(move |p| self.describe(Some(source), *p))
        })
    }

    pub fn resolve(&self, id: Option<&str>, protocol: Protocol) -> Result<Route<'_>, CatalogError> {
        let Some(id) = id else {
            return match protocol {
                Protocol::OpenaiChat | Protocol::OpenaiResponses | Protocol::AnthropicMessages => {
                    Ok(self.describe(None, protocol))
                }
                _ => Err(CatalogError::Unsupported),
            };
        };
        let source = self
            .definitions
            .items
            .iter()
            .find(|v| v.id == id && v.supported_protocols.contains(&protocol))
            .ok_or(CatalogError::Unsupported)?;
        Ok(self.describe(Some(source), protocol))
    }

    fn describe<'a>(&self, source: Option<&'a Integration>, protocol: Protocol) -> Route<'a> {
        use Protocol::*;
        let id = source.map(|v| v.id.as_str());
        let key = id.unwrap_or_default();
        let auth = match (key, protocol) {
            ("azurechatopenai", _) => AuthScheme::ApiKey,
            ("chatsarvam", _) => AuthScheme::SubscriptionKey,
            ("chatseekrflow", _) => AuthScheme::AuthorizationRaw,
            ("1claw", _) => AuthScheme::ShroudAgent,
            (_, AnthropicMessages | KalibrRouter) => AuthScheme::XApiKey,
            (_, GoogleGenai) => AuthScheme::GoogleKey,
            (_, GoogleVertex | AnthropicVertex | BedrockConverse) => AuthScheme::CloudIdentity,
            (_, OciChat | OciDeployment) => AuthScheme::Oci,
            (_, WatsonxChat) => AuthScheme::Watsonx,
            (_, AppleFoundation | Spendguard) => AuthScheme::Local,
            _ => AuthScheme::AuthorizationBearer,
        };
        let discovery = match protocol {
            AppleFoundation => Discovery::System,
            WatsonxChat => Discovery::FoundationOnly,
            OciChat | OciDeployment | Spendguard | KalibrRouter | RunpodJobs | KineticaSql
            | ContextualGenerate | AnthropicVertex | GoogleVertex | BedrockConverse => {
                Discovery::ExplicitOnly
            }
            _ if key == "azurechatopenai" => Discovery::ExplicitOnly,
            _ => Discovery::List,
        };
        Route {
            id,
            protocol,
            auth,
            discovery,
            kind: source.map(|v| v.kind),
            bundled: self.bundled.contains(key),
            legacy_worker_required: id.is_some() && !self.core_routes.contains_key(key),
            default_url: source
                .and_then(|v| v.default_base_urls.get(&protocol))
                .map(String::as_str),
            alias_of: source.and_then(|v| v.alias_of.as_deref()),
            optional_cloud_identity: matches!(
                key,
                "azurechatopenai" | "azureaichatcompletionsmodel" | "chatdatabricks"
            ),
            json_mode: protocol == OpenaiChat
                && matches!(
                    key,
                    "chatopenai"
                        | "azurechatopenai"
                        | "chatdeepseek"
                        | "chatgroq"
                        | "chatmistralai"
                        | "chatfireworks"
                        | "chattogether"
                        | "chatxai"
                ),
            native_schema: id.is_none()
                || matches!(
                    key,
                    "chatopenai"
                        | "azurechatopenai"
                        | "chatanthropic"
                        | "chatanthropictools"
                        | "chatgooglegenerativeai"
                        | "chatvertexai"
                        | "chatanthropicvertex"
                        | "chatollama"
                        | "chatgroq"
                        | "chatxai"
                        | "chatfireworks"
                        | "chattogether"
                        | "chatcohere"
                        | "chatbedrock"
                        | "chatocigenerativeai"
                        | "chatocimodeldeployment"
                )
                || (protocol == OpenaiResponses && key == "chatperplexity"),
            forced_tools: matches!(key, "chatopenai" | "azurechatopenai" | "chatbedrock"),
        }
    }
}

impl Route<'_> {
    pub fn restriction(&self) -> Option<Restriction> {
        match self.protocol {
            Protocol::AppleFoundation => Some(Restriction::AppleFoundation),
            Protocol::Spendguard => Some(Restriction::SpendGuard),
            _ => None,
        }
    }

    /// An explicitly selected profile may use a compatible schema binding. This
    /// does not opt in to automatic schema requests for all compatible hosts.
    pub fn accepts_explicit_schema(&self) -> bool {
        self.native_schema
            || self.protocol == Protocol::OpenaiChat
                && self.kind == Some(IntegrationKind::NativeSdk)
    }

    /// This checks the source configuration only. It never loads an SDK or grants execution.
    pub fn validate_legacy_runtime(&self, sdk: Option<&str>) -> Result<(), CatalogError> {
        if let Some(sdk) = sdk {
            if self.id.is_none() || !valid_sdk_reference(sdk) {
                return Err(CatalogError::Runtime);
            }
        } else if self.legacy_worker_required {
            return Err(CatalogError::Runtime);
        }
        Ok(())
    }
}

pub(crate) fn valid_sdk_reference(value: &str) -> bool {
    value.strip_prefix("sdk_").is_some_and(|s| {
        s.len() == 64
            && s.bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    })
}
