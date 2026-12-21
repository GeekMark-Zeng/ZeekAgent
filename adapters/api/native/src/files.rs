use axum::{
    body::Body,
    extract::{FromRequest, Multipart, Request},
    http::{HeaderMap, HeaderValue, StatusCode, header},
    response::{IntoResponse, Response},
};
use serde_json::{Value, json};
use zeekagent_storage::{Error, Result, Store, artifacts};

use super::{fail, response};

pub async fn upload(store: &Store, request: Request, key: &str) -> Result<Response> {
    let invalid = || {
        Error::new(
            422,
            "invalid_request",
            "Expected one file and distinct metadata fields.",
        )
    };
    let mut form = Multipart::from_request(request, &())
        .await
        .map_err(|_| invalid())?;
    let mut meta = json!({});
    let mut data = None;
    let mut declared = String::new();
    let mut original = None;
    while let Some(field) = form.next_field().await.map_err(|e| {
        if e.status() == StatusCode::PAYLOAD_TOO_LARGE {
            Error::new(413, "payload_too_large", "The request is too large.")
        } else {
            invalid()
        }
    })? {
        let name = field.name().ok_or_else(invalid)?.to_owned();
        match name.as_str() {
            "file" if data.is_none() && field.file_name().is_some() => {
                original = field.file_name().map(str::to_owned);
                declared = field.content_type().unwrap_or_default().into();
                let bytes = field.bytes().await.map_err(|e| {
                    if e.status() == StatusCode::PAYLOAD_TOO_LARGE {
                        Error::new(413, "payload_too_large", "The request is too large.")
                    } else {
                        invalid()
                    }
                })?;
                data = Some(bytes.to_vec());
            }
            "purpose" | "filename" | "session_id"
                if meta.get(&name).is_none() && field.file_name().is_none() =>
            {
                let bytes = field.bytes().await.map_err(|_| invalid())?;
                let text = std::str::from_utf8(&bytes).map_err(|_| invalid())?;
                meta[&name] = Value::String(text.into());
            }
            _ => return Err(invalid()),
        }
    }
    if meta.get("filename").is_none() {
        meta["filename"] = json!(original);
    }
    response(artifacts::upload(store, meta, key, data.ok_or_else(invalid)?, declared).await?)
}

fn range(spec: &str, size: usize) -> Option<(usize, usize)> {
    let (start, end) = spec.strip_prefix("bytes=")?.split_once('-')?;
    if size == 0
        || start.len() > 20
        || end.len() > 20
        || !start.bytes().chain(end.bytes()).all(|b| b.is_ascii_digit())
    {
        return None;
    }
    let (left, right) = if start.is_empty() {
        (size.saturating_sub(end.parse().ok()?), size - 1)
    } else {
        let right = if end.is_empty() {
            size - 1
        } else {
            (size - 1).min(end.parse().ok()?)
        };
        (start.parse().ok()?, right)
    };
    (left <= right && right < size).then_some((left, right))
}

fn value(s: &str) -> Result<HeaderValue> {
    HeaderValue::from_str(s).map_err(|_| Error::unavailable())
}

pub async fn download(
    store: &Store,
    id: String,
    headers: &HeaderMap,
    request_id: &str,
) -> Result<Response> {
    let (meta, bytes) = artifacts::download(store, id.clone()).await?;
    let size = bytes.len();
    let mut content = axum::body::Bytes::from(bytes);
    let mut status = StatusCode::OK;
    let mut extra = HeaderMap::new();
    if headers.contains_key(header::RANGE) {
        let Some((start, end)) = super::access::one(headers, "range")
            .ok()
            .flatten()
            .and_then(|s| range(s, size))
        else {
            let mut error = fail(
                Error::new(
                    416,
                    "range_not_satisfiable",
                    "Expected a valid single byte range.",
                ),
                request_id,
            );
            error
                .headers_mut()
                .insert(header::CONTENT_RANGE, value(&format!("bytes */{size}"))?);
            return Ok(error);
        };
        extra.insert(
            header::CONTENT_RANGE,
            value(&format!("bytes {start}-{end}/{size}"))?,
        );
        status = StatusCode::PARTIAL_CONTENT;
        content = content.slice(start..=end);
    }
    extra.insert(
        header::CONTENT_TYPE,
        value(meta["media_type"].as_str().ok_or_else(Error::unavailable)?)?,
    );
    extra.insert(header::ACCEPT_RANGES, HeaderValue::from_static("bytes"));
    let etag = meta["digest"].as_str().ok_or_else(Error::unavailable)?;
    extra.insert(header::ETAG, value(&format!("\"{etag}\""))?);
    let name = meta["filename"].as_str().unwrap_or(&id);
    const ENCODE: &percent_encoding::AsciiSet = &percent_encoding::NON_ALPHANUMERIC
        .remove(b'.')
        .remove(b'-')
        .remove(b'~')
        .remove(b'_');
    let encoded = percent_encoding::utf8_percent_encode(name, ENCODE);
    extra.insert(
        header::CONTENT_DISPOSITION,
        value(&format!("attachment; filename*=UTF-8''{encoded}"))?,
    );
    Ok((status, extra, Body::from(content)).into_response())
}
