use futures_util::StreamExt;
use reqwest::header::{HeaderMap, HeaderValue};
use sha2::{Digest, Sha256};
use tokio::sync::mpsc::Sender;
use tokio::time::{Instant, sleep_until};

use super::*;
use crate::{ModelEvent, Protocol};

pub(crate) struct Operation {
    pub purpose: Purpose,
    pub ordinal: u32,
    pub method: reqwest::Method,
    pub target: Url,
    pub body: Vec<u8>,
    pub accept: &'static str,
}

trait ReceiptSink: Sync {
    fn receive(&self, receipt: &Receipt) -> std::result::Result<(), Denied>;
}

impl<A: Authority> ReceiptSink for A {
    fn receive(&self, receipt: &Receipt) -> std::result::Result<(), Denied> {
        self.observe(receipt)
    }
}

pub(crate) struct Transfer<'a> {
    sink: &'a dyn ReceiptSink,
    response: reqwest::Response,
    receipt: Receipt,
    limit: usize,
    deadline: Instant,
}

fn network(err: reqwest::Error) -> Failure {
    if err.is_timeout() {
        Failure::Timeout
    } else {
        Failure::Network
    }
}

fn protect(value: &str) -> Result<HeaderValue> {
    let mut header = HeaderValue::from_str(value)
        .map_err(|_| RequestError::before(Failure::Authority(Denied::CredentialUnavailable)))?;
    header.set_sensitive(true);
    Ok(header)
}

fn scheme(access: &Access<'_>, key: &str) -> Result<(&'static str, HeaderValue)> {
    let raw = access.binding.definition().as_json();
    let scheme = access.auth;
    if key.is_empty() {
        return Err(RequestError::before(Failure::Authority(
            Denied::CredentialUnavailable,
        )));
    }
    let result = match scheme {
        AuthScheme::AuthorizationBearer | AuthScheme::CloudIdentity | AuthScheme::Watsonx => (
            "authorization",
            protect(&Zeroizing::new(format!("Bearer {key}")))?,
        ),
        AuthScheme::AuthorizationRaw => ("authorization", protect(key)?),
        AuthScheme::SubscriptionKey => ("api-subscription-key", protect(key)?),
        AuthScheme::GoogleKey => ("x-goog-api-key", protect(key)?),
        AuthScheme::XApiKey => ("x-api-key", protect(key)?),
        AuthScheme::ApiKey => ("api-key", protect(key)?),
        AuthScheme::ShroudAgent => {
            let agent = raw["shroud"]["agent_id"]
                .as_str()
                .ok_or(ConfigError::Definition)?;
            (
                "x-shroud-agent-key",
                protect(&Zeroizing::new(format!("{agent}:{key}")))?,
            )
        }
        AuthScheme::Oci | AuthScheme::Local => {
            return Err(RequestError::before(Failure::Authority(
                Denied::IdentityUnavailable,
            )));
        }
    };
    Ok(result)
}

fn headers(access: &Access<'_>, material: &Material) -> Result<HeaderMap> {
    let mut headers = HeaderMap::new();
    let config = access.binding.definition().as_json();
    if access.purpose != Purpose::Embedding {
        // A configured cloud identity requires a brokered exchange. Never send source credentials
        // to an inference endpoint as an ordinary bearer token.
        if !config["cloud_identity"].is_null()
            || matches!(access.auth, AuthScheme::Oci | AuthScheme::Local)
            || (access.auth == AuthScheme::Watsonx && config["watsonx"]["auth_mode"] != "bearer")
        {
            return Err(RequestError::before(Failure::Authority(
                Denied::IdentityUnavailable,
            )));
        }
        if access.binding.definition().route().protocol == Protocol::AnthropicMessages {
            headers.insert("anthropic-version", HeaderValue::from_static("2026-10-21"));
        }
        if access.binding.definition().route().id == Some("chatthalam")
            && access.purpose == Purpose::Inference
        {
            headers.insert(
                "x-thalam-provider-sdk",
                HeaderValue::from_static("langchain-thalam"),
            );
        }
        if access.binding.definition().route().protocol == Protocol::KalibrRouter {
            let tenant = config["kalibr"]["tenant_id"]
                .as_str()
                .ok_or(ConfigError::Definition)?;
            headers.insert("x-tenant-id", protect(tenant)?);
        }
        if access.auth == AuthScheme::ShroudAgent {
            let provider = config["shroud"]["upstream_provider"]
                .as_str()
                .ok_or(ConfigError::Definition)?;
            headers.insert("x-shroud-provider", protect(provider)?);
        }
    }
    match (material.value.as_ref(), access.credential_ref) {
        (None, None) if !matches!(access.auth, AuthScheme::ShroudAgent | AuthScheme::Watsonx) => {}
        (Some(secret), Some(_)) if material.revision > 0 => {
            let (name, value) = scheme(access, secret)?;
            headers.insert(name, value);
        }
        _ => {
            return Err(RequestError::before(Failure::Authority(
                Denied::CredentialUnavailable,
            )));
        }
    }
    Ok(headers)
}

