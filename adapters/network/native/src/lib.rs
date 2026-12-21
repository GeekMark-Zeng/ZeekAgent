//! Single-hop, authority-bound HTTP reads. No cookies, implicit redirects or retries.
#![forbid(unsafe_code)]

mod address;
mod content;
mod search;

pub use address::normalize;
use reqwest::{Client, header};
pub use search::{Provider, Search};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::time::Duration;
use url::Url;
use zeekagent_security::{Authority, AuthorizedAction, Effect, ProposedAction, Targets};
use zeroize::Zeroizing;

#[derive(Debug, Clone, Copy, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    #[error("Use a bounded HTTP or HTTPS URL without a user name, password or whitespace.")]
    Target,
    #[error("The arguments do not satisfy the network tool contract.")]
    Arguments,
    #[error("The current authority does not permit this network request.")]
    Denied,
    #[error("The requested host is unavailable.")]
    Unavailable,
    #[error("The provider returned an unsupported response.")]
    Protocol,
    #[error("The result exceeded the configured size or structural bounds.")]
    Limit,
    #[error("The provider rejected this request.")]
    Rejected,
    #[error("The request was sent but no definitive response was received.")]
    Unconfirmed,
}
pub type Result<T> = std::result::Result<T, Error>;

#[derive(Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Limits {
    pub max_response_bytes: usize,
    pub preview_chars: usize,
    pub max_redirects: usize,
}
impl Default for Limits {
    fn default() -> Self {
        Self {
            max_response_bytes: 4 * 1024 * 1024,
            preview_chars: 2000,
            max_redirects: 5,
        }
    }
}

pub struct Artifact {
    pub name: &'static str,
    pub media: String,
    pub bytes: Vec<u8>,
}
pub struct Response {
    pub value: Value,
    pub file: Option<Artifact>,
}

#[derive(Clone)]
pub struct Prepared {
    action: ProposedAction,
    url: Url,
    private: bool,
    query: Option<search::Query>,
    args: Value,
    limits: Limits,
}

impl Prepared {
    pub fn new(
        workspace: &str,
        tool: &str,
        arguments: &Value,
        limits: Limits,
        search: Option<Search>,
    ) -> Result<Self> {
        let fields = arguments.as_object().ok_or(Error::Arguments)?;
        if workspace.is_empty()
            || limits.max_response_bytes == 0
            || limits.preview_chars == 0
            || limits.max_redirects > 10
        {
            return Err(Error::Arguments);
        }
        let (url, private, query, automatic, args) = match (tool, search) {
            ("web_fetch", None)
                if fields
                    .keys()
                    .all(|k| matches!(k.as_str(), "url" | "allow_private")) =>
            {
                let url = normalize(arguments["url"].as_str().ok_or(Error::Target)?)?;
                let private = match arguments.get("allow_private") {
                    Some(v) => v.as_bool().ok_or(Error::Arguments)?,
                    None => false,
                };
                let args = json!({"url":url.as_str(),"allow_private":private});
                (url, private, None, false, args)
            }
            ("web_search", Some(policy))
                if fields
                    .keys()
                    .all(|k| matches!(k.as_str(), "query" | "max_results")) =>
            {
                let automatic = policy.configured;
                let query = search::Query::parse(policy, arguments)?;
                let args = json!({"query":query.text,"max_results":query.count});
                (query.endpoint()?, false, Some(query), automatic, args)
            }
            _ => return Err(Error::Arguments),
        };
        let fp = serde_json::to_vec(&json!([
            "web-hop-v1",
            workspace,
            tool,
            args,
            url.as_str(),
            limits,
            query.as_ref().map(|v| &v.search)
        ]))
        .map_err(|_| Error::Arguments)?;
        let action = ProposedAction {
            workspace_id: workspace.into(),
            tool: tool.into(),
            targets: Targets::None,
            high_risk: private || query.is_some() && !automatic,
            effect: Effect::Network {
                read_only: true,
                target_authorized: automatic,
            },
            fingerprint: Sha256::digest(fp).into(),
        };
        Ok(Self {
            action,
            url,
            private,
            query,
            args,
            limits,
        })
    }
    pub fn action(&self) -> &ProposedAction {
        &self.action
    }
    pub fn search(&self) -> Option<&Search> {
        self.query.as_ref().map(|q| &q.search)
    }
    pub fn target(&self) -> Value {
        let mut target = json!({"url":self.url.as_str(),"workspace_id":self.action.workspace_id});
        if let Some(binding) = self.search() {
            target["provider"] = json!(binding.provider);
            target["credential_ref"] = json!(binding.credential_id);
            target["credential_revision"] = json!(binding.revision);
        }
        target
    }
    pub fn arguments(&self) -> &Value {
        &self.args
    }
    pub fn url(&self) -> &str {
        self.url.as_str()
    }

