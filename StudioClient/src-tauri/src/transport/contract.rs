use super::{ClientError, ServiceRequest};
use serde::Deserialize;
use std::sync::OnceLock;
use url::{Host, Url};

#[derive(Debug, Deserialize)]
pub struct Parameter {
    pub name: String,
    pub location: String,
    pub required: bool,
}
#[derive(Debug, Deserialize)]
pub struct Operation {
    pub id: String,
    pub method: String,
    pub path: String,
    pub parameters: Vec<Parameter>,
    pub content_type: Option<String>,
}
pub fn operation(id: &str) -> Result<&'static Operation, ClientError> {
    static CONTRACT: OnceLock<Vec<Operation>> = OnceLock::new();
    CONTRACT
        .get_or_init(|| {
            serde_json::from_str(include_str!("../../contract/operations.json"))
                .expect("Generated contract is valid")
        })
        .iter()
        .find(|operation| operation.id == id)
        .ok_or_else(|| {
            ClientError::new(
                "unknown_operation",
                "This operation is not in the CoreService contract.",
            )
        })
}
pub fn validate_endpoint(value: &str) -> Result<Url, ClientError> {
    let url = Url::parse(value)
        .map_err(|_| ClientError::new("invalid_endpoint", "Enter a valid loopback service URL."))?;
    let local = match url.host() {
        Some(Host::Ipv4(ip)) => ip.is_loopback(),
        Some(Host::Ipv6(ip)) => ip.is_loopback(),
        Some(Host::Domain(host)) => host == "localhost",
        _ => false,
    };
    if !local
        || !["http", "https"].contains(&url.scheme())
        || !url.username().is_empty()
        || url.password().is_some()
        || !["", "/"].contains(&url.path())
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err(ClientError::new(
            "invalid_endpoint",
            "CoreService must use a loopback HTTP(S) origin without credentials, a path or query.",
        ));
    }
    Ok(url)
}
pub fn prepare_request(base: &Url, input: &ServiceRequest) -> Result<Url, ClientError> {
    uuid::Uuid::parse_str(&input.request_id).map_err(|_| {
        ClientError::new("invalid_request_id", "A UUID request identity is required.")
    })?;
    let spec = operation(&input.operation)?;
    for parameter in &spec.parameters {
        let present = match parameter.location.as_str() {
            "path" => input
                .path
                .get(&parameter.name)
                .is_some_and(|v| !v.is_empty()),
            "query" => input
                .query
                .get(&parameter.name)
                .is_some_and(|v| !v.is_null()),
            "header" => input
                .headers
                .iter()
                .any(|(key, value)| key.eq_ignore_ascii_case(&parameter.name) && !value.is_empty()),
            _ => true,
        };
        if parameter.required && !present && parameter.name != "Idempotency-Key" {
            return Err(ClientError::new(
                "missing_parameter",
                format!("{} is required.", parameter.name),
            ));
        }
    }
    for (location, names) in [
        ("path", input.path.keys().collect::<Vec<_>>()),
        ("query", input.query.keys().collect()),
        ("header", input.headers.keys().collect()),
    ] {
        for name in names {
            if !spec
                .parameters
                .iter()
                .any(|p| p.location == location && p.name.eq_ignore_ascii_case(name))
            {
                return Err(ClientError::new(
                    "unknown_parameter",
                    format!("Unexpected {location} parameter: {name}"),
                ));
            }
        }
    }
    let mut url = base.clone();
    {
        let mut segments = url
            .path_segments_mut()
            .map_err(|_| ClientError::new("invalid_endpoint", "Invalid base URL."))?;
        segments.clear();
        for segment in spec.path.trim_start_matches('/').split('/') {
            let value = if segment.starts_with('{') {
                &input.path[&segment[1..segment.len() - 1]]
            } else {
                segment
            };
            if [".", ".."].contains(&value) {
                return Err(ClientError::new(
                    "invalid_path",
                    "Relative path segments are not resource IDs.",
                ));
            }
            segments.push(value);
        }
    }
    if !input.query.is_empty() {
        let mut pairs = url.query_pairs_mut();
        for (name, value) in &input.query {
            if value.is_null() {
                continue;
            }
            let values = value
                .as_array()
                .cloned()
                .unwrap_or_else(|| vec![value.clone()]);
            for value in values {
                if value.is_object() || value.is_array() {
                    return Err(ClientError::new(
                        "invalid_query",
                        "Query values must be scalar or scalar lists.",
                    ));
                }
                pairs.append_pair(
                    name,
                    &value
                        .as_str()
                        .map(str::to_owned)
                        .unwrap_or_else(|| value.to_string()),
                );
            }
        }
    }
    Ok(url)
}