fn backoff(response: &reqwest::Response) -> Option<std::time::Duration> {
    use std::time::{Duration, SystemTime};
    let wait = if let Some(value) = response.headers().get("retry-after") {
        let value = value.to_str().ok()?.trim();
        if let Ok(sec) = value.parse::<u64>() {
            Duration::from_secs(sec)
        } else {
            httpdate::parse_http_date(value)
                .ok()?
                .duration_since(SystemTime::now())
                .unwrap_or_default()
        }
    } else {
        Duration::from_secs(1)
    };
    (wait <= Duration::from_secs(30)).then(|| wait.max(Duration::from_millis(250)))
}

fn http_error(response: &reqwest::Response, request_id: Option<String>) -> RequestError {
    let status = response.status();
    let outcome = if status.is_client_error() && status.as_u16() != 408 {
        Outcome::Rejected
    } else {
        Outcome::Unknown
    };
    RequestError {
        outcome,
        reason: if status.is_redirection() {
            Failure::Redirect
        } else {
            Failure::Http(status.as_u16())
        },
        status: Some(status.as_u16()),
        provider_request_id: request_id,
        retry_after: None,
    }
}

// Diagnostics are advisory. Preserve the confirmed rejection even if the
// response body is malformed, oversized, slow, or cancelled. Never propagate
// a provider message, request excerpt, or arbitrary parameter name.
async fn rejection_category(mut response: reqwest::Response) -> Option<Failure> {
    let media = response
        .headers()
        .get("content-type")?
        .to_str()
        .ok()?
        .split(';')
        .next()?
        .trim();
    if !media.eq_ignore_ascii_case("application/json")
        && !media.eq_ignore_ascii_case("application/problem+json")
    {
        return None;
    }
    const LIMIT: usize = 16 * 1024;
    if response.content_length().is_some_and(|n| n > LIMIT as u64) {
        return None;
    }
    let mut body = Vec::new();
    while let Some(part) = response.chunk().await.ok()? {
        if part.len() > LIMIT - body.len() {
            return None;
        }
        body.extend_from_slice(&part);
    }
    let value: serde_json::Value = serde_json::from_slice(&body).ok()?;
    let error = value.get("error")?;
    let field = error
        .get("param")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("");
    let code = error
        .get("code")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("");
    if matches!(
        code,
        "invalid_json_schema" | "invalid_function_parameters" | "invalid_response_format"
    ) || matches!(field, "response_format" | "text.format")
        || field.starts_with("response_format.")
        || field.starts_with("text.format.")
        || field.starts_with("tools[") && field.ends_with(".parameters")
    {
        Some(Failure::SchemaRejected)
    } else if matches!(
        field,
        "max_output_tokens"
            | "max_completion_tokens"
            | "max_tokens"
            | "reasoning"
            | "reasoning.effort"
            | "reasoning_effort"
            | "temperature"
            | "top_p"
    ) {
        Some(Failure::ParameterRejected)
    } else {
        None
    }
}

fn id(response: &reqwest::Response) -> Option<String> {
    ["x-request-id", "request-id", "x-amzn-requestid"]
        .into_iter()
        .filter_map(|key| response.headers().get(key)?.to_str().ok())
        .find(|s| {
            !s.is_empty()
                && s.len() <= 256
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._:-".contains(&b))
        })
        .map(String::from)
}

