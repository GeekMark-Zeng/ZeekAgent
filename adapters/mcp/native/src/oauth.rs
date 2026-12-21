//! OAuth for an explicit user authorization. Each request has a fresh,
//! DNS-pinned HTTPS client. The storage service owns scope, state, expiry,
//! encrypted verifiers, single-use consumption and grant revocation.
use super::{
    Error, Result,
    definition::endpoint,
    http::{denied, private, read},
};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use reqwest::{Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    net::{IpAddr, SocketAddr},
    time::Duration,
};
use url::Url;
use zeroize::Zeroizing;

#[derive(Serialize, Deserialize, Clone)]
#[serde(deny_unknown_fields)]
pub struct Route {
    pub resource: String,
    authorization: String,
    token: String,
    client: String,
    issuer: Option<String>,
    pub scopes: Vec<String>,
}

fn safe_ip(ip: IpAddr) -> bool {
    if denied(ip) || private(ip) || ip.is_loopback() {
        return false;
    }
    match ip {
        IpAddr::V4(v) => {
            let [a, b, _, _] = v.octets();
            !matches!(a, 0 | 224..=255)
                && !(a == 100 && (64..=127).contains(&b))
                && !(a == 198 && matches!(b, 18 | 19))
        }
        IpAddr::V6(v) => v.to_ipv4_mapped().is_none() && (v.segments()[0] & 0xe000) == 0x2000,
    }
}

fn remote(text: &str) -> Result<Url> {
    let url = endpoint(text)?;
    if url.scheme() != "https"
        || url.query_pairs().any(|(name, _)| {
            matches!(
                name.to_ascii_lowercase().as_str(),
                "state"
                    | "scope"
                    | "client_id"
                    | "redirect_uri"
                    | "response_type"
                    | "resource"
                    | "code_challenge"
                    | "code_challenge_method"
                    | "grant_type"
                    | "request"
                    | "request_uri"
            )
        })
    {
        return Err(Error::Authority);
    }
    match url.host().ok_or(Error::Definition)? {
        url::Host::Ipv4(ip) if !safe_ip(ip.into()) => Err(Error::Authority),
        url::Host::Ipv6(ip) if !safe_ip(ip.into()) => Err(Error::Authority),
        url::Host::Domain(host) if !host.contains('.') || host.ends_with(".localhost") => {
            Err(Error::Authority)
        }
        _ => Ok(url),
    }
}

async fn client(url: &Url) -> Result<Client> {
    let mut builder = Client::builder()
        .https_only(true)
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .no_proxy()
        .no_gzip()
        .timeout(Duration::from_secs(15));
    if let Some(url::Host::Domain(name)) = url.host() {
        let addresses: Vec<SocketAddr> = tokio::time::timeout(
            Duration::from_secs(5),
            tokio::net::lookup_host((name, url.port_or_known_default().ok_or(Error::Definition)?)),
        )
        .await
        .map_err(|_| Error::Timeout)?
        .map_err(|_| Error::Transport)?
        .collect();
        if addresses.is_empty() || addresses.iter().any(|v| !safe_ip(v.ip())) {
            return Err(Error::Authority);
        }
        builder = builder.resolve_to_addrs(name, &addresses)
    }
    builder.build().map_err(|_| Error::Transport)
}

fn field<'a>(value: &'a Value, key: &str) -> Result<&'a str> {
    value[key]
        .as_str()
        .filter(|s| !s.trim().is_empty() && s.len() <= 4096 && !s.chars().any(char::is_control))
        .ok_or(Error::Protocol)
}

fn valid_scope(s: &str) -> bool {
    !s.is_empty() && s.len() <= 256 && s.bytes().all(|b| matches!(b,0x21|0x23..=0x5b|0x5d..=0x7e))
}

async fn metadata(routes: &[String]) -> Result<Value> {
    let mut seen = BTreeSet::new();
    for candidate in routes {
        if !seen.insert(candidate) {
            continue;
        }
        let uri = remote(candidate)?;
        let response = client(&uri)
            .await?
            .get(uri)
            .header("accept", "application/json")
            .send()
            .await
            .map_err(|_| Error::Transport)?;
        if response.status() == StatusCode::NOT_FOUND {
            continue;
        }
        if response.status() != StatusCode::OK {
            return Err(Error::Protocol);
        }
        return read(response).await;
    }
    Err(Error::Unsupported)
}

