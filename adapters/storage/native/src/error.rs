use serde_json::{Value, json};
use thiserror::Error;

use crate::DatabaseError;

pub type Result<T> = std::result::Result<T, Error>;

/// Never pass raw SQLite diagnostics, statement text or filesystem paths to clients.
#[derive(Debug, Error)]
#[error("{code}: {message}")]
pub struct Error {
    pub status: u16,
    pub code: String,
    pub message: String,
    pub details: Value,
    pub retryable: bool,
}

impl Error {
    pub fn new(status: u16, code: &str, message: &str) -> Self {
        Self {
            status,
            code: code.into(),
            message: message.into(),
            details: json!({}),
            retryable: false,
        }
    }

    pub fn details(mut self, value: Value) -> Self {
        self.details = value;
        self
    }

    pub fn retryable(mut self) -> Self {
        self.retryable = true;
        self
    }

    pub fn invalid(message: &str) -> Self {
        Self::new(400, "invalid_request", message)
    }

    pub fn missing() -> Self {
        Self::new(404, "resource_not_found", "Resource not found.")
    }

    pub fn outstanding() -> Self {
        Self::new(
            503,
            "operation_result_unknown",
            "Reconcile this request using its original identity.",
        )
    }

    pub fn unavailable() -> Self {
        Self::new(503, "dependency_unavailable", "Storage is unavailable.")
    }

    pub fn wire(&self, request_id: &str) -> Value {
        json!({"error":{
            "code":self.code, "message":self.message, "details":self.details,
            "retryable":self.retryable, "request_id":request_id
        }})
    }
}

impl From<DatabaseError> for Error {
    fn from(err: DatabaseError) -> Self {
        match err {
            DatabaseError::UnknownOutcome | DatabaseError::Unconfirmed(_) => Self::outstanding(),
            DatabaseError::Sql(e) => e.into(),
            _ => Self::unavailable(),
        }
    }
}

impl From<rusqlite::Error> for Error {
    fn from(err: rusqlite::Error) -> Self {
        use rusqlite::ErrorCode::{DatabaseBusy, DatabaseLocked};
        match err.sqlite_error_code() {
            Some(DatabaseBusy | DatabaseLocked) => Self::unavailable().retryable(),
            _ => Self::unavailable(),
        }
    }
}

impl From<serde_json::Error> for Error {
    fn from(_: serde_json::Error) -> Self {
        Self::new(500, "internal_error", "A stored representation is invalid.")
    }
}