impl<A: Authority> Client<A> {
    pub(crate) async fn submit(
        &self,
        invocation: &Invocation,
        operation: Operation,
        cancel: &Cancellation,
    ) -> Result<Transfer<'_>> {
        invocation.validate(&self.binding)?;
        let def = self.binding.definition();
        let embedding = operation.purpose == Purpose::Embedding;
        let (credential_ref, auth) = if embedding {
            (
                def.embedding()
                    .ok_or(ConfigError::Profile)?
                    .credential_ref
                    .as_deref(),
                AuthScheme::AuthorizationBearer,
            )
        } else {
            (def.credential_ref(), def.route().auth)
        };
        let route = self.transport(&operation.target, embedding)?;
        let client = &route.http;
        let body_digest: [u8; 32] = Sha256::digest(&operation.body).into();
        let method = match operation.method {
            reqwest::Method::GET => "GET",
            reqwest::Method::POST => "POST",
            _ => return Err(ConfigError::Unsupported.into()),
        };
        let proxy = route.proxy.as_ref();
        let mut hash = Sha256::new();
        serde_json::to_writer(
            &mut hash,
            &(
                self.binding.fingerprint(),
                &invocation.workspace_id,
                &invocation.session_id,
                &invocation.operation_id,
                invocation.generation,
                operation.purpose,
                operation.ordinal,
                method,
                operation.target.as_str(),
                proxy.map(Url::as_str),
                body_digest,
            ),
        )
        .map_err(|_| RequestError::before(Failure::Encoding))?;
        let access = Access {
            binding: &self.binding,
            invocation,
            purpose: operation.purpose,
            ordinal: operation.ordinal,
            method,
            endpoint: &operation.target,
            proxy,
            auth,
            credential_ref,
            body_digest,
            request_digest: hash.finalize().into(),
        };
        let material = tokio::select! {
            biased;
            _=cancel.wait()=>return Err(RequestError::before(Failure::Cancelled)),
            response=self.authority.resolve(&access)=>response.map_err(|why|RequestError::before(Failure::Authority(why)))?,
        };
        let mut valid = if identity::required(&access) {
            let signed = tokio::select! {
                biased;
                _=cancel.wait()=>return Err(RequestError::before(Failure::Cancelled)),
                auth=self.identity.authorize(&access,&material,operation.body.len(),self.timeout())=>auth?,
            };
            // Credential rotation, profile edits and policy changes during an identity
            // exchange invalidate its result, before any model input leaves the process.
            let current = tokio::select! {
                biased;
                _=cancel.wait()=>return Err(RequestError::before(Failure::Cancelled)),
                fresh=self.authority.resolve(&access)=>fresh.map_err(|why|RequestError::before(Failure::Authority(why)))?,
            };
            if current.revision != material.revision
                || current.profile != material.profile
                || current.value != material.value
            {
                return Err(RequestError::before(Failure::Authority(Denied::Changed)));
            }
            signed
        } else {
            headers(&access, &material)?
        };
        if def.route().protocol == Protocol::OciDeployment
            && operation.purpose == Purpose::Inference
        {
            valid.insert("route", HeaderValue::from_static("/v1/chat/completions"));
        }
        let revision = material.revision;
        drop(material);
        let mut builder = client
            .request(operation.method, operation.target.clone())
            .header("accept", operation.accept)
            .headers(valid);
        if method == "POST" {
            builder = builder
                .header("content-type", "application/json")
                .body(operation.body);
        }
        let request = builder
            .build()
            .map_err(|_| RequestError::before(Failure::Encoding))?;
        if request.url() != access.endpoint || cancel.cancelled() {
            return Err(RequestError::before(Failure::Cancelled));
        }

        // Never cancel or race the atomic admission transaction. Reconcile its recorded key even
        // if the consumer has gone away. Only this point grants permission to perform the I/O.
        self.authority
            .admit(&access, revision)
            .await
            .map_err(|why| RequestError::before(Failure::Authority(why)))?;
        let deadline = Instant::now() + self.timeout();
        let response = tokio::select! {
            biased;
            _=cancel.wait()=>return Err(RequestError::new(Outcome::Unknown,Failure::Cancelled)),
            response=client.execute(request)=>response.map_err(|error| {
                // Only the connector can prove this catalog page was never sent.
                // A deadline, cancellation or lost response alone cannot.
                if access.purpose == Purpose::Discovery && method == "GET" && error.is_connect() {
                    RequestError::before(Failure::DiscoveryConnection)
                } else {
                    RequestError::new(Outcome::Unknown, network(error))
                }
            })?,
        };
        let request_id = id(&response);
        if !response.status().is_success() {
            let mut error = http_error(&response, request_id);
            if response.status().as_u16() == 429
                && access.ordinal == 0
                && access.purpose == Purpose::Inference
                && method == "POST"
            {
                error.retry_after = backoff(&response);
            }
            if matches!(error.reason, Failure::Http(400 | 422)) {
                tokio::select! {
                    _ = cancel.wait() => {},
                    category = tokio::time::timeout(
                        Duration::from_millis(500), rejection_category(response)
                    ) => if let Ok(Some(reason)) = category {
                        error.reason = reason;
                    },
                }
            }
            return Err(error);
        }
        let receipt = Receipt {
            operation_id: invocation.operation_id.clone(),
            generation: invocation.generation,
            ordinal: access.ordinal,
            purpose: access.purpose,
            provider_id: self.binding.source().id.clone(),
            provider_version: self.binding.source().version,
            request_digest: format!(
                "sha256:{:x}",
                sha2::digest::Output::<Sha256>::from(access.request_digest)
            ),
            response_digest: String::new(),
            body_bytes: 0,
            provider_request_id: request_id,
            http_status: response.status().as_u16(),
        };
        Ok(Transfer {
            sink: &self.authority,
            response,
            receipt,
            limit: self.limits.max_bytes,
            deadline,
        })
    }
}