    /// Grant validation precedes DNS. The resulting connection is an
    /// isolated one-request client with exactly the selected socket targets.
    pub async fn resolve(
        self,
        permit: AuthorizedAction,
        current: &Authority,
        token: Option<Zeroizing<String>>,
    ) -> Result<Connection> {
        permit
            .verify(current, &self.action)
            .map_err(|_| Error::Denied)?;
        if token.is_some() != self.query.is_some() {
            return Err(Error::Denied);
        }
        let addresses = address::resolve(&self.url, self.private).await?;
        let client = Client::builder()
            .user_agent("ZeekAgent/0.1")
            .redirect(reqwest::redirect::Policy::none())
            .no_proxy()
            .referer(false)
            .pool_max_idle_per_host(0)
            .http1_only()
            .retry(reqwest::retry::never())
            .timeout(Duration::from_secs(30))
            .no_gzip()
            .no_deflate()
            .no_brotli()
            .no_zstd()
            .resolve_to_addrs(self.url.host_str().ok_or(Error::Target)?, &addresses)
            .build()
            .map_err(|_| Error::Unavailable)?;
        let request = match (&self.query, token.as_deref()) {
            (Some(query), Some(key)) => query.request(&client, key)?,
            (None, None) => client.get(self.url.clone()),
            _ => return Err(Error::Denied),
        }
        .header(header::ACCEPT_ENCODING, "identity")
        .build()
        .map_err(|_| Error::Arguments)?;
        Ok(Connection {
            client,
            request,
            token,
            permit,
            plan: self,
        })
    }
}

pub struct Connection {
    client: Client,
    request: reqwest::Request,
    token: Option<Zeroizing<String>>,
    permit: AuthorizedAction,
    plan: Prepared,
}

fn single(headers: &header::HeaderMap, key: header::HeaderName) -> Result<Option<&str>> {
    let mut values = headers.get_all(key).iter();
    let value = values
        .next()
        .map(|v| v.to_str().map_err(|_| Error::Protocol))
        .transpose()?;
    if values.next().is_some() {
        return Err(Error::Protocol);
    }
    Ok(value)
}

impl Connection {
    /// The caller must supply a fresh authority after DNS and credential
    /// resolution. This consumes a unique grant even when sending fails.
    pub async fn send(self, current: &Authority) -> Result<Response> {
        let Self {
            client,
            request,
            token,
            permit,
            plan,
        } = self;
        permit
            .consume(current, &plan.action)
            .map_err(|_| Error::Denied)?;
        let mut response = client.execute(request).await.map_err(|e| {
            if e.is_connect() {
                Error::Unavailable
            } else {
                Error::Unconfirmed
            }
        })?;
        let status = response.status();
        if status.is_redirection() && plan.query.is_none() {
            let raw = single(response.headers(), header::LOCATION)?.ok_or(Error::Protocol)?;
            let next = address::redirect(&plan.url, raw)?;
            return Ok(Response {
                value: json!({"url":plan.url.as_str(),"status_code":status.as_u16(),
                "location":next.as_str()}),
                file: None,
            });
        }
        if status != reqwest::StatusCode::OK {
            return Err(Error::Rejected);
        }
        if !single(response.headers(), header::CONTENT_ENCODING)?
            .unwrap_or("identity")
            .eq_ignore_ascii_case("identity")
        {
            return Err(Error::Protocol);
        }
        let media = single(response.headers(), header::CONTENT_TYPE)?
            .unwrap_or_default()
            .to_string();
        let max = plan.limits.max_response_bytes;
        if response
            .content_length()
            .is_some_and(|size| size > max as u64)
        {
            return Err(Error::Limit);
        }
        let mut bytes = Vec::new();
        while let Some(chunk) = response.chunk().await.map_err(|_| Error::Protocol)? {
            if chunk.len() > max - bytes.len() {
                return Err(Error::Limit);
            }
            bytes.try_reserve(chunk.len()).map_err(|_| Error::Limit)?;
            bytes.extend_from_slice(&chunk);
        }
        tokio::task::spawn_blocking(move || match (&plan.query, token.as_deref()) {
            (Some(query), Some(key)) => query.parse_reply(&bytes, plan.limits.preview_chars, key),
            (None, None) => content::fetch(&plan, &media, bytes),
            _ => Err(Error::Denied),
        })
        .await
        .map_err(|_| Error::Protocol)?
    }
}
