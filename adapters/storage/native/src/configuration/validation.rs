//! Reuse the published wire schema, pin every reference to the embedded contract.
//! Service-side and offline reads also enforce the non-schema ownership rules.
use super::{Error, Result, invalid};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    net::IpAddr,
    sync::{Arc, LazyLock, Mutex},
};

static DOCUMENT: LazyLock<Value> = LazyLock::new(|| {
    serde_json::from_str(include_str!(
        "../../../../../contracts/api/openapi/openapi.json"
    ))
    .expect("checked-in API contract")
});
static SCHEMAS: LazyLock<Mutex<BTreeMap<&'static str, Arc<jsonschema::Validator>>>> =
    LazyLock::new(Mutex::default);

fn collect(node: &Value, defs: &mut Value) -> Result<()> {
    if let Some(reference) = node.get("$ref").and_then(Value::as_str) {
        let name = reference
            .strip_prefix("#/components/schemas/")
            .ok_or_else(Error::unavailable)?;
        if defs.get(name).is_none() {
            let target = DOCUMENT["components"]["schemas"]
                .get(name)
                .ok_or_else(Error::unavailable)?;
            defs[name] = target.clone();
            collect(target, defs)?;
        }
    }
    match node {
        Value::Array(arr) => {
            for item in arr {
                collect(item, defs)?
            }
        }
        Value::Object(map) => {
            for (keyword, item) in map {
                match keyword.as_str() {
                    // Literal instances can contain arbitrary keys, including
                    // references belonging to a nested workflow document.
                    "examples" | "example" | "default" | "enum" | "const" => (),
                    // A property named "default" still contains a real schema.
                    "properties" | "patternProperties" | "dependentSchemas" | "$defs"
                    | "definitions" => {
                        for schema in item.as_object().ok_or_else(Error::unavailable)?.values() {
                            collect(schema, defs)?;
                        }
                    }
                    _ => collect(item, defs)?,
                }
            }
        }
        _ => (),
    }
    Ok(())
}

pub(crate) fn schema(name: &'static str) -> Result<Value> {
    let schema = json!({"$ref":format!("#/components/schemas/{name}")});
    let mut defs = json!({});
    collect(&schema, &mut defs)?;
    Ok(json!({"components":{"schemas":defs},"allOf":[schema]}))
}

fn contract(name: &'static str) -> Result<Arc<jsonschema::Validator>> {
    let mut cache = SCHEMAS.lock().map_err(|_| Error::unavailable())?;
    if let Some(v) = cache.get(name) {
        return Ok(v.clone());
    }
    let check = schema(name)?;
    let validator = Arc::new(
        jsonschema::options()
            .with_draft(jsonschema::Draft::Draft202012)
            .build(&check)
            .map_err(|_| Error::unavailable())?,
    );
    cache.insert(name, validator.clone());
    Ok(validator)
}

pub(crate) fn check(name: &'static str, value: &Value) -> Result<()> {
    if !contract(name)?.is_valid(value) {
        return Err(invalid("The configuration does not satisfy its schema.")
            .details(json!({"schema":name})));
    }
    Ok(())
}

pub(super) fn known(name: &str, field: &str) -> bool {
    DOCUMENT["components"]["schemas"][name]["properties"]
        .get(field)
        .is_some()
}

pub(super) fn origin(value: &str) -> bool {
    let Some(raw) = value
        .strip_prefix("http://")
        .or_else(|| value.strip_prefix("https://"))
    else {
        return false;
    };
    if raw
        .chars()
        .any(|c| c.is_control() || c.is_whitespace() || "@?#/\\%".contains(c))
    {
        return false;
    }
    let (host, port) = if let Some(rest) = raw.strip_prefix('[') {
        let Some((addr, tail)) = rest.split_once(']') else {
            return false;
        };
        if !addr
            .parse::<std::net::Ipv6Addr>()
            .is_ok_and(|v| v.is_loopback())
        {
            return false;
        }
        (addr, tail)
    } else {
        let parts = raw.split_at(raw.find(':').unwrap_or(raw.len()));
        if !parts.0.eq_ignore_ascii_case("localhost")
            && !parts.0.parse::<IpAddr>().is_ok_and(|v| v.is_loopback())
        {
            return false;
        }
        parts
    };
    !host.is_empty()
        && (port.is_empty()
            || port.strip_prefix(':').is_some_and(|v| {
                v.bytes().all(|c| c.is_ascii_digit()) && v.parse::<u16>().is_ok_and(|n| n > 0)
            }))
}