fn validate_authority(metadata: &Value, issuer: &str) -> Result<()> {
    if field(metadata, "issuer")? != issuer
        || !metadata["code_challenge_methods_supported"]
            .as_array()
            .is_some_and(|v| v.iter().any(|x| x == "S256"))
        || !metadata["response_types_supported"]
            .as_array()
            .is_some_and(|v| v.iter().any(|x| x == "code"))
        || metadata
            .get("token_endpoint_auth_methods_supported")
            .is_some_and(|v| {
                v.as_array()
                    .is_none_or(|list| !list.iter().any(|x| x == "none"))
            })
    {
        return Err(Error::Authority);
    }
    Ok(())
}

async fn register(metadata: &Value, callback: &str) -> Result<String> {
    let uri = remote(field(metadata, "registration_endpoint")?)?;
    let body = json!({"client_name":"ZeekAgent Studio","redirect_uris":[callback],
        "token_endpoint_auth_method":"none","grant_types":["authorization_code","refresh_token"],
        "response_types":["code"]});
    let reply = client(&uri)
        .await?
        .post(uri)
        .json(&body)
        .send()
        .await
        .map_err(|_| Error::Transport)?;
    if !matches!(reply.status(), StatusCode::OK | StatusCode::CREATED) {
        return Err(Error::Protocol);
    }
    let response = read(reply).await?;
    if response.get("client_secret").is_some()
        || response["redirect_uris"] != body["redirect_uris"]
        || response
            .get("token_endpoint_auth_method")
            .is_some_and(|v| v != "none")
    {
        return Err(Error::Authority);
    }
    Ok(field(&response, "client_id")?.into())
}

fn redirect(value: &str) -> Result<Url> {
    let url = endpoint(value)?;
    if url.scheme() != "http"
        || url.port().is_none()
        || url.query().is_some()
        || !match url.host() {
            Some(url::Host::Ipv4(ip)) => ip.is_loopback(),
            Some(url::Host::Ipv6(ip)) => ip.is_loopback(),
            _ => false,
        }
    {
        return Err(Error::Authority);
    }
    Ok(url)
}

impl Route {
    pub async fn discover(config: &Value, requested: Vec<String>, callback: &str) -> Result<Self> {
        redirect(callback)?;
        let auth = &config["auth"];
        if auth["type"] != "oauth2" || auth["pkce"] != true {
            return Err(Error::Authority);
        }
        let mut resource = remote(field(config, "url")?)?;
        resource.set_query(None);
        let mut scopes: Vec<String> =
            serde_json::from_value(auth["scopes"].clone()).map_err(|_| Error::Definition)?;
        scopes.extend(requested);
        let client = auth["client_id"].as_str().map(str::to_owned);
        let mut issuer = None;
        let (authorization, token, client) = match (
            auth["authorization_url"].as_str(),
            auth["token_url"].as_str(),
            client,
        ) {
            (Some(a), Some(t), Some(id)) => (remote(a)?, remote(t)?, id),
            (None, None, client) => {
                let origin = resource.origin().ascii_serialization();
                let path = resource.path().trim_end_matches('/');
                let protected = metadata(&[
                    format!("{origin}/.well-known/oauth-protected-resource{path}"),
                    format!("{origin}/.well-known/oauth-protected-resource"),
                ])
                .await?;
                if remote(field(&protected, "resource")?)? != resource {
                    return Err(Error::Authority);
                }
                let name = protected["authorization_servers"][0]
                    .as_str()
                    .ok_or(Error::Authority)?;
                let server = remote(name)?;
                if server.query().is_some() {
                    return Err(Error::Authority);
                }
                let origin = server.origin().ascii_serialization();
                let path = server.path().trim_end_matches('/');
                let data = metadata(&[
                    format!("{origin}/.well-known/oauth-authorization-server{path}"),
                    format!("{origin}/.well-known/openid-configuration{path}"),
                    format!("{origin}{path}/.well-known/openid-configuration"),
                ])
                .await?;
                validate_authority(&data, name)?;
                if data["authorization_response_iss_parameter_supported"] == true {
                    issuer = Some(name.into());
                }
                let authorization = remote(field(&data, "authorization_endpoint")?)?;
                let token = remote(field(&data, "token_endpoint")?)?;
                let client = if let Some(id) = client {
                    id
                } else {
                    register(&data, callback).await?
                };
                (authorization, token, client)
            }
            _ => return Err(Error::Definition),
        };
        scopes.sort();
        scopes.dedup();
        if scopes.len() > 100
            || scopes.iter().any(|v| !valid_scope(v))
            || client.trim().is_empty()
            || client.len() > 2048
            || client.chars().any(char::is_control)
        {
            return Err(Error::Definition);
        }
        Ok(Self {
            resource: resource.into(),
            authorization: authorization.into(),
            token: token.into(),
            client,
            issuer,
            scopes,
        })
    }

