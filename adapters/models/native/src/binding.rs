//! A validated, immutable provider configuration. Secrets never enter a binding or a prompt.

mod options;

use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use url::Url;

use crate::catalog::{Catalog, CatalogError, Route};
use crate::{ModelProfile, Protocol};

#[derive(Clone, Copy, Debug, PartialEq, Eq, thiserror::Error)]
pub enum ConfigError {
    #[error(transparent)]
    Catalog(#[from] CatalogError),
    #[error("invalid provider configuration")]
    Definition,
    #[error("invalid or ambiguous provider endpoint")]
    Endpoint,
    #[error("provider and identity options are inconsistent")]
    Identity,
    #[error("invalid, missing or duplicate model profile")]
    Profile,
    #[error("unsupported capability on the selected provider and model")]
    Capability,
    #[error("no native adapter is available for this provider operation")]
    Unsupported,
}

pub(crate) type Result<T> = std::result::Result<T, ConfigError>;

pub(crate) fn valid_ref(value: &str) -> bool {
    !value.trim().is_empty() && value.chars().count() <= 256 && !value.chars().any(char::is_control)
}

pub(crate) fn endpoint(raw: &str) -> Result<Url> {
    let invalid = || ConfigError::Endpoint;
    let (_, rest) = raw.split_once("://").ok_or_else(invalid)?;
    let (authority, path) = rest.split_once('/').unwrap_or((rest, ""));
    if authority.is_empty()
        || authority.contains(['@', '%'])
        || raw.contains(['?', '#', '\\'])
        || raw.chars().any(|v| v.is_control() || v.is_whitespace())
        || path.split('/').any(|s| matches!(s, "." | ".."))
    {
        return Err(invalid());
    }
    let lower = path.to_ascii_lowercase();
    if ["%2e", "%2f", "%5c", "%25", "%00"]
        .iter()
        .any(|s| lower.contains(s))
    {
        return Err(invalid());
    }
    let url = Url::parse(raw).map_err(|_| invalid())?;
    if !matches!(url.scheme(), "http" | "https")
        || !url.has_host()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.port() == Some(0)
        || url.cannot_be_a_base()
    {
        return Err(invalid());
    }
    Ok(url)
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EmbeddingProfile {
    pub base_url: String,
    pub model: String,
    pub dimensions: u32,
    #[serde(default)]
    pub request_dimensions: Option<u32>,
    #[serde(default)]
    pub credential_ref: Option<String>,
}

/// Parsed once before admission. No defaults are inferred from a provider SDK.
#[derive(Clone)]
pub struct ProviderDefinition {
    raw: Value,
    route: Route<'static>,
    profiles: Vec<ModelProfile>,
    embedding: Option<EmbeddingProfile>,
    base: Option<Url>,
}

impl ProviderDefinition {
    pub fn parse(value: &Value) -> Result<Self> {
        let mut raw = value.clone();
        let obj = raw.as_object_mut().ok_or(ConfigError::Definition)?;
        let allowed = [
            "name",
            "protocol",
            "integration_id",
            "sdk_runtime_ref",
            "base_url",
            "azure_openai",
            "shroud",
            "cloudflare",
            "credential_ref",
            "watsonx",
            "oci",
            "cloud_identity",
            "kalibr",
            "spendguard",
            "bedrock",
            "vertex",
            "abso",
            "model_profiles",
            "embedding_profile",
            "fallback_model_refs",
        ];
        if obj.keys().any(|key| !allowed.contains(&key.as_str())) {
            return Err(ConfigError::Definition);
        }
        let name = options::required(value, "name")?;
        let protocol =
            Protocol::deserialize(&value["protocol"]).map_err(|_| ConfigError::Definition)?;
        let id = options::optional(value, "integration_id")?;
        let sdk = options::optional(value, "sdk_runtime_ref")?;
        let route = Catalog::builtin()?.resolve(id, protocol)?;
        if let Some(sdk) = sdk {
            route.validate_legacy_runtime(Some(sdk))?;
        }
        let credential = options::optional(value, "credential_ref")?;
        if credential.is_some_and(|s| !valid_ref(s)) || name.contains('/') {
            return Err(ConfigError::Definition);
        }

        let base_url = options::required(value, "base_url")?;
        let base = match protocol {
            Protocol::Spendguard if credential.is_none() && base_url == "local://spendguard" => {
                None
            }
            Protocol::AppleFoundation
                if credential.is_none() && base_url == "local://apple-foundation-models" =>
            {
                None
            }
            Protocol::AppleFoundation | Protocol::Spendguard => return Err(ConfigError::Endpoint),
            _ => Some(endpoint(base_url)?),
        };
        obj.insert(
            "base_url".into(),
            Value::String(base_url.trim_end_matches('/').into()),
        );
        let profiles = Vec::<ModelProfile>::deserialize(&value["model_profiles"])
            .map_err(|_| ConfigError::Profile)?;
        let mut names = BTreeSet::new();
        if profiles
            .iter()
            .any(|p| !p.is_valid() || !names.insert(p.name.as_str()))
        {
            return Err(ConfigError::Profile);
        }
        obj.insert(
            "model_profiles".into(),
            serde_json::to_value(&profiles).map_err(|_| ConfigError::Profile)?,
        );
        let mut embedding = Option::<EmbeddingProfile>::deserialize(&value["embedding_profile"])
            .map_err(|_| ConfigError::Profile)?;
        if let Some(e) = &mut embedding {
            endpoint(&e.base_url)?;
            if e.dimensions == 0
                || e.request_dimensions.is_some_and(|n| n != e.dimensions)
                || e.model.trim().is_empty()
                || e.credential_ref.as_deref().is_some_and(|s| !valid_ref(s))
            {
                return Err(ConfigError::Profile);
            }
            e.base_url = e.base_url.trim_end_matches('/').into();
        }
        obj.insert(
            "embedding_profile".into(),
            serde_json::to_value(&embedding).map_err(|_| ConfigError::Profile)?,
        );
        if !obj
            .entry("fallback_model_refs")
            .or_insert_with(|| Value::Array(Vec::new()))
            .as_array()
            .is_some_and(|a| {
                a.iter()
                    .all(|s| s.as_str().is_some_and(|v| !v.trim().is_empty()))
            })
        {
            return Err(ConfigError::Definition);
        }
        obj.entry("credential_ref").or_insert(Value::Null);
        obj.retain(|key, value| {
            !value.is_null() || matches!(key.as_str(), "credential_ref" | "embedding_profile")
        });
        options::validate(&mut raw, route, &profiles)?;
        Ok(Self {
            raw,
            route,
            profiles,
            embedding,
            base,
        })
    }

    pub fn as_json(&self) -> &Value {
        &self.raw
    }

    pub fn name(&self) -> &str {
        self.raw["name"].as_str().expect("validated name")
    }

    pub fn route(&self) -> Route<'static> {
        self.route
    }

    pub fn restriction(&self) -> Option<crate::catalog::Restriction> {
        if self.raw["cloud_identity"]["mode"] == "azure_cli" {
            Some(crate::catalog::Restriction::AzureCli)
        } else {
            self.route.restriction()
        }
    }

    pub fn profiles(&self) -> &[ModelProfile] {
        &self.profiles
    }

    pub fn embedding(&self) -> Option<&EmbeddingProfile> {
        self.embedding.as_ref()
    }

    pub fn credential_ref(&self) -> Option<&str> {
        self.raw["credential_ref"].as_str()
    }

    pub(crate) fn base(&self) -> Result<&Url> {
        self.base.as_ref().ok_or(ConfigError::Unsupported)
    }
}

/// The provider owner scope and the workspace using it are distinct. A global binding
/// must also be authorized inside the invoking workspace, including any local override.
#[derive(Clone, PartialEq, Eq)]
pub struct ProviderSource {
    pub id: String,
    pub version: u64,
    pub workspace_id: Option<String>,
}

#[derive(Clone)]
pub struct Binding {
    definition: Arc<ProviderDefinition>,
    source: ProviderSource,
    model_index: Option<usize>,
    effective_profile: Option<Arc<ModelProfile>>,
    fingerprint: [u8; 32],
    selection: Option<String>,
    dependencies: BTreeMap<String, Binding>,
}

impl Binding {
    pub fn freeze(
        definition: ProviderDefinition,
        source: ProviderSource,
        model: Option<&str>,
    ) -> Result<Self> {
        if !valid_ref(&source.id)
            || source.version == 0
            || source
                .workspace_id
                .as_deref()
                .is_some_and(|s| !valid_ref(s))
        {
            return Err(ConfigError::Identity);
        }
        let model_index = model
            .map(|name| {
                definition
                    .profiles()
                    .iter()
                    .position(|p| p.name == name)
                    .ok_or(ConfigError::Profile)
            })
            .transpose()?;
        let mut hasher = Sha256::new();
        serde_json::to_writer(
            &mut hasher,
            &(
                &source.id,
                source.version,
                &source.workspace_id,
                model,
                definition.as_json(),
            ),
        )
        .map_err(|_| ConfigError::Definition)?;
        Ok(Self {
            definition: Arc::new(definition),
            source,
            model_index,
            effective_profile: None,
            fingerprint: hasher.finalize().into(),
            selection: None,
            dependencies: BTreeMap::new(),
        })
    }

