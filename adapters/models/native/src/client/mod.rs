//! Bound transport. The service supplies the authorization checks, never a model-selected URL,
//! arbitrary headers, a shared HTTP client, an ambient API key or a transparent retry policy.

mod discovery;
mod identity;
mod inference;
mod probe;
pub(crate) mod transfer;

use std::future::Future;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tokio::sync::watch;
use url::Url;
use zeroize::Zeroizing;

use crate::binding::{endpoint, valid_ref};
use crate::catalog::AuthScheme;
use crate::{Binding, ConfigError, DecodeError, ModelResponse, StreamLimits};

pub use discovery::Listing;
pub use inference::Continuation;
pub use probe::{Embeddings, Probe};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Purpose {
    Inference,
    Discovery,
    Embedding,
}

/// The caller picks these identities once and stores them durably. An attempt stays unique
/// across network reconnects, provider errors and database write retries.
#[derive(Clone)]
pub struct Invocation {
    pub session_id: Option<String>,
    pub workspace_id: Option<String>,
    pub operation_id: String,
    pub generation: u64,
}

impl Invocation {
    fn validate(&self, binding: &Binding) -> Result<()> {
        if self.generation == 0
            || !valid_ref(&self.operation_id)
            || self.workspace_id.as_deref().is_some_and(|v| !valid_ref(v))
            || self.session_id.as_deref().is_some_and(|v| !valid_ref(v))
            || binding
                .source()
                .workspace_id
                .as_ref()
                .is_some_and(|owner| Some(owner) != self.workspace_id.as_ref())
        {
            return Err(RequestError::before(Failure::Authority(Denied::Scope)));
        }
        Ok(())
    }
}

/// Only a service-approved proxy can be configured. Loopback providers are always direct.
#[derive(Clone)]
pub struct ClientOptions {
    pub timeout: Duration,
    pub limits: StreamLimits,
    pub approved_proxy: Option<String>,
}

impl Default for ClientOptions {
    fn default() -> Self {
        Self {
            timeout: Duration::from_secs(120),
            limits: StreamLimits::default(),
            approved_proxy: None,
        }
    }
}

#[derive(Clone)]
pub struct Cancellation {
    state: watch::Sender<bool>,
}

impl Default for Cancellation {
    fn default() -> Self {
        Self::new()
    }
}

impl Cancellation {
    pub fn new() -> Self {
        Self {
            state: watch::channel(false).0,
        }
    }

    pub fn cancel(&self) {
        self.state.send_replace(true);
    }

    pub fn cancelled(&self) -> bool {
        *self.state.borrow()
    }

    pub async fn wait(&self) {
        let mut receiver = self.state.subscribe();
        let _ = receiver.wait_for(|value| *value).await;
    }
}

/// The authority sees the exact target and input digest without receiving the body.
pub struct Access<'a> {
    pub binding: &'a Binding,
    pub invocation: &'a Invocation,
    pub purpose: Purpose,
    pub ordinal: u32,
    pub method: &'static str,
    pub endpoint: &'a Url,
    pub proxy: Option<&'a Url>,
    pub auth: AuthScheme,
    pub credential_ref: Option<&'a str>,
    pub body_digest: [u8; 32],
    pub request_digest: [u8; 32],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Denied {
    Scope,
    Changed,
    Duplicate,
    CredentialUnavailable,
    IdentityUnavailable,
    ProxyUnavailable,
    Storage,
}

/// Versioned material obtained from the invoking workspace. Drop clears the temporary plaintext.
pub struct Material {
    value: Option<Zeroizing<String>>,
    revision: u64,
    profile: bool,
}

impl Material {
    pub fn anonymous() -> Self {
        Self {
            value: None,
            revision: 0,
            profile: false,
        }
    }

    /// Available only for an explicit profile on a service-authorized cloud route.
    pub fn profile(secret: String) -> Self {
        Self {
            value: Some(Zeroizing::new(secret)),
            revision: 0,
            profile: true,
        }
    }
    pub fn credential(secret: String, revision: u64) -> Self {
        Self::protected(Zeroizing::new(secret), revision)
    }
    pub fn protected(secret: Zeroizing<String>, revision: u64) -> Self {
        Self {
            value: Some(secret),
            revision,
            profile: false,
        }
    }
}

