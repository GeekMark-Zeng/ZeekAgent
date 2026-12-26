//! Only contact the endpoint named by the reviewed configuration. Pin DNS for
//! the lifetime of this session. Never follow redirects or retry tool POSTs.
use super::protocol::discovery::{self, DISCOVER, MODERN};
use super::{Channel, Definition, Error, LIMIT, Pending, Result, definition::endpoint};
use reqwest::{
    Client, RequestBuilder, Response, StatusCode,
    header::{self, HeaderMap, HeaderName, HeaderValue},
};
use serde_json::Value;
use std::{
    collections::BTreeMap,
    net::{IpAddr, SocketAddr},
    time::Duration,
};
use url::Url;
use zeroize::Zeroizing;

pub struct PreparedHttp {
    url: Url,
    headers: HeaderMap,
    legacy: bool,
}

fn host_secret(value: &str) -> Option<(&'static str, &str)> {
    for prefix in ["Bearer ", "Basic ", "Token "] {
        if let Some(head) = value.get(..prefix.len())
            && head.eq_ignore_ascii_case(prefix)
        {
            let token = super::reference(value[prefix.len()..].trim_start())?;
            return Some((prefix, token));
        }
    }
    super::reference(value).map(|v| ("", v))
}

pub fn references(config: &Value) -> Vec<String> {
    config["headers"]
        .as_object()
        .into_iter()
        .flatten()
        .filter_map(|(_, value)| host_secret(value.as_str()?).map(|(_, v)| v.to_owned()))
        .collect()
}

pub(super) fn denied(address: IpAddr) -> bool {
    let ip = match address {
        IpAddr::V6(v) => v.to_ipv4_mapped().map(IpAddr::V4).unwrap_or(address),
        _ => address,
    };
    ip.is_unspecified()
        || ip.is_multicast()
        || match ip {
            IpAddr::V4(v) => v.is_link_local() || v.is_broadcast(),
            IpAddr::V6(v) => v.is_unicast_link_local(),
        }
}

impl PreparedHttp {
    pub fn new(
        config: Value,
        auth: Option<Zeroizing<String>>,
        vars: BTreeMap<String, Zeroizing<String>>,
    ) -> Result<Self> {
        let config = Definition {
            id: None,
            enabled: true,
            description: String::new(),
            connection: config,
        }
        .checked()?
        .connection;
        let url = endpoint(config["url"].as_str().ok_or(Error::Definition)?)?;
        let local = url.host_str() == Some("localhost")
            || match url.host() {
                Some(url::Host::Ipv4(v)) => v.is_loopback(),
                Some(url::Host::Ipv6(v)) => v.is_loopback(),
                _ => false,
            };
        if !local && url.scheme() != "https" && (!vars.is_empty() || auth.is_some()) {
            return Err(Error::Authority);
        }
        if (config["auth"]["type"] != "none") != auth.is_some() {
            return Err(Error::Credential);
        }
        let mut headers = HeaderMap::new();
        for (name, data) in config["headers"].as_object().ok_or(Error::Definition)? {
            let key = HeaderName::from_bytes(name.as_bytes()).map_err(|_| Error::Definition)?;
            let text = data.as_str().ok_or(Error::Definition)?;
            let value = if let Some((prefix, var)) = host_secret(text) {
                let token = vars
                    .get(var)
                    .filter(|v| !v.is_empty())
                    .ok_or(Error::Credential)?;
                let text = Zeroizing::new(format!("{prefix}{}", token.as_str()));
                let mut value = HeaderValue::from_str(&text).map_err(|_| Error::Credential)?;
                value.set_sensitive(true);
                value
            } else {
                HeaderValue::from_str(text).map_err(|_| Error::Definition)?
            };
            headers.insert(key, value);
        }
        if let Some(secret) = auth {
            if secret.is_empty() {
                return Err(Error::Credential);
            }
            let text = Zeroizing::new(format!("Bearer {}", secret.as_str()));
            let mut value = HeaderValue::from_str(&text).map_err(|_| Error::Credential)?;
            value.set_sensitive(true);
            headers.insert(header::AUTHORIZATION, value);
        }
        Ok(Self {
            url,
            headers,
            legacy: config["transport"] == "sse",
        })
    }

