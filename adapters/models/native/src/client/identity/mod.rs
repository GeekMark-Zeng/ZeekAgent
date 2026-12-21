//! Short-lived identity exchanges are separate from inference. A provider can never
//! supply its own issuer URL in a response, headers, redirect or profile payload.
mod sign;
#[cfg(test)]
mod tests;

use std::sync::Mutex;
use std::time::{Duration, Instant};

use base64::{Engine, engine::general_purpose::STANDARD};
use futures_util::StreamExt;
use reqwest::header::{HeaderMap, HeaderValue};
use serde_json::Value;
use sha2::{Digest, Sha256};
use url::Url;
use zeroize::{Zeroize, Zeroizing};

use super::{
    Access, AuthScheme, Denied, Failure, Material, Purpose, RequestError, Result, endpoint,
    loopback,
};

const GOOGLE: &str = "https://oauth2.googleapis.com/token";
const MANAGED: &str = "http://169.254.169.254/metadata/identity/oauth2/token";
const AZURE_SCOPE: &str = "https://cognitiveservices.azure.com/.default";

fn unavailable() -> RequestError {
    RequestError::before(Failure::Authority(Denied::IdentityUnavailable))
}

fn protected(value: &str) -> Result<HeaderValue> {
    let mut header = HeaderValue::from_str(value).map_err(|_| unavailable())?;
    header.set_sensitive(true);
    Ok(header)
}

fn field<'a>(source: &'a Value, key: &str) -> Result<&'a str> {
    source[key]
        .as_str()
        .filter(|value| !value.is_empty())
        .ok_or_else(unavailable)
}

fn clear(value: &mut Value) {
    match value {
        Value::String(s) => s.zeroize(),
        Value::Array(items) => items.iter_mut().for_each(clear),
        Value::Object(fields) => fields.values_mut().for_each(clear),
        _ => (),
    }
}

struct SecretJson(Value);

impl SecretJson {
    fn parse(raw: &str) -> Result<Self> {
        if raw.len() > 1024 * 1024 {
            return Err(unavailable());
        }
        Ok(Self(
            zeekagent_domain::strict_json(raw).map_err(|_| unavailable())?,
        ))
    }
}

impl Drop for SecretJson {
    fn drop(&mut self) {
        clear(&mut self.0);
    }
}

pub(super) fn required(access: &Access<'_>) -> bool {
    if access.purpose == Purpose::Embedding {
        return false;
    }
    let config = access.binding.definition().as_json();
    access.auth == AuthScheme::Oci
        || !config["cloud_identity"].is_null()
        || (access.auth == AuthScheme::Watsonx && config["watsonx"]["auth_mode"] == "iam_api_key")
}

struct Grant {
    issuer: Url,
    headers: HeaderMap,
    payload: Option<Zeroizing<String>>,
    quota_project: Option<String>,
}

impl Grant {
    fn form(issuer: Url, values: &[(&str, &str)]) -> Result<Self> {
        if issuer.scheme() != "https" && !loopback(&issuer) {
            return Err(unavailable());
        }
        let form = url::form_urlencoded::Serializer::new(String::new())
            .extend_pairs(values.iter().copied())
            .finish();
        Ok(Self {
            issuer,
            headers: HeaderMap::new(),
            payload: Some(Zeroizing::new(form)),
            quota_project: None,
        })
    }
}

enum Plan {
    Direct(HeaderMap),
    Exchange(Grant),
}

fn bearer(token: &str, quota_project: Option<&str>) -> Result<HeaderMap> {
    if token.is_empty() || token.chars().any(char::is_whitespace) {
        return Err(unavailable());
    }
    let mut result = HeaderMap::new();
    result.insert(
        "authorization",
        protected(&Zeroizing::new(format!("Bearer {token}")))?,
    );
    if let Some(project) = quota_project {
        result.insert("x-goog-user-project", protected(project)?);
    }
    Ok(result)
}

