use crate::DecodeError;
use serde_json::{Map, Value};

pub(crate) fn parse(data: &str) -> Result<Value, DecodeError> {
    zeekagent_domain::strict_json(data).map_err(|_| DecodeError::InvalidMessage)
}

pub(crate) fn arguments(data: &str) -> Result<Map<String, Value>, DecodeError> {
    match parse(data) {
        Ok(Value::Object(map)) => Ok(map),
        _ => Err(DecodeError::ToolCall),
    }
}
