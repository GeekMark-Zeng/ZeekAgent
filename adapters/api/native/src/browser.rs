//! Desktop-private browser leases. These paths deliberately do not appear in
//! OpenAPI, tool catalogs or renderer IPC.
use std::convert::Infallible;
use std::sync::Arc;
use std::time::Duration;

use axum::body::to_bytes;
use axum::extract::Request;
use axum::http::{Method, header};
use axum::response::{
    IntoResponse, Json, Response, Sse,
    sse::{Event, KeepAlive},
};
use serde_json::{Value, json};
use zeekagent_browser::Error as BrowserError;
use zeekagent_storage::{Error, Result};

use super::{App, access, transport};

fn rejection(source: BrowserError) -> Error {
    let (status, category) = match source {
        BrowserError::Pairing | BrowserError::Denied => (403, "permission_denied"),
        BrowserError::Conflict => (409, "dependency_conflict"),
        BrowserError::Capability => (409, "invalid_request"),
        BrowserError::Invalid => (422, "invalid_request"),
        BrowserError::Unavailable | BrowserError::Busy => (503, "dependency_unavailable"),
        BrowserError::Unknown => (409, "recovery_required"),
    };
    Error::new(status, category, &source.to_string())
}

fn no_cache(response: impl IntoResponse) -> Response {
    ([(header::CACHE_CONTROL, "no-store")], response).into_response()
}

fn stream(app: &App, mut reader: zeekagent_browser::Events) -> Response {
    let mut stop = app.stop.subscribe();
    let frames = async_stream::stream! {
        loop {
            if *stop.borrow() { break; }
            tokio::select! {
                _=stop.changed()=> break,
                message=reader.recv()=> {
                    let Some(value) = message else {break;};
                    yield Ok::<_,Infallible>(Event::default().data(value.to_string()));
                }
            }
        }
    };
    no_cache(
        Sse::new(frames).keep_alive(
            KeepAlive::new()
                .interval(Duration::from_secs(5))
                .text("heartbeat"),
        ),
    )
}

fn resource_path(query: Option<&str>) -> Result<String> {
    let raw = query.ok_or_else(Error::missing)?;
    if raw.len() > 50 * 1024 || !raw.starts_with("path=") || raw.contains('&') {
        return Err(rejection(BrowserError::Invalid));
    }
    let value = percent_encoding::percent_decode_str(&raw[5..])
        .decode_utf8()
        .map_err(|_| rejection(BrowserError::Invalid))?;
    if value.is_empty() || value.chars().count() > 4096 {
        return Err(rejection(BrowserError::Invalid));
    }
    Ok(value.into_owned())
}

async fn body(request: Request, limit: usize) -> Result<Value> {
    if !access::one(request.headers(), "content-type")?
        .and_then(|s| s.split(';').next())
        .is_some_and(|s| s.trim().eq_ignore_ascii_case("application/json"))
    {
        return Err(Error::new(
            415,
            "unsupported_media_type",
            "Expected a JSON browser request.",
        ));
    }
    let bytes = to_bytes(request.into_body(), limit).await.map_err(|_| {
        Error::new(
            413,
            "payload_too_large",
            "Browser control frame exceeds its byte limit.",
        )
    })?;
    if bytes.len() > 64 * 1024 {
        tokio::task::spawn_blocking(move || {
            transport::parse_json(&bytes, super::DocumentLimits::default())
        })
        .await
        .map_err(|_| Error::unavailable())?
    } else {
        transport::parse_json(&bytes, super::DocumentLimits::default())
    }
}

pub(super) async fn dispatch(app: Arc<App>, request: Request) -> Result<Response> {
    let headers = request.headers();
    let pairing = || rejection(BrowserError::Pairing);
    if headers.contains_key(header::ORIGIN) {
        return Err(pairing());
    }
    let key = access::one(headers, "x-zeek-browser-key")
        .map_err(|_| pairing())?
        .ok_or_else(pairing)?;
    let control = app.browser.authenticate(key).map_err(rejection)?;
    let epoch = access::one(headers, "x-zeek-browser-epoch")?
        .unwrap_or_default()
        .to_owned();
    let attempt = access::one(headers, "x-zeek-browser-claim")?
        .unwrap_or_default()
        .to_owned();
    let path = request
        .uri()
        .path()
        .strip_prefix("/api/v1/")
        .ok_or_else(Error::missing)?
        .to_owned();
    let parts: Vec<_> = path.split('/').collect();
    if request.method() == Method::GET {
        return match parts.as_slice() {
            ["browser-hosts", id, "events"] if *id == epoch && request.uri().query().is_none() => {
                Ok(stream(&app, control.events(&epoch).map_err(rejection)?))
            }
            ["browser-executions", id, "resources"] => {
                let target = resource_path(request.uri().query())?;
                let bytes = control
                    .resource(&epoch, id, &target)
                    .await
                    .map_err(rejection)?;
                Ok(no_cache(bytes))
            }
            _ => Err(rejection(BrowserError::Denied)),
        };
    }
    if request.method() != Method::POST || request.uri().query().is_some() {
        return Err(Error::missing());
    }
    let reply = match parts.as_slice() {
        ["browser-hosts", "register"] if epoch.is_empty() => {
            let active = control
                .register(body(request, 4096).await?)
                .map_err(rejection)?;
            json!({"epoch":active,"host_id":active})
        }
        ["browser-hosts", "reconnect"] => {
            if body(request, 64).await? != json!({}) {
                return Err(rejection(BrowserError::Invalid));
            }
            let active = control.reconnect(&epoch).map_err(rejection)?;
            json!({"epoch":active,"host_id":active})
        }
        ["browser-hosts", id, "claims"] if *id == epoch => {
            let request = body(request, 256).await?;
            let execution = request["execution_id"]
                .as_str()
                .ok_or_else(|| rejection(BrowserError::Invalid))?;
            if request != json!({"execution_id":execution}) {
                return Err(rejection(BrowserError::Invalid));
            }
            control
                .claim(&epoch, execution, &attempt)
                .await
                .map_err(rejection)?
        }
        ["browser-executions", id, "claim-failure"] => {
            if body(request, 64).await? != json!({}) {
                return Err(rejection(BrowserError::Invalid));
            }
            control
                .claim_failure(&epoch, id, &attempt)
                .await
                .map_err(rejection)?
        }
        ["browser-executions", id, "reports"] => {
            let report = body(request, 2 * 1024 * 1024).await?;
            control
                .report(&epoch, id, report)
                .await
                .map_err(rejection)?
        }
        #[cfg(windows)]
        ["browser-executions", id, "application"] => control
            .application(&epoch, id, body(request, 2 * 1024 * 1024).await?)
            .await
            .map_err(rejection)?,
        _ => return Err(rejection(BrowserError::Denied)),
    };
    Ok(no_cache(Json(reply)))
}
