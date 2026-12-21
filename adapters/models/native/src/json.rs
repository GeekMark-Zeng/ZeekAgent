//! Reject duplicate keys, including nested tool arguments, before making a routing decision.

use std::fmt;

use serde::Deserialize;
use serde::de::{Error, MapAccess, SeqAccess, Visitor};
use serde_json::{Map, Number, Value};

use crate::DecodeError;

struct UniqueValue(Value);

struct JsonVisitor;

impl<'de> Visitor<'de> for JsonVisitor {
    type Value = UniqueValue;

    fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("a JSON value without duplicate object keys")
    }

    fn visit_bool<E>(self, value: bool) -> Result<Self::Value, E> {
        Ok(UniqueValue(Value::Bool(value)))
    }

    fn visit_i64<E>(self, value: i64) -> Result<Self::Value, E> {
        Ok(UniqueValue(Value::Number(value.into())))
    }

    fn visit_u64<E>(self, value: u64) -> Result<Self::Value, E> {
        Ok(UniqueValue(Value::Number(value.into())))
    }

    fn visit_f64<E: Error>(self, value: f64) -> Result<Self::Value, E> {
        // serde_json falls back to f64 for integers beyond i64/u64. Reject those
        // values rather than silently changing a tool identifier through rounding.
        if value <= i64::MIN as f64 || value >= u64::MAX as f64 {
            return Err(E::custom("number outside supported range"));
        }
        let number = Number::from_f64(value).ok_or_else(|| E::custom("invalid float"))?;
        Ok(UniqueValue(Value::Number(number)))
    }

    fn visit_str<E: Error>(self, value: &str) -> Result<Self::Value, E> {
        self.visit_string(value.to_owned())
    }

    fn visit_string<E>(self, value: String) -> Result<Self::Value, E> {
        Ok(UniqueValue(Value::String(value)))
    }

    fn visit_unit<E>(self) -> Result<Self::Value, E> {
        Ok(UniqueValue(Value::Null))
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Self::Value, A::Error> {
        let mut items = Vec::new();
        while let Some(UniqueValue(value)) = seq.next_element()? {
            items.push(value);
        }
        Ok(UniqueValue(Value::Array(items)))
    }

    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
        let mut items = Map::new();
        while let Some((key, UniqueValue(value))) = map.next_entry()? {
            if items.insert(key, value).is_some() {
                return Err(A::Error::custom("duplicate key"));
            }
        }
        Ok(UniqueValue(Value::Object(items)))
    }
}

impl<'de> Deserialize<'de> for UniqueValue {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        deserializer.deserialize_any(JsonVisitor)
    }
}

pub(crate) fn parse(data: &str) -> Result<Value, DecodeError> {
    serde_json::from_str::<UniqueValue>(data)
        .map(|v| v.0)
        .map_err(|_| DecodeError::InvalidMessage)
}

pub(crate) fn arguments(data: &str) -> Result<Map<String, Value>, DecodeError> {
    match parse(data) {
        Ok(Value::Object(map)) => Ok(map),
        _ => Err(DecodeError::ToolCall),
    }
}
