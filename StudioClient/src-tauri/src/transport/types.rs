use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ServiceRequest {
    pub request_id: String,
    pub operation: String,
    #[serde(default)]
    pub path: BTreeMap<String, String>,
    #[serde(default)]
    pub query: BTreeMap<String, Value>,
    #[serde(default)]
    pub headers: BTreeMap<String, String>,
    pub body: Option<Value>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ServiceResponse {
    pub status: u16,
    pub headers: BTreeMap<String, String>,
    pub data: Value,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub body_base64: Option<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ClientError {
    pub code: String,
    pub message: String,
    pub retryable: bool,
    pub status: Option<u16>,
    pub request_id: Option<String>,
    pub details: Value,
}
impl ClientError {
    pub fn new(code: &str, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
            retryable: false,
            status: None,
            request_id: None,
            details: Value::Null,
        }
    }
    pub fn cancelled() -> Self {
        Self::new(
            "client_cancelled",
            "Client request cancelled. Service execution is unchanged.",
        )
    }
    pub fn network(error: reqwest::Error) -> Self {
        let mut result = Self::new(
            "connection_failed",
            if error.is_timeout() {
                "The service request timed out."
            } else {
                "Connection to the background service was interrupted. Reconnecting may restore updates."
            },
        );
        result.retryable = true;
        result.details = serde_json::json!({
            "timeout": error.is_timeout(), "connect": error.is_connect(),
            "body": error.is_body(), "decode": error.is_decode(),
        });
        result
    }
}
impl std::fmt::Display for ClientError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.code, self.message)
    }
}
impl std::error::Error for ClientError {}
impl From<std::io::Error> for ClientError {
    fn from(value: std::io::Error) -> Self {
        Self::new("file_error", value.to_string())
    }
}

#[derive(Clone, Debug, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum BridgeEvent {
    Response {
        request_id: String,
        response: ServiceResponse,
    },
    Error {
        request_id: String,
        error: ClientError,
    },
    StreamState {
        subscription_id: String,
        state: String,
        error: Option<ClientError>,
    },
    StreamEvent {
        subscription_id: String,
        cursor: String,
        event: Value,
    },
    TransferProgress {
        request_id: String,
        bytes: u64,
        total: Option<u64>,
    },
    FileSaved {
        request_id: String,
        path: String,
        bytes: u64,
    },
    Selection {
        request_id: String,
        path: Option<String>,
    },
    Connection {
        request_id: String,
        endpoint: String,
        mode: crate::sidecar::ConnectionMode,
        data_dir: Option<String>,
        log_path: Option<String>,
        diagnostic_log_path: Option<String>,
    },
}

#[derive(Clone, Debug, Deserialize)]
pub struct Subscription {
    pub subscription_id: String,
    pub session_id: Option<String>,
    pub run_id: Option<String>,
    pub after: Option<String>,
    #[serde(default)]
    pub exclude_deltas: bool,
}

pub type EventSink = std::sync::Arc<dyn Fn(BridgeEvent) -> bool + Send + Sync>;