    /// Retain the exact route the caller selected, including an explicit resource ID.
    /// Child fingerprints pin every wrapper route without copying its credentials.
    pub fn selected(
        mut self,
        reference: &str,
        children: BTreeMap<String, Binding>,
    ) -> Result<Self> {
        let (provider, name) = reference.split_once('/').ok_or(ConfigError::Identity)?;
        let model = self.model().ok_or(ConfigError::Profile)?;
        if provider.is_empty() || name != model.name || self.selection.is_some() {
            return Err(ConfigError::Identity);
        }
        let mut expected = BTreeMap::new();
        let raw = self.definition.as_json();
        if let Some(paths) = raw["kalibr"]["paths"].as_object() {
            for (label, path) in paths {
                expected.insert(label.as_str(), path.as_str().ok_or(ConfigError::Identity)?);
            }
        } else if let Some(path) = raw["spendguard"]["model_ref"].as_str() {
            expected.insert("inner", path);
        }
        if expected.len() != children.len() {
            return Err(ConfigError::Identity);
        }
        for (label, path) in expected {
            let child = children.get(label).ok_or(ConfigError::Identity)?;
            if child.model_ref().as_deref() != Some(path)
                || !child.dependencies.is_empty()
                || matches!(
                    child.definition.route.protocol,
                    Protocol::Spendguard | Protocol::KalibrRouter
                )
            {
                return Err(ConfigError::Identity);
            }
            let target = child.model().ok_or(ConfigError::Profile)?;
            if model.input_capacity(model.max_output_tokens)
                > target.input_capacity(target.max_output_tokens)
                || model.max_output_tokens > target.max_output_tokens
                || (model.tool_calling && !target.tool_calling)
                || (model.vision && !target.vision)
                || (model.structured_output && !target.structured_output)
                || (model.reasoning && !target.reasoning)
            {
                return Err(ConfigError::Capability);
            }
        }
        if !children.is_empty() || self.model_ref().as_deref() != Some(reference) {
            let pins = children
                .iter()
                .map(|(label, child)| (label, child.fingerprint))
                .collect::<Vec<_>>();
            let mut hash = Sha256::new();
            serde_json::to_writer(&mut hash, &(self.fingerprint, reference, pins))
                .map_err(|_| ConfigError::Definition)?;
            self.fingerprint = hash.finalize().into();
        }
        self.selection = Some(reference.into());
        self.dependencies = children;
        Ok(self)
    }