    pub fn consent(&self, callback: &str, state: &str, verifier: &str) -> Result<String> {
        redirect(callback)?;
        if verifier.len() < 43
            || verifier.len() > 128
            || state.len() < 32
            || [state, verifier].iter().any(|s| {
                !s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-._~".contains(&b))
            })
        {
            return Err(Error::Authority);
        }
        let challenge = URL_SAFE_NO_PAD.encode(Sha256::digest(verifier.as_bytes()));
        let mut endpoint = remote(&self.authorization)?;
        endpoint
            .query_pairs_mut()
            .append_pair("client_id", &self.client)
            .append_pair("redirect_uri", callback)
            .append_pair("response_type", "code")
            .append_pair("state", state)
            .append_pair("resource", &self.resource)
            .append_pair("code_challenge", &challenge)
            .append_pair("code_challenge_method", "S256");
        if !self.scopes.is_empty() {
            endpoint
                .query_pairs_mut()
                .append_pair("scope", &self.scopes.join(" "));
        }
        Ok(endpoint.into())
    }

    pub fn accepts_issuer(&self, issuer: Option<&str>) -> bool {
        self.issuer.as_deref() == issuer
    }

    async fn exchange(&self, params: &[(&str, &str)]) -> Result<Value> {
        let url = remote(&self.token)?;
        let data = Zeroizing::new(
            url::form_urlencoded::Serializer::new(String::new())
                .append_pair("resource", &self.resource)
                .append_pair("client_id", &self.client)
                .extend_pairs(params.iter().copied())
                .finish(),
        );
        let response = client(&url)
            .await?
            .post(url)
            .header("content-type", "application/x-www-form-urlencoded")
            .header("accept", "application/json")
            .body(data.as_bytes().to_vec())
            .send()
            .await
            .map_err(|_| Error::Transport)?;
        if response.status() != StatusCode::OK {
            return Err(Error::Credential);
        }
        let body = read(response).await?;
        if body.get("error").is_some()
            || !field(&body, "token_type")?.eq_ignore_ascii_case("Bearer")
            || field(&body, "access_token")?
                .bytes()
                .any(|c| !c.is_ascii_graphic())
            || body.get("scope").is_some_and(|v| {
                v.as_str()
                    .is_none_or(|s| s.split(' ').any(|token| !valid_scope(token)))
            })
            || body
                .get("expires_in")
                .is_some_and(|v| v.as_u64().is_none_or(|n| n == 0 || n > i64::MAX as u64))
            || body.get("refresh_token").is_some_and(|v| {
                v.as_str()
                    .is_none_or(|s| s.is_empty() || s.chars().any(char::is_control))
            })
        {
            return Err(Error::Credential);
        }
        Ok(body)
    }
    pub async fn redeem(&self, callback: &str, code: &str, verifier: &str) -> Result<Value> {
        redirect(callback)?;
        self.exchange(&[
            ("grant_type", "authorization_code"),
            ("redirect_uri", callback),
            ("code", code),
            ("code_verifier", verifier),
        ])
        .await
    }
    pub async fn refresh(&self, token: &str) -> Result<Value> {
        self.exchange(&[("grant_type", "refresh_token"), ("refresh_token", token)])
            .await
    }
}
