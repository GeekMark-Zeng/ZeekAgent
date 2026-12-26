//! Parse the existing flattened and nested mcp.json formats. References are
//! checked structurally, never expanded while reading a catalog or preview.
use super::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    net::IpAddr,
};
use url::Url;
use zeekagent_credentials::valid_variable;

pub type Servers = BTreeMap<String, Definition>;

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Definition {
    #[serde(default)]
    pub id: Option<String>,
    #[serde(default)]
    pub enabled: bool,
    #[serde(default)]
    pub description: String,
    pub connection: Value,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Target {
    host: String,
    port: u16,
    #[serde(default)]
    allow_private: bool,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Stdio {
    transport: String,
    command: String,
    #[serde(default)]
    args: Vec<String>,
    #[serde(default)]
    env: BTreeMap<String, String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    cwd: Option<String>,
    execution_mode: String,
    #[serde(default)]
    trusted_host: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    workspace_access: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    network_targets: Vec<Target>,
}

#[derive(Serialize, Deserialize)]
#[serde(tag = "type", deny_unknown_fields)]
enum Auth {
    #[serde(rename = "none")]
    None,
    #[serde(rename = "bearer")]
    Bearer { credential_ref: String },
    #[serde(rename = "oauth2")]
    Oauth {
        #[serde(default)]
        credential_ref: Option<String>,
        #[serde(default)]
        scopes: Vec<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        client_id: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        authorization_url: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        token_url: Option<String>,
        #[serde(default = "enabled")]
        pkce: bool,
    },
}

fn enabled() -> bool {
    true
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Http {
    transport: String,
    url: String,
    #[serde(default)]
    headers: BTreeMap<String, String>,
    auth: Auth,
}

pub(crate) fn endpoint(value: &str) -> Result<Url> {
    let url = Url::parse(value).map_err(|_| Error::Definition)?;
    if !matches!(url.scheme(), "http" | "https")
        || url.host().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
        || url.fragment().is_some()
        || url.port() == Some(0)
        || value
            .chars()
            .any(|c| c.is_whitespace() || c.is_control() || c == '\\')
        || url.query_pairs().any(|(k, _)| {
            matches!(
                k.to_ascii_lowercase().as_str(),
                "client_secret"
                    | "access_token"
                    | "refresh_token"
                    | "api_key"
                    | "api-key"
                    | "code"
                    | "password"
                    | "code_verifier"
            )
        })
    {
        return Err(Error::Definition);
    }
    Ok(url)
}

pub(crate) fn host(value: &str) -> Result<String> {
    if let Ok(ip) = value.parse::<IpAddr>() {
        return Ok(ip.to_string());
    }
    let name = value.trim_end_matches('.');
    let url::Host::Domain(domain) = url::Host::parse(name).map_err(|_| Error::Definition)? else {
        return Err(Error::Definition);
    };
    if domain.len() > 253
        || domain.split('.').any(|segment| {
            segment.is_empty()
                || segment.len() > 63
                || segment.starts_with('-')
                || segment.ends_with('-')
                || segment
                    .bytes()
                    .any(|b| !b.is_ascii_alphanumeric() && b != b'-')
        })
    {
        return Err(Error::Definition);
    }
    Ok(domain)
}

pub fn reference(value: &str) -> Option<&str> {
    let token = value.strip_prefix('$')?;
    let name = token
        .strip_prefix('{')
        .and_then(|v| v.strip_suffix('}'))
        .unwrap_or(token);
    valid_variable(name).then_some(name)
}

fn auth_reference(value: &str) -> bool {
    let candidate = value
        .split_once([' ', '\t'])
        .filter(|(scheme, _)| {
            ["Bearer", "Basic", "Token"]
                .iter()
                .any(|v| v.eq_ignore_ascii_case(scheme))
        })
        .map(|(_, name)| name.trim_start_matches([' ', '\t']))
        .unwrap_or(value);
    reference(candidate).is_some()
}

fn stdio(value: Value) -> Result<Value> {
    if ["cwd", "workspace_access"]
        .iter()
        .any(|k| value.get(k).is_some_and(Value::is_null))
    {
        return Err(Error::Definition);
    }
    let mut config: Stdio = serde_json::from_value(value).map_err(|_| Error::Definition)?;
    if config.command.trim().is_empty()
        || config.command.contains('\0')
        || config.args.iter().any(|v| v.contains('\0'))
        || config.cwd.as_ref().is_some_and(|s| s.contains('\0'))
        || !matches!(config.execution_mode.as_str(), "trusted_local" | "isolated")
        || config
            .workspace_access
            .as_deref()
            .is_some_and(|v| !matches!(v, "workspace_full" | "workspace_readonly"))
        || config.network_targets.len() > 64
        || !config.network_targets.is_empty() && config.execution_mode != "isolated"
        || config
            .env
            .iter()
            .any(|(key, v)| !valid_variable(key) || reference(v).is_none())
    {
        return Err(Error::Definition);
    }
    let mut names = BTreeSet::new();
    if config
        .env
        .keys()
        .any(|key| !names.insert(key.to_ascii_uppercase()))
    {
        return Err(Error::Definition);
    }
    if config.workspace_access.as_deref() == Some("workspace_readonly") {
        config.workspace_access = None
    }
    let mut destinations = BTreeMap::new();
    for target in &mut config.network_targets {
        target.host = host(&target.host)?;
        if target.port == 0
            || destinations
                .insert((target.host.clone(), target.port), target.allow_private)
                .is_some_and(|prior| prior != target.allow_private)
        {
            return Err(Error::Definition);
        }
    }
    serde_json::to_value(config).map_err(|_| Error::Definition)
}

fn http(value: Value) -> Result<Value> {
    if ["client_id", "authorization_url", "token_url"]
        .iter()
        .any(|k| value["auth"].get(k).is_some_and(Value::is_null))
    {
        return Err(Error::Definition);
    }
    let config: Http = serde_json::from_value(value).map_err(|_| Error::Definition)?;
    endpoint(&config.url)?;
    match &config.auth {
        Auth::None => (),
        Auth::Bearer { credential_ref } if !credential_ref.trim().is_empty() => (),
        Auth::Oauth {
            pkce: true,
            credential_ref,
            authorization_url,
            token_url,
            ..
        } => {
            if credential_ref.as_ref().is_some_and(|s| s.trim().is_empty()) {
                return Err(Error::Definition);
            }
            for url in [authorization_url, token_url].into_iter().flatten() {
                endpoint(url)?;
            }
        }
        _ => return Err(Error::Definition),
    }
    let mut header_names = BTreeSet::new();
    for (k, v) in &config.headers {
        let name = k.to_ascii_lowercase();
        let protected = matches!(
            name.as_str(),
            "authorization" | "proxy-authorization" | "cookie" | "x-api-key" | "api-key"
        );
        if reqwest::header::HeaderName::from_bytes(name.as_bytes()).is_err()
            || !header_names.insert(name.clone())
            || v.contains(['\n', '\r', '\0'])
            || matches!(
                name.as_str(),
                "host"
                    | "content-length"
                    | "transfer-encoding"
                    | "connection"
                    | "upgrade"
                    | "mcp-session-id"
                    | "mcp-protocol-version"
                    | "mcp-method"
                    | "mcp-name"
                    | "proxy-authorization"
            )
            || name.starts_with("mcp-param-")
            || protected && (!matches!(config.auth, Auth::None) || !auth_reference(v))
        {
            return Err(Error::Definition);
        }
    }
    serde_json::to_value(config).map_err(|_| Error::Definition)
}

impl Definition {
    pub fn checked(mut self) -> Result<Self> {
        if self
            .id
            .as_ref()
            .is_some_and(|id| id.trim().is_empty() || id.chars().any(char::is_control))
        {
            return Err(Error::Definition);
        }
        self.connection = match self.connection["transport"].as_str() {
            Some("stdio") => stdio(self.connection)?,
            Some("sse" | "streamable_http") => http(self.connection)?,
            _ => return Err(Error::Definition),
        };
        Ok(self)
    }

    fn from_file(mut raw: Value) -> Result<Self> {
        let map = raw.as_object_mut().ok_or(Error::Definition)?;
        let mut fields = json!({});
        for key in ["id", "description", "enabled"] {
            if let Some(value) = map.remove(key) {
                fields[key] = value;
            }
        }
        let mut connection = if let Some(inner) = map.remove("connection") {
            if !map.is_empty() {
                return Err(Error::Definition);
            }
            inner
        } else {
            raw
        };
        if !connection.is_object() {
            return Err(Error::Definition);
        }
        if connection.get("transport").is_none() {
            connection["transport"] = match (connection.get("url"), connection.get("command")) {
                (Some(_), None) => json!("streamable_http"),
                (None, Some(_)) => json!("stdio"),
                _ => return Err(Error::Definition),
            }
        }
        if connection["transport"] == "streamable-http" {
            connection["transport"] = json!("streamable_http")
        }
        if matches!(
            connection["transport"].as_str(),
            Some("streamable_http" | "sse")
        ) && connection.get("auth").is_none()
        {
            connection["auth"] = json!({"type":"none"});
        }
        fields["connection"] = connection;
        let entry: Self = serde_json::from_value(fields).map_err(|_| Error::Definition)?;
        entry.checked()
    }

    pub fn digest(&self, name: &str) -> Result<String> {
        let mut value = serde_json::to_value(self).map_err(|_| Error::Definition)?;
        value["name"] = json!(name);
        super::digest(&value)
    }
}

pub fn parse(bytes: Option<&[u8]>) -> Result<Servers> {
    let Some(bytes) = bytes else {
        return Ok(Servers::new());
    };
    if bytes.len() > super::LIMIT {
        return Err(Error::Limit);
    }
    let raw = std::str::from_utf8(bytes).map_err(|_| Error::Definition)?;
    let mut doc = zeekagent_domain::strict_json(raw.trim_start_matches('\u{feff}'))
        .map_err(|_| Error::Definition)?;
    let fields = doc.as_object_mut().ok_or(Error::Definition)?;
    if fields
        .keys()
        .any(|key| !matches!(key.as_str(), "schema_version" | "mcpServers"))
        || fields.get("schema_version").is_some_and(|v| v != "1.0")
    {
        return Err(Error::Definition);
    }
    let items = fields.remove("mcpServers").ok_or(Error::Definition)?;
    let Value::Object(items) = items else {
        return Err(Error::Definition);
    };
    let mut server_ids = BTreeSet::new();
    let mut result = Servers::new();
    for (name, value) in items {
        if name.trim().is_empty() || name.chars().any(char::is_control) {
            return Err(Error::Definition);
        }
        let entry = Definition::from_file(value)?;
        if entry
            .id
            .as_ref()
            .is_some_and(|id| !server_ids.insert(id.to_owned()))
        {
            return Err(Error::Definition);
        }
        result.insert(name, entry);
    }
    Ok(result)
}

pub fn render(servers: &Servers) -> Result<Vec<u8>> {
    let mut output = json!({"schema_version":"1.0","mcpServers":{}});
    for (name, source) in servers {
        let source = source.clone().checked()?;
        let mut config = source.connection;
        config["description"] = json!(source.description);
        config["enabled"] = json!(source.enabled);
        if let Some(id) = source.id {
            config["id"] = json!(id);
        }
        output["mcpServers"][name] = config;
    }
    let mut data = serde_json::to_vec_pretty(&output).map_err(|_| Error::Definition)?;
    data.push(b'\n');
    parse(Some(&data))?;
    Ok(data)
}