    pub fn dependencies(&self) -> &BTreeMap<String, Binding> {
        &self.dependencies
    }

    pub fn source(&self) -> &ProviderSource {
        &self.source
    }

    pub fn definition(&self) -> &ProviderDefinition {
        &self.definition
    }

    pub fn fingerprint(&self) -> [u8; 32] {
        self.fingerprint
    }

    pub fn model(&self) -> Option<&ModelProfile> {
        self.effective_profile
            .as_deref()
            .or_else(|| self.model_index.map(|i| &self.definition.profiles[i]))
    }

    /// A turn may refine only the effort of its already authorized model.
    /// The versioned provider document and route fingerprint stay immutable.
    /// Wrappers must support this choice on every possible concrete route.
    pub fn with_reasoning_effort(&self, effort: &str) -> Result<Self> {
        let mut profile = self.model().ok_or(ConfigError::Profile)?.clone();
        profile.reasoning_effort = Some(effort.into());
        if !profile.is_valid() {
            return Err(ConfigError::Capability);
        }
        let mut selected = self.clone();
        for child in selected.dependencies.values_mut() {
            *child = child.with_reasoning_effort(effort)?;
        }
        selected.effective_profile = Some(Arc::new(profile));
        Ok(selected)
    }

    pub fn model_ref(&self) -> Option<String> {
        self.selection.clone().or_else(|| {
            self.model()
                .map(|m| format!("{}/{}", self.definition.name(), m.name))
        })
    }
}
