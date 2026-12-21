use std::{
    net::{IpAddr, SocketAddr},
    str::FromStr,
};

use axum::http::{HeaderMap, HeaderValue, header, uri::Authority};
use axum::response::{IntoResponse, Response};
use zeekagent_storage::{Error, Result};

const EXPOSE: &str = "ETag, Location, X-Request-ID, Retry-After, Content-Disposition, Content-Range, Accept-Ranges, Allow";
const METHODS: &str = "DELETE, GET, OPTIONS, PATCH, POST, PUT";
const HEADERS: &str = "content-type, idempotency-key, if-match, last-event-id, range, x-request-id";

pub fn one<'a>(headers: &'a HeaderMap, name: &'static str) -> Result<Option<&'a str>> {
    let mut all = headers.get_all(name).iter();
    let value = all.next();
    if all.next().is_some() {
        return Err(Error::invalid("The request contains a duplicate header."));
    }
    value
        .map(|v| {
            v.to_str()
                .map_err(|_| Error::invalid("Invalid header value."))
        })
        .transpose()
}

fn local(host: &str, port: Option<u16>) -> bool {
    if host
        .chars()
        .any(|c| c.is_whitespace() || c.is_control() || "@?#/\\%".contains(c))
        || host.ends_with(':')
    {
        return false;
    }
    let Ok(authority) = Authority::from_str(host) else {
        return false;
    };
    let raw = authority.host();
    let name = raw
        .strip_prefix('[')
        .and_then(|s| s.strip_suffix(']'))
        .unwrap_or(raw);
    if !name.eq_ignore_ascii_case("localhost")
        && !name.parse::<IpAddr>().is_ok_and(|ip| ip.is_loopback())
    {
        return false;
    }
    if host.len() == raw.len() {
        return true;
    }
    authority
        .port_u16()
        .is_some_and(|n| n != 0 && port.is_none_or(|p| n == p))
}

pub fn valid_origin(origin: &str) -> bool {
    origin
        .strip_prefix("http://")
        .or_else(|| origin.strip_prefix("https://"))
        .is_some_and(|h| local(h, None))
}

fn rejected() -> Error {
    Error::new(403, "origin_rejected", "The browser origin is not allowed.")
}

pub fn check(peer: SocketAddr, port: u16, headers: &HeaderMap, allowed: &[String]) -> Result<()> {
    if !peer.ip().is_loopback() {
        return Err(Error::new(
            403,
            "local_access_required",
            "Local access is required.",
        ));
    }
    if !one(headers, "host")
        .ok()
        .flatten()
        .is_some_and(|h| local(h, Some(port)))
    {
        return Err(Error::new(
            403,
            "host_rejected",
            "The Host header is not allowed.",
        ));
    }
    if let Some(origin) = one(headers, "origin").map_err(|_| rejected())?
        && !allowed.iter().any(|o| o == origin)
    {
        return Err(rejected());
    }
    Ok(())
}

pub fn preflight(headers: &HeaderMap) -> Result<Response> {
    let method = one(headers, "access-control-request-method")?.ok_or_else(rejected)?;
    if !headers.contains_key("origin") || !METHODS.split(", ").any(|m| m == method) {
        return Err(rejected());
    }
    if let Some(fields) = one(headers, "access-control-request-headers")? {
        for key in fields.split(',').map(str::trim).filter(|s| !s.is_empty()) {
            if !HEADERS.split(", ").any(|s| s.eq_ignore_ascii_case(key)) {
                return Err(rejected());
            }
        }
    }
    Ok((
        axum::http::StatusCode::NO_CONTENT,
        [
            (header::ACCESS_CONTROL_ALLOW_METHODS, METHODS),
            (header::ACCESS_CONTROL_ALLOW_HEADERS, HEADERS),
            (header::ACCESS_CONTROL_MAX_AGE, "600"),
            (
                header::VARY,
                "Access-Control-Request-Method, Access-Control-Request-Headers",
            ),
        ],
    )
        .into_response())
}

pub fn decorate(headers: &mut HeaderMap, request_id: &str, origin: Option<HeaderValue>) {
    headers.insert(
        "x-request-id",
        HeaderValue::from_str(request_id).expect("generated identifier"),
    );
    headers.insert(
        "x-content-type-options",
        HeaderValue::from_static("nosniff"),
    );
    if let Some(origin) = origin {
        headers.insert(header::ACCESS_CONTROL_ALLOW_ORIGIN, origin);
        headers.append(header::VARY, HeaderValue::from_static("Origin"));
        headers.insert(
            header::ACCESS_CONTROL_EXPOSE_HEADERS,
            HeaderValue::from_static(EXPOSE),
        );
    }
}