fn databricks(target: &Url, id: &str, secret: &str) -> Result<Plan> {
    if id.is_empty() || id.contains(':') || secret.is_empty() {
        return Err(unavailable());
    }
    let mut issuer = target.clone();
    issuer.set_query(None);
    issuer.set_path("/oidc/v1/token");
    let mut grant = Grant::form(
        issuer,
        &[("grant_type", "client_credentials"), ("scope", "all-apis")],
    )?;
    let mut header = Zeroizing::new("Basic ".to_owned());
    STANDARD.encode_string(
        Zeroizing::new(format!("{id}:{secret}")).as_bytes(),
        &mut header,
    );
    grant.headers.insert("authorization", protected(&header)?);
    Ok(Plan::Exchange(grant))
}

fn google(mode: &str, value: &Value) -> Result<Plan> {
    let issuer = endpoint(GOOGLE)?;
    let mut grant = match field(value, "type")? {
        "service_account" => {
            let assertion = sign::google_assertion(value, GOOGLE)?;
            Grant::form(
                issuer,
                &[
                    ("grant_type", "urn:ietf:params:oauth:grant-type:jwt-bearer"),
                    ("assertion", assertion.as_str()),
                ],
            )?
        }
        "authorized_user" if mode == "google_adc" => {
            if value.get("token_uri").is_some_and(|v| v != GOOGLE) {
                return Err(unavailable());
            }
            Grant::form(
                issuer,
                &[
                    ("grant_type", "refresh_token"),
                    ("client_id", field(value, "client_id")?),
                    ("client_secret", field(value, "client_secret")?),
                    ("refresh_token", field(value, "refresh_token")?),
                ],
            )?
        }
        _ => return Err(unavailable()),
    };
    grant.quota_project = value["quota_project_id"].as_str().map(String::from);
    Ok(Plan::Exchange(grant))
}

fn azure(identity: &Value, mode: &str, text: &str, target: &Url) -> Result<Plan> {
    let scope = identity["scope"].as_str().unwrap_or(AZURE_SCOPE);
    match mode {
        "azure_client_secret" => {
            let tenant = field(identity, "tenant_id")?;
            if !tenant
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b".-".contains(&b))
                || matches!(tenant, "." | "..")
                || text.is_empty()
            {
                return Err(unavailable());
            }
            let host = identity["authority"]
                .as_str()
                .unwrap_or("login.microsoftonline.com");
            let issuer = endpoint(&format!("https://{host}/{tenant}/oauth2/v2.0/token"))?;
            Ok(Plan::Exchange(Grant::form(
                issuer,
                &[
                    ("grant_type", "client_credentials"),
                    ("scope", scope),
                    ("client_id", field(identity, "client_id")?),
                    ("client_secret", text),
                ],
            )?))
        }
        "azure_managed_identity" => {
            // Do not acquire a host identity for an arbitrary relay.
            let host = target.host_str().ok_or_else(unavailable)?;
            if target.scheme() != "https"
                || ![
                    ".openai.azure.com",
                    ".cognitiveservices.azure.com",
                    ".services.ai.azure.com",
                    ".inference.ai.azure.com",
                ]
                .iter()
                .any(|suffix| host.ends_with(suffix))
            {
                return Err(unavailable());
            }
            let resource = scope.strip_suffix("/.default").ok_or_else(unavailable)?;
            if !text.is_empty() {
                let source = SecretJson::parse(text)?;
                let values = &source.0;
                match field(values, "mode")? {
                    "workload" => {
                        let tenant = field(values, "tenant_id")?;
                        if !tenant
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b".-".contains(&b))
                            || matches!(tenant, "." | "..")
                        {
                            return Err(unavailable());
                        }
                        let issuer = endpoint(&format!(
                            "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
                        ))?;
                        return Ok(Plan::Exchange(Grant::form(
                            issuer,
                            &[
                                ("grant_type", "client_credentials"),
                                ("scope", scope),
                                ("client_id", field(values, "client_id")?),
                                (
                                    "client_assertion_type",
                                    "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                                ),
                                ("client_assertion", field(values, "assertion")?),
                            ],
                        )?));
                    }
                    "app_service" => {
                        let mut issuer = endpoint(field(values, "endpoint")?)?;
                        if !loopback(&issuer)
                            && issuer.scheme() != "https"
                            && issuer.host_str() != Some("169.254.169.254")
                        {
                            return Err(unavailable());
                        }
                        issuer
                            .query_pairs_mut()
                            .append_pair("api-version", "2019-08-01")
                            .append_pair("resource", resource);
                        if let Some(client) = identity["client_id"].as_str() {
                            issuer.query_pairs_mut().append_pair("client_id", client);
                        }
                        let mut headers = HeaderMap::new();
                        headers.insert("x-identity-header", protected(field(values, "key")?)?);
                        return Ok(Plan::Exchange(Grant {
                            issuer,
                            headers,
                            payload: None,
                            quota_project: None,
                        }));
                    }
                    _ => return Err(unavailable()),
                }
            }
            let mut issuer = endpoint(MANAGED)?;
            issuer
                .query_pairs_mut()
                .append_pair("api-version", "2018-02-01")
                .append_pair("resource", resource);
            if let Some(client) = identity["client_id"].as_str() {
                issuer.query_pairs_mut().append_pair("client_id", client);
            }
            let mut headers = HeaderMap::new();
            headers.insert("metadata", HeaderValue::from_static("true"));
            Ok(Plan::Exchange(Grant {
                issuer,
                headers,
                payload: None,
                quota_project: None,
            }))
        }
        // CLI-based sources require the authorized process broker.
        _ => Err(unavailable()),
    }
}