    pub async fn open(self) -> Result<Box<dyn Channel>> {
        let host = self.url.host_str().ok_or(Error::Definition)?;
        let port = self.url.port_or_known_default().ok_or(Error::Definition)?;
        let mut build = Client::builder()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .no_proxy()
            .no_gzip()
            .connect_timeout(Duration::from_secs(15))
            .default_headers(self.headers);
        match self.url.host().ok_or(Error::Definition)? {
            url::Host::Domain(name) => {
                let addresses = tokio::net::lookup_host((name, port))
                    .await
                    .map_err(|_| Error::Transport)?
                    .collect::<Vec<SocketAddr>>();
                if addresses.is_empty()
                    || addresses.iter().any(|a| {
                        denied(a.ip())
                            || (name == "localhost" && !a.ip().is_loopback())
                            || (name != "localhost" && (a.ip().is_loopback() || private(a.ip())))
                    })
                {
                    return Err(Error::Authority);
                }
                build = build.resolve_to_addrs(host, &addresses);
            }
            url::Host::Ipv4(v) if denied(v.into()) => return Err(Error::Authority),
            url::Host::Ipv6(v) if denied(v.into()) => return Err(Error::Authority),
            _ => (),
        }
        let client = build.build().map_err(|_| Error::Transport)?;
        let mut target = self.url.clone();
        let events = if self.legacy {
            let response = client
                .get(self.url.clone())
                .header(header::ACCEPT, "text/event-stream")
                .send()
                .await
                .map_err(|_| Error::Transport)?;
            if response.status() != StatusCode::OK || media(&response) != "text/event-stream" {
                return Err(Error::Transport);
            }
            let mut events = Events::new(response);
            let (event, data) = events.next().await?;
            if event != "endpoint" {
                return Err(Error::Protocol);
            }
            target = self.url.join(&data).map_err(|_| Error::Protocol)?;
            if target.origin() != self.url.origin() || endpoint(target.as_str())? != target {
                return Err(Error::Authority);
            }
            Some(events)
        } else {
            None
        };
        Ok(Box::new(Http {
            token: None,
            client,
            target,
            legacy: self.legacy,
            incoming: events.map(Incoming::open),
            events: None,
            reply: None,
            protocol: None,
            session: None,
        }))
    }
}

pub(super) fn private(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v) => v.is_private(),
        IpAddr::V6(v) => {
            v.is_unique_local()
                || v.to_ipv4_mapped()
                    .is_some_and(|ip| ip.is_private() || ip.is_loopback())
        }
    }
}

fn media(response: &Response) -> &str {
    response
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.split(';').next())
        .unwrap_or("")
        .trim()
}

pub(super) async fn read(mut response: Response) -> Result<Value> {
    if response.content_length().is_some_and(|v| v > LIMIT as u64) {
        return Err(Error::Limit);
    }
    let mut data = Zeroizing::new(Vec::new());
    while let Some(bytes) = response.chunk().await.map_err(|_| Error::Transport)? {
        if bytes.len() > LIMIT - data.len() {
            return Err(Error::Limit);
        }
        data.extend_from_slice(&bytes)
    }
    let text = std::str::from_utf8(&data).map_err(|_| Error::Protocol)?;
    zeekagent_domain::strict_json(text).map_err(|_| Error::Protocol)
}

struct Http {
    token: Option<HeaderValue>,
    client: Client,
    target: Url,
    legacy: bool,
    events: Option<Events>,
    incoming: Option<Incoming>,
    reply: Option<Value>,
    protocol: Option<&'static str>,
    session: Option<HeaderValue>,
}