impl Receipt {
    pub(crate) fn error(&self, outcome: Outcome, reason: Failure) -> RequestError {
        RequestError {
            outcome,
            reason,
            status: Some(self.http_status),
            provider_request_id: self.provider_request_id.clone(),
            retry_after: None,
        }
    }
}

impl Transfer<'_> {
    pub fn mime(&self) -> &str {
        self.response
            .headers()
            .get("content-type")
            .and_then(|h| h.to_str().ok())
            .and_then(|s| s.split(';').next())
            .map(str::trim)
            .unwrap_or_default()
    }

    pub fn failure(&self, why: Failure) -> RequestError {
        self.receipt.error(Outcome::Unknown, why)
    }

    pub async fn consume(
        mut self,
        cancel: &Cancellation,
        observer: Option<&Sender<ModelEvent>>,
        mut apply: impl FnMut(&[u8]) -> std::result::Result<Vec<ModelEvent>, Failure>,
    ) -> Result<Receipt> {
        if self
            .response
            .content_length()
            .is_some_and(|n| n > self.limit as u64)
        {
            return Err(self.failure(Failure::Limit));
        }
        let mut stream = self.response.bytes_stream();
        let mut hash = Sha256::new();
        let receipt = &mut self.receipt;
        loop {
            let next = tokio::select! {
                biased;
                _=cancel.wait()=>return Err(receipt.error(Outcome::Unknown,Failure::Cancelled)),
                _=sleep_until(self.deadline)=>return Err(receipt.error(Outcome::Unknown,Failure::Timeout)),
                data=stream.next()=>data,
            };
            let Some(chunk) = next else {
                break;
            };
            let bytes = chunk.map_err(|e| receipt.error(Outcome::Unknown, network(e)))?;
            receipt.body_bytes = receipt
                .body_bytes
                .checked_add(bytes.len() as u64)
                .filter(|&n| n <= self.limit as u64)
                .ok_or_else(|| receipt.error(Outcome::Unknown, Failure::Limit))?;
            hash.update(&bytes);
            let events = apply(&bytes).map_err(|why| receipt.error(Outcome::Unknown, why))?;
            if let Some(observer) = observer {
                for event in events {
                    tokio::select! {
                        biased;
                        _=cancel.wait()=>return Err(receipt.error(Outcome::Unknown,Failure::Cancelled)),
                        _=sleep_until(self.deadline)=>return Err(receipt.error(Outcome::Unknown,Failure::Timeout)),
                        _=observer.send(event)=>{},
                    }
                }
            }
        }
        receipt.response_digest = format!("sha256:{:x}", hash.finalize());
        self.sink
            .receive(receipt)
            .map_err(|why| receipt.error(Outcome::Received, Failure::Authority(why)))?;
        Ok(self.receipt)
    }

    pub async fn document(self, cancel: &Cancellation) -> Result<(serde_json::Value, Receipt)> {
        if !self.mime().eq_ignore_ascii_case("application/json") {
            return Err(self.failure(Failure::InvalidResponse));
        }
        let mut bytes = Vec::new();
        let receipt = self
            .consume(cancel, None, |chunk| {
                bytes.extend_from_slice(chunk);
                Ok(Vec::new())
            })
            .await?;
        let raw = std::str::from_utf8(&bytes)
            .map_err(|_| receipt.error(Outcome::Received, Failure::InvalidResponse))?;
        let value = crate::json::parse(raw)
            .map_err(|warn| receipt.error(Outcome::Received, Failure::Protocol(warn)))?;
        Ok((value, receipt))
    }
}