fn prepare(request: sign::Request, config: &Value, raw: Option<&str>) -> Result<Plan> {
    let text = raw.unwrap_or_default();
    if let Some(watson) = config.get("watsonx") {
        if watson["auth_mode"] != "iam_api_key" || text.is_empty() {
            return Err(unavailable());
        }
        let url = endpoint(field(watson, "iam_url")?)?;
        return Ok(Plan::Exchange(Grant::form(
            url,
            &[
                ("grant_type", "urn:ibm:params:oauth:grant-type:apikey"),
                ("apikey", text),
            ],
        )?));
    }
    if let Some(oci) = config.get("oci") {
        let source = SecretJson::parse(text)?;
        let mode = match field(oci, "auth_mode")? {
            "profile" if source.0.get("token").is_some() => "security_token",
            "profile" => "api_key",
            other => other,
        };
        return Ok(Plan::Direct(sign::oci(&request, mode, &source.0)?));
    }
    let identity = &config["cloud_identity"];
    let mode = field(identity, "mode")?;
    if mode.starts_with("azure_") {
        return azure(identity, mode, text, &request.target);
    }
    if mode == "databricks_oauth" {
        return databricks(&request.target, field(identity, "client_id")?, text);
    }
    let source = SecretJson::parse(text)?;
    match mode {
        "google_service_account" | "google_adc" => google(mode, &source.0),
        "aws_keys" | "aws_profile" => Ok(Plan::Direct(sign::aws(
            &request,
            field(&config["bedrock"], "region")?,
            &source.0,
        )?)),
        "databricks_profile" => {
            let host = endpoint(field(&source.0, "host")?)?;
            if host.origin() != request.target.origin() {
                return Err(unavailable());
            }
            if source.0.get("token").is_some() {
                return Ok(Plan::Direct(bearer(field(&source.0, "token")?, None)?));
            }
            databricks(
                &request.target,
                field(&source.0, "client_id")?,
                field(&source.0, "client_secret")?,
            )
        }
        _ => Err(unavailable()),
    }
}

struct Cached {
    key: [u8; 32],
    expires: Instant,
    token: Zeroizing<String>,
    quota: Option<String>,
}

#[derive(Default)]
pub(super) struct Broker {
    cache: Mutex<Option<Cached>>,
}

fn token(value: &Value, managed: bool) -> Result<(Zeroizing<String>, u64)> {
    let raw = field(value, "access_token")?;
    if value
        .get("token_type")
        .is_some_and(|v| !v.as_str().is_some_and(|s| s.eq_ignore_ascii_case("bearer")))
        || !value["error"].is_null()
        || raw.len() > 32768
    {
        return Err(unavailable());
    }
    let lifetime = value["expires_in"]
        .as_u64()
        .or_else(|| {
            managed
                .then(|| value["expires_in"].as_str()?.parse().ok())
                .flatten()
        })
        .filter(|seconds| *seconds > 5)
        .ok_or_else(unavailable)?;
    Ok((Zeroizing::new(raw.to_owned()), lifetime))
}