pub trait Authority: Send + Sync {
    /// The host selects a route for each endpoint. Absence of authority to
    /// use system routing means a direct connection with no ambient overrides.
    fn proxy_for(&self, _target: &Url) -> std::result::Result<Option<Url>, Denied> {
        Ok(None)
    }

    /// Check live authorization and retrieve the scoped credential. This operation is read-only.
    fn resolve(
        &self,
        access: &Access<'_>,
    ) -> impl Future<Output = std::result::Result<Material, Denied>> + Send;

    /// In one transaction, recheck current scope, generation, policy and credential version.
    /// Persist unique intent for this attempt and ordinal. Reject an already admitted attempt.
    fn admit(
        &self,
        access: &Access<'_>,
        credential_revision: u64,
    ) -> impl Future<Output = std::result::Result<(), Denied>> + Send;

    /// Observe the complete response under its own ordinal, even if decoding or
    /// a later exchange fails. The service flushes this record in the next
    /// admission or settlement transaction. Test-only transports may discard it.
    fn observe(&self, _receipt: &Receipt) -> std::result::Result<(), Denied> {
        Ok(())
    }
}

impl<T: Authority> Authority for &T {
    fn proxy_for(&self, target: &Url) -> std::result::Result<Option<Url>, Denied> {
        T::proxy_for(*self, target)
    }

    async fn resolve(&self, access: &Access<'_>) -> std::result::Result<Material, Denied> {
        T::resolve(*self, access).await
    }

    async fn admit(&self, access: &Access<'_>, revision: u64) -> std::result::Result<(), Denied> {
        T::admit(*self, access, revision).await
    }

    fn observe(&self, receipt: &Receipt) -> std::result::Result<(), Denied> {
        T::observe(*self, receipt)
    }
}

/// Whether it is safe to conclude that a request never reached the endpoint. No automatic retries.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    NotSent,
    Rejected,
    Unknown,
    Received,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Failure {
    Config(ConfigError),
    Authority(Denied),
    Encoding,
    Network,
    DiscoveryConnection,
    Timeout,
    Cancelled,
    Redirect,
    Http(u16),
    SchemaRejected,
    ParameterRejected,
    Protocol(DecodeError),
    Limit,
    InvalidResponse,
}

#[derive(Clone, PartialEq, Eq)]
pub struct RequestError {
    pub outcome: Outcome,
    pub reason: Failure,
    pub status: Option<u16>,
    pub provider_request_id: Option<String>,
    /// Only an explicitly rejected first inference POST can be rescheduled.
    pub retry_after: Option<std::time::Duration>,
}

impl std::fmt::Debug for RequestError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("RequestError")
            .field("outcome", &self.outcome)
            .field("reason", &self.reason)
            .field("status", &self.status)
            .finish_non_exhaustive()
    }
}

impl std::fmt::Display for RequestError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "model request {:?} ({:?})", self.reason, self.outcome)
    }
}

impl std::error::Error for RequestError {}

impl RequestError {
    pub(crate) fn before(reason: Failure) -> Self {
        Self::new(Outcome::NotSent, reason)
    }

    pub(crate) fn new(outcome: Outcome, reason: Failure) -> Self {
        Self {
            outcome,
            reason,
            status: None,
            provider_request_id: None,
            retry_after: None,
        }
    }
}

impl From<ConfigError> for RequestError {
    fn from(value: ConfigError) -> Self {
        Self::before(Failure::Config(value))
    }
}

type Result<T> = std::result::Result<T, RequestError>;

/// Internal evidence for the operation ledger. Not a public message or diagnostic payload.
#[derive(Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Receipt {
    pub operation_id: String,
    pub generation: u64,
    pub ordinal: u32,
    pub purpose: Purpose,
    pub provider_id: String,
    pub provider_version: u64,
    pub request_digest: String,
    pub response_digest: String,
    pub body_bytes: u64,
    pub provider_request_id: Option<String>,
    pub http_status: u16,
}