impl Http {
    fn bind(&self, mut request: RequestBuilder) -> RequestBuilder {
        if let Some(token) = &self.token {
            request = request.header(header::AUTHORIZATION, token.clone())
        }
        if let Some(protocol) = self.protocol {
            request = request.header("mcp-protocol-version", protocol)
        }
        if let Some(session) = &self.session {
            request = request.header("mcp-session-id", session)
        }
        request
    }
    async fn post(&mut self, message: Value) -> Result<()> {
        let expects = message.get("method").is_some() && message.get("id").is_some();
        if expects && (!self.legacy && self.events.is_some() || self.reply.is_some()) {
            return Err(Error::Protocol);
        }
        let method = message["method"].as_str();
        let discover = method == Some(DISCOVER);
        let mut request = self.bind(self.client.post(self.target.clone()));
        if discover {
            if self.session.is_some() || self.protocol.is_some() || self.legacy {
                return Err(Error::Protocol);
            }
            request = request.header("mcp-protocol-version", MODERN);
        }
        if discover || self.protocol == Some(MODERN) {
            let method = method.ok_or(Error::Protocol)?;
            request = request.header("mcp-method", method);
            if method == "tools/call" {
                let name = message["params"]["name"].as_str().ok_or(Error::Protocol)?;
                request = request.header("mcp-name", discovery::name_header(name)?);
            }
        }
        let response = request
            .header(header::CONTENT_TYPE, "application/json")
            .header(header::ACCEPT, "application/json, text/event-stream")
            .json(&message)
            .send()
            .await
            .map_err(|_| Error::Transport)?;
        if matches!(
            response.status(),
            StatusCode::UNAUTHORIZED | StatusCode::FORBIDDEN
        ) {
            return Err(Error::Rejected);
        }
        if discover
            && response.status() == StatusCode::BAD_REQUEST
            && media(&response) == "application/json"
            && !response.headers().contains_key("mcp-session-id")
        {
            let data = read(response).await?;
            if data.get("error").is_none() {
                return Err(Error::Transport);
            }
            self.reply = Some(data);
            return Ok(());
        }
        if !response.status().is_success() {
            return Err(Error::Transport);
        }
        if let Some(token) = response.headers().get("mcp-session-id") {
            if token.is_empty()
                || token.len() > 1024
                || !token.as_bytes().iter().all(u8::is_ascii_graphic)
                || response.headers().get_all("mcp-session-id").iter().count() != 1
            {
                return Err(Error::Protocol);
            }
            if message["method"] == "initialize" {
                let mut secret = token.clone();
                secret.set_sensitive(true);
                self.session = Some(secret)
            } else if self.session.as_ref() != Some(token) {
                return Err(Error::Protocol);
            }
        }
        if self.legacy || !expects {
            if !matches!(
                response.status(),
                StatusCode::ACCEPTED | StatusCode::NO_CONTENT
            ) {
                return Err(Error::Protocol);
            }
            return Ok(());
        }
        if response.status() != StatusCode::OK {
            return Err(Error::Protocol);
        }
        match media(&response) {
            "application/json" => self.reply = Some(read(response).await?),
            "text/event-stream" => self.events = Some(Events::new(response)),
            _ => return Err(Error::Protocol),
        }
        Ok(())
    }
}

impl Channel for Http {
    fn discover_first(&self) -> bool {
        !self.legacy
    }
    fn background(&self) -> bool {
        self.incoming.is_some()
    }
    fn supports_cancellation(&self) -> bool {
        self.legacy
    }
    fn try_receive(&mut self) -> Result<Option<Value>> {
        let Some(subscription) = self.incoming.as_mut() else {
            return Ok(None);
        };
        match subscription.queue.try_recv() {
            Ok(value) => value.map(Some),
            Err(tokio::sync::mpsc::error::TryRecvError::Empty) => Ok(None),
            Err(_) => Err(Error::Transport),
        }
    }
    fn watch(&mut self) -> Pending<'_, ()> {
        Box::pin(async move {
            if self.legacy || self.session.is_none() {
                return Ok(());
            }
            let response = self
                .bind(self.client.get(self.target.clone()))
                .header(header::ACCEPT, "text/event-stream")
                .send()
                .await
                .map_err(|_| Error::Transport)?;
            if response.status() == StatusCode::METHOD_NOT_ALLOWED {
                return Ok(());
            }
            if response.status() != StatusCode::OK
                || media(&response) != "text/event-stream"
                || response.headers().get_all("mcp-session-id").iter().count() > 1
                || response
                    .headers()
                    .get("mcp-session-id")
                    .is_some_and(|id| Some(id) != self.session.as_ref())
            {
                return Err(Error::Protocol);
            }
            self.incoming = Some(Incoming::open(Events::new(response)));
            Ok(())
        })
    }
    fn listen(&mut self, request: Value) -> Pending<'_, Value> {
        Box::pin(async move {
            if self.legacy || self.incoming.is_some() || self.protocol != Some(MODERN) {
                return Err(Error::Protocol);
            }
            self.post(request).await?;
            let mut stream = self.events.take().ok_or(Error::Protocol)?;
            let ack = stream.message().await?;
            self.incoming = Some(Incoming::open(stream));
            Ok(ack)
        })
    }
    fn rotate_bearer(&mut self, token: &str) -> Result<()> {
        if self.target.scheme() != "https" || token.is_empty() {
            return Err(Error::Authority);
        }
        let raw = Zeroizing::new(format!("Bearer {token}"));
        let mut header = HeaderValue::from_str(&raw).map_err(|_| Error::Credential)?;
        header.set_sensitive(true);
        self.token = Some(header);
        Ok(())
    }
    fn negotiated(&mut self, version: &'static str) {
        self.protocol = Some(version);
    }
    fn send(&mut self, request: Value) -> Pending<'_, ()> {
        Box::pin(self.post(request))
    }
    fn receive(&mut self) -> Pending<'_, Value> {
        Box::pin(async move {
            if self.legacy {
                let subscription = self.incoming.as_mut().ok_or(Error::Transport)?;
                return subscription.queue.recv().await.ok_or(Error::Transport)?;
            }
            if let Some(value) = self.reply.take() {
                return Ok(value);
            }
            let value = self
                .events
                .as_mut()
                .ok_or(Error::Protocol)?
                .message()
                .await?;
            if value.get("method").is_none() {
                self.events = None
            }
            Ok(value)
        })
    }
    fn close(&mut self) -> Pending<'_, ()> {
        Box::pin(async move {
            self.incoming = None;
            if !self.legacy && self.session.is_some() {
                let response = self
                    .bind(self.client.delete(self.target.clone()))
                    .send()
                    .await
                    .map_err(|_| Error::Transport)?;
                if !response.status().is_success()
                    && !matches!(
                        response.status(),
                        StatusCode::METHOD_NOT_ALLOWED | StatusCode::NOT_FOUND
                    )
                {
                    return Err(Error::Transport);
                }
            }
            self.events = None;
            self.session = None;
            Ok(())
        })
    }
}