async fn exchange(mut grant: Grant, timeout: Duration, key: [u8; 32]) -> Result<Cached> {
    let issued = Instant::now();
    let http = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .timeout(timeout)
        .build()
        .map_err(|_| unavailable())?;
    let managed = grant.payload.is_none();
    let builder = if let Some(mut payload) = grant.payload.take() {
        http.post(grant.issuer)
            .header("content-type", "application/x-www-form-urlencoded")
            .body(std::mem::take(&mut *payload))
    } else {
        http.get(grant.issuer)
    };
    let response = builder
        .headers(grant.headers)
        .header("accept", "application/json")
        .send()
        .await
        .map_err(|_| unavailable())?;
    if !response.status().is_success() || response.content_length().is_some_and(|n| n > 65536) {
        return Err(unavailable());
    }
    let mut stream = response.bytes_stream();
    let mut data = Zeroizing::new(Vec::new());
    while let Some(part) = stream.next().await {
        let bytes = part.map_err(|_| unavailable())?;
        if bytes.len() > 65536 - data.len() {
            return Err(unavailable());
        }
        data.extend_from_slice(&bytes);
    }
    let raw = SecretJson::parse(std::str::from_utf8(&data).map_err(|_| unavailable())?)?;
    let (token, lifetime) = token(&raw.0, managed)?;
    if issued.elapsed().as_secs() + 5 >= lifetime {
        return Err(unavailable());
    }
    let expires = issued + Duration::from_secs(lifetime.min(3600).saturating_sub(30));
    Ok(Cached {
        key,
        token,
        expires,
        quota: grant.quota_project,
    })
}

impl Broker {
    pub async fn authorize(
        &self,
        access: &Access<'_>,
        material: &Material,
        length: usize,
        timeout: Duration,
    ) -> Result<HeaderMap> {
        let def = access.binding.definition();
        if access.endpoint.origin() != def.base()?.origin() {
            return Err(unavailable());
        }
        let config = def.as_json();
        let profile = matches!(
            config["cloud_identity"]["mode"].as_str(),
            Some("aws_profile" | "google_adc" | "databricks_profile")
        ) || config["oci"]["auth_mode"] == "profile"
            || (config["cloud_identity"]["mode"] == "azure_managed_identity" && material.profile);
        let valid = match (&material.value, access.credential_ref) {
            (Some(secret), Some(_)) => !profile && material.revision > 0 && !secret.is_empty(),
            (Some(secret), None) => profile && material.revision == 0 && !secret.is_empty(),
            (None, None) => !profile && material.revision == 0,
            _ => false,
        };
        if !valid || material.profile != profile {
            return Err(unavailable());
        }
        let mut hash = Sha256::new();
        hash.update(access.binding.fingerprint());
        hash.update(material.revision.to_be_bytes());
        serde_json::to_writer(
            &mut hash,
            &(
                &access.invocation.workspace_id,
                &access.invocation.session_id,
            ),
        )
        .map_err(|_| unavailable())?;
        if let Some(secret) = &material.value {
            hash.update(secret.as_bytes());
        }
        let key: [u8; 32] = hash.finalize().into();
        if let Some(cached) = self.cache.lock().map_err(|_| unavailable())?.as_ref()
            && cached.key == key
            && cached.expires > Instant::now()
        {
            return bearer(&cached.token, cached.quota.as_deref());
        }
        let input = sign::Request {
            method: access.method,
            target: access.endpoint.clone(),
            digest: access.body_digest,
            length,
        };
        let binding = access.binding.clone();
        let source = material.value.clone();
        let ready = tokio::task::spawn_blocking(move || {
            prepare(
                input,
                binding.definition().as_json(),
                source.as_ref().map(|s| s.as_str()),
            )
        })
        .await
        .map_err(|_| unavailable())??;
        match ready {
            Plan::Direct(headers) => Ok(headers),
            Plan::Exchange(grant) => {
                let token = exchange(grant, timeout.min(Duration::from_secs(30)), key).await?;
                let headers = bearer(&token.token, token.quota.as_deref())?;
                *self.cache.lock().map_err(|_| unavailable())? = Some(token);
                Ok(headers)
            }
        }
    }
}
