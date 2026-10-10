use super::{
    ClientError, ServiceRequest, ServiceResponse, operation, prepare_request, validate_endpoint,
};
use base64::Engine;
use futures_util::StreamExt;
use reqwest::{Client, Method, Response};
use serde_json::Value;
use std::{collections::BTreeMap, time::Duration};
use tokio_util::sync::CancellationToken;
use url::Url;

pub const MAX_RESPONSE_BYTES: usize = 32 * 1024 * 1024;
#[derive(Clone)]
pub struct CoreClient {
    pub(crate) http: Client,
    session_http: Client,
    pub(crate) endpoint: Url,
}
impl CoreClient {
    pub fn new(endpoint: &str) -> Result<Self, ClientError> {
        let endpoint = validate_endpoint(endpoint)?;
        Ok(Self {
            http: Self::build_http(&endpoint, Duration::from_secs(60))?,
            session_http: Self::build_http(&endpoint, Duration::from_secs(90))?,
            endpoint,
        })
    }
    fn build_http(endpoint: &Url, read_timeout: Duration) -> Result<Client, ClientError> {
        let mut builder = Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs(5))
            .read_timeout(read_timeout)
            .user_agent("ZeekAgent-Studio/0.1.0");
        if endpoint.host_str() == Some("localhost") {
            let port = endpoint.port_or_known_default().unwrap_or(8765);
            builder = builder.resolve("localhost", ([127, 0, 0, 1], port).into());
        }
        builder.build().map_err(ClientError::network)
    }
    pub fn endpoint(&self) -> &str {
        self.endpoint.as_str()
    }
    pub async fn request(
        &self,
        input: &ServiceRequest,
        cancel: &CancellationToken,
    ) -> Result<ServiceResponse, ClientError> {
        let url = prepare_request(&self.endpoint, input)?;
        let spec = operation(&input.operation)?;
        if input.operation == "streamEvents"
            || spec.content_type.as_deref() == Some("multipart/form-data")
        {
            return Err(ClientError::new(
                "specialized_transport",
                "Use the stream or file-transfer command for this operation.",
            ));
        }
        // First-message admission has its own deadline for configuration setup
        // and idempotent recovery. Title generation runs independently after acceptance.
        let (http, timeout) = if input.operation == "createSessionFromMessage" {
            (&self.session_http, Duration::from_secs(90))
        } else {
            (&self.http, Duration::from_secs(60))
        };
        let mut request = http
            .request(
                Method::from_bytes(spec.method.as_bytes()).expect("Generated HTTP method"),
                url,
            )
            .timeout(timeout);
        for (name, value) in &input.headers {
            request = request.header(name, value);
        }
        if spec.parameters.iter().any(|p| p.name == "Idempotency-Key")
            && !input
                .headers
                .keys()
                .any(|k| k.eq_ignore_ascii_case("Idempotency-Key"))
        {
            request = request.header("Idempotency-Key", &input.request_id);
        }
        if let Some(body) = &input.body {
            request = request.json(body);
        }
        tokio::select! {
            _ = cancel.cancelled() => Err(ClientError::cancelled()),
            response = async { self.decode(request.send().await.map_err(ClientError::network)?).await } => response,
        }
    }
    pub(crate) async fn decode(&self, response: Response) -> Result<ServiceResponse, ClientError> {
        let status = response.status().as_u16();
        let headers = response
            .headers()
            .iter()
            .filter_map(|(k, v)| v.to_str().ok().map(|v| (k.to_string(), v.to_string())))
            .collect::<BTreeMap<_, _>>();
        let is_json = headers
            .get("content-type")
            .is_some_and(|v| v.contains("json"));
        let mut body = Vec::new();
        let mut stream = response.bytes_stream();
        while let Some(chunk) = stream.next().await {
            let chunk = chunk.map_err(ClientError::network)?;
            if body.len() + chunk.len() > MAX_RESPONSE_BYTES {
                return Err(ClientError::new(
                    "response_too_large",
                    "Use a file download or smaller page for this response.",
                ));
            }
            body.extend_from_slice(&chunk);
        }
        let data = if body.is_empty() {
            Value::Null
        } else if is_json {
            serde_json::from_slice(&body).map_err(|_| {
                ClientError::new(
                    "invalid_response",
                    "The background service returned an invalid response.",
                )
            })?
        } else {
            Value::Null
        };
        if !(200..300).contains(&status) {
            let error = data.get("error").unwrap_or(&data);
            return Err(ClientError {
                code: error
                    .get("code")
                    .and_then(Value::as_str)
                    .unwrap_or("http_error")
                    .into(),
                message: error
                    .get("message")
                    .and_then(Value::as_str)
                    .unwrap_or("The background service rejected this request.")
                    .into(),
                retryable: error
                    .get("retryable")
                    .and_then(Value::as_bool)
                    .unwrap_or(status >= 500),
                status: Some(status),
                request_id: error
                    .get("request_id")
                    .and_then(Value::as_str)
                    .map(str::to_owned)
                    .or_else(|| headers.get("x-request-id").cloned()),
                details: serde_json::json!({"service":error.get("details"),"headers":headers}),
            });
        }
        Ok(ServiceResponse {
            status,
            headers,
            data,
            body_base64: if !is_json && !body.is_empty() {
                Some(base64::engine::general_purpose::STANDARD.encode(body))
            } else {
                None
            },
        })
    }
}