/// A single owned reader keeps split SSE lines intact while the session
/// handles another request. A full queue applies transport backpressure.
struct Incoming {
    queue: tokio::sync::mpsc::Receiver<Result<Value>>,
    task: tokio::task::JoinHandle<()>,
}

impl Incoming {
    fn open(mut stream: Events) -> Self {
        let (sink, queue) = tokio::sync::mpsc::channel(4);
        let task = tokio::spawn(async move {
            loop {
                let value = stream.message().await;
                let done = value.is_err();
                if sink.send(value).await.is_err() || done {
                    return;
                }
            }
        });
        Self { queue, task }
    }
}

impl Drop for Incoming {
    fn drop(&mut self) {
        self.task.abort();
    }
}

struct Events {
    stream: Response,
    bytes: Vec<u8>,
    next: usize,
    cr: bool,
    first: bool,
}

impl Events {
    async fn message(&mut self) -> Result<Value> {
        let (name, text) = self.next().await?;
        if !matches!(name.as_str(), "" | "message") {
            return Err(Error::Protocol);
        }
        zeekagent_domain::strict_json(&text).map_err(|_| Error::Protocol)
    }
    fn new(stream: Response) -> Self {
        Self {
            stream,
            bytes: vec![],
            next: 0,
            cr: false,
            first: true,
        }
    }
    async fn line(&mut self) -> Result<String> {
        let mut line = Vec::new();
        loop {
            if self.next == self.bytes.len() {
                let chunk = self
                    .stream
                    .chunk()
                    .await
                    .map_err(|_| Error::Transport)?
                    .ok_or(Error::Transport)?;
                if chunk.len() > LIMIT {
                    return Err(Error::Limit);
                }
                self.bytes = chunk.to_vec();
                self.next = 0;
                continue;
            }
            let c = self.bytes[self.next];
            self.next += 1;
            if std::mem::take(&mut self.cr) && c == b'\n' {
                continue;
            }
            if c == b'\n' || c == b'\r' {
                self.cr = c == b'\r';
                let raw = String::from_utf8(line).map_err(|_| Error::Protocol)?;
                return Ok(if std::mem::take(&mut self.first) {
                    raw.trim_start_matches('\u{feff}').into()
                } else {
                    raw
                });
            }
            if line.len() >= LIMIT {
                return Err(Error::Limit);
            }
            line.push(c);
        }
    }
    async fn next(&mut self) -> Result<(String, String)> {
        let mut name = String::new();
        let mut text = String::new();
        for _ in 0..16384 {
            let line = self.line().await?;
            if line.is_empty() {
                if !text.is_empty() {
                    text.pop();
                    return Ok((name, text));
                }
                name.clear();
                continue;
            }
            let (key, value) = line.split_once(':').unwrap_or((&line, ""));
            let value = value.strip_prefix(' ').unwrap_or(value);
            match key {
                "event" => name = value.into(),
                "data" => {
                    if value.len() + 1 > LIMIT - text.len() {
                        return Err(Error::Limit);
                    }
                    text.push_str(value);
                    text.push('\n')
                }
                _ => (),
            }
        }
        Err(Error::Limit)
    }
}