pub struct Exchange {
    pub response: ModelResponse,
    pub receipt: Receipt,
    pub continuation: Option<Continuation>,
    pub actual_model_ref: String,
}

pub struct Client<A> {
    identity: identity::Broker,
    binding: Binding,
    authority: A,
    chat: std::sync::OnceLock<RouteClient>,
    embeddings: std::sync::OnceLock<RouteClient>,
    explicit_proxy: Option<Url>,
    limits: StreamLimits,
    timeout: Duration,
}

fn loopback(url: &Url) -> bool {
    match url.host() {
        Some(url::Host::Domain(s)) => {
            let clean = s.trim_end_matches('.');
            clean == "localhost" || clean.ends_with(".localhost")
        }
        Some(url::Host::Ipv4(ip)) => ip.is_loopback(),
        Some(url::Host::Ipv6(ip)) => {
            ip.is_loopback() || ip.to_ipv4_mapped().is_some_and(|v| v.is_loopback())
        }
        None => false,
    }
}

struct RouteClient {
    proxy: Option<Url>,
    http: reqwest::Client,
}

fn http(timeout: Duration, proxy: Option<&Url>) -> Result<reqwest::Client> {
    let mut builder = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .timeout(timeout)
        .gzip(true)
        .referer(false);
    if let Some(approved) = proxy {
        let proxy = reqwest::Proxy::all(approved.as_str()).map_err(|_| ConfigError::Endpoint)?;
        builder = builder.proxy(proxy);
    }
    builder
        .build()
        .map_err(|_| RequestError::before(Failure::Network))
}

impl<A: Authority> Client<A> {
    pub fn open(binding: Binding, authority: A, options: ClientOptions) -> Result<Self> {
        if binding.definition().restriction().is_some()
            || binding
                .dependencies()
                .values()
                .any(|child| child.definition().restriction().is_some())
        {
            return Err(ConfigError::Unsupported.into());
        }
        if options.timeout.is_zero()
            || std::time::Instant::now()
                .checked_add(options.timeout)
                .is_none()
            || options.limits.max_bytes == 0
            || options.limits.max_event_bytes == 0
            || options.limits.max_events == 0
        {
            return Err(ConfigError::Definition.into());
        }
        let proxy = options
            .approved_proxy
            .as_deref()
            .map(endpoint)
            .transpose()?;
        if proxy.as_ref().is_some_and(|p| p.path() != "/") {
            return Err(ConfigError::Endpoint.into());
        }
        Ok(Self {
            identity: identity::Broker::default(),
            binding,
            authority,
            limits: options.limits,
            timeout: options.timeout,
            chat: Default::default(),
            embeddings: Default::default(),
            explicit_proxy: proxy,
        })
    }

    fn transport(&self, target: &Url, embedding: bool) -> Result<&RouteClient> {
        let slot = if embedding {
            &self.embeddings
        } else {
            &self.chat
        };
        let selected = if loopback(target) {
            None
        } else if let Some(explicit) = &self.explicit_proxy {
            Some(explicit.clone())
        } else {
            self.authority
                .proxy_for(target)
                .map_err(|reason| RequestError::before(Failure::Authority(reason)))?
        };
        if slot.get().is_none() {
            if let Some(proxy) = &selected {
                endpoint(proxy.as_str())?;
                if proxy.path() != "/" {
                    return Err(ConfigError::Endpoint.into());
                }
            }
            let client = http(self.timeout(), selected.as_ref())?;
            let _ = slot.set(RouteClient {
                http: client,
                proxy: selected.clone(),
            });
        }
        // Refuse a changed route between pages, including concurrent opens.
        slot.get()
            .filter(|route| route.proxy == selected)
            .ok_or_else(|| RequestError::before(Failure::Authority(Denied::Changed)))
    }

    pub fn binding(&self) -> &Binding {
        &self.binding
    }

    pub(crate) fn timeout(&self) -> Duration {
        self.timeout
    }
}
