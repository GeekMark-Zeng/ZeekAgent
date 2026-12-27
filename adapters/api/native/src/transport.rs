use std::sync::Arc;

use axum::{
    Json,
    body::to_bytes,
    extract::{ConnectInfo, Request, State},
    http::{HeaderValue, Method, StatusCode, header},
    response::{IntoResponse, Response},
};
use serde_json::{Value, json};
use zeekagent_domain::{Call, Reply, new_id, parse_version, strict_json};
use zeekagent_storage::{Error, RequestKey, Result, artifacts::UPLOAD_LIMIT};

use super::{App, access, event_io::Peer, files, stream};

pub fn fail(err: Error, id: &str) -> Response {
    let code = StatusCode::from_u16(err.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    (code, Json(err.wire(id))).into_response()
}

pub fn response(reply: Reply) -> Result<Response> {
    let status = StatusCode::from_u16(reply.status).map_err(|_| Error::unavailable())?;
    let mut resp = if status == StatusCode::NO_CONTENT {
        status.into_response()
    } else {
        (status, Json(reply.body)).into_response()
    };
    resp.headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    if let Some(version) = reply.version {
        resp.headers_mut().insert(
            header::ETAG,
            HeaderValue::from_str(&format!("\"{version}\"")).map_err(|_| Error::unavailable())?,
        );
    }
    if let Some(location) = reply.location {
        resp.headers_mut().insert(
            header::LOCATION,
            HeaderValue::from_str(&location).map_err(|_| Error::unavailable())?,
        );
    }
    Ok(resp)
}

pub async fn handle(
    State(app): State<Arc<App>>,
    ConnectInfo(peer): ConnectInfo<Peer>,
    request: Request,
) -> Response {
    let id = new_id("req");
    let callback = request.method() == Method::GET
        && request.uri().path().starts_with("/api/v1/authorizations/");
    let check = access::check(
        peer.address,
        app.address.port(),
        request.headers(),
        &app.origins,
    );
    let origin = check
        .is_ok()
        .then(|| request.headers().get(header::ORIGIN).cloned())
        .flatten();
    let reply = match check {
        Ok(()) => dispatch(app, request, &id).await,
        Err(error) => Err(error),
    };
    let mut result = reply.unwrap_or_else(|err| fail(err, &id));
    peer.responding(&result);
    access::decorate(result.headers_mut(), &id, origin);
    if callback {
        result
            .headers_mut()
            .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
        result
            .headers_mut()
            .insert("referrer-policy", HeaderValue::from_static("no-referrer"));
    }
    result
}

fn limits(data: &Value, bounds: super::DocumentLimits) -> Result<()> {
    let mut stack = vec![(data, 0)];
    let mut count = 0;
    while let Some((item, depth)) = stack.pop() {
        count += 1;
        if depth > bounds.max_depth || count > bounds.max_items {
            return Err(Error::new(
                413,
                "payload_too_large",
                "JSON structure is too large.",
            ));
        }
        match item {
            Value::Array(items) => stack.extend(items.iter().map(|item| (item, depth + 1))),
            Value::Object(items) => stack.extend(items.values().map(|item| (item, depth + 1))),
            _ => (),
        }
    }
    Ok(())
}

pub(super) fn parse_json(bytes: &[u8], bounds: super::DocumentLimits) -> Result<Value> {
    let invalid = || Error::invalid("The request body is not valid JSON.");
    let raw = std::str::from_utf8(bytes).map_err(|_| invalid())?;
    let value = strict_json(raw).map_err(|_| invalid())?;
    limits(&value, bounds)?;
    Ok(value)
}

async fn dispatch(app: Arc<App>, request: Request, id: &str) -> Result<Response> {
    let headers = request.headers();
    let path = request.uri().path().to_string();
    let method = request.method().clone();
    if *app.stop.borrow() {
        return Err(Error::unavailable());
    }
    if path.starts_with("/api/v1/browser-hosts/") || path.starts_with("/api/v1/browser-executions/")
    {
        return super::browser::dispatch(app, request).await;
    }
    if method == Method::OPTIONS && headers.contains_key(header::ACCESS_CONTROL_REQUEST_METHOD) {
        return access::preflight(headers);
    }
    if method == Method::GET {
        match path.as_str() {
            "/readyz" => {
                app.store.read(|_| Ok(())).await?;
                return response(Reply::json(200, json!({"status":"ready"})));
            }
            "/openapi.json" => return Ok(Json(&app.catalog.openapi).into_response()),
            _ => (),
        }
    }
    let (spec, mut call) = app.catalog.resolve(&path, method.as_str())?;
    if let Err(err) = spec.parameters(&mut call, request.uri().query().unwrap_or("")) {
        if call.operation != "streamEvents" {
            zeekagent_storage::conversations::check_container(&app.store, &call).await?;
        }
        return Err(err);
    }
    call.epoch = app.store.epoch().into();
    if call.operation == "completeAuthorizationCallback" {
        if method != Method::GET
            || access::one(headers, "host")? != Some(app.address.to_string().as_str())
        {
            return Err(Error::new(
                403,
                "host_rejected",
                "The callback listener does not match the authorization.",
            ));
        }
        // The authorization owns a single-use transaction. Never construct a
        // generic idempotency key, request log or history entry from its query.
        return response(zeekagent_storage::configuration::dispatch(&app.store, call, None).await?);
    }
    #[cfg(windows)]
    if call.operation == "streamWorkspaceFileEvents" {
        return stream::workspace(app, call).await;
    }
    #[cfg(windows)]
    if call.operation == "getWorkspacePreview" {
        return response(zeekagent_storage::execution::read_workspace(&app.store, call).await?);
    }
    if call.operation == "listProcessBrowserScreenshots" {
        return response(zeekagent_storage::effects::screenshots(&app.store, call).await?);
    }
    if call.operation == "streamEvents" {
        return stream::start(
            app,
            call,
            access::one(headers, "last-event-id")?.map(str::to_owned),
        )
        .await;
    }
    if matches!(
        call.operation.as_str(),
        "listProviderIntegrations" | "getProviderIntegration"
    ) {
        let mut reply = invoke(app, call, None, false).await?;
        reply.body.sort_all_objects();
        let digest = zeekagent_storage::effects::digest(&reply.body)?;
        let mut out = response(reply)?;
        out.headers_mut().insert(
            header::ETAG,
            HeaderValue::from_str(&format!("\"{digest}\"")).map_err(|_| Error::unavailable())?,
        );
        return Ok(out);
    }
    if call.operation == "getArtifactContent" {
        let artifact = call
            .parameter("artifact_id")
            .ok_or_else(Error::missing)?
            .to_owned();
        return files::download(&app.store, artifact, headers, id).await;
    }
    if spec.versioned {
        let raw = access::one(headers, "if-match")?
            .ok_or_else(|| Error::new(428, "version_required", "If-Match is required."))?;
        call.version = Some(
            parse_version(raw)
                .ok_or_else(|| Error::invalid("If-Match must be a strong resource ETag."))?,
        );
    }
    let key = if spec.idempotent {
        let value = access::one(headers, "idempotency-key")?
            .filter(|v| !v.trim().is_empty() && v.chars().count() <= 200)
            .ok_or_else(|| Error::invalid("A valid Idempotency-Key is required."))?;
        Some(value.to_owned())
    } else {
        None
    };
    if matches!(method, Method::POST | Method::PUT | Method::PATCH) {
        let mime = access::one(headers, "content-type")?
            .unwrap_or_default()
            .split(';')
            .next()
            .unwrap_or_default()
            .trim()
            .to_ascii_lowercase();
        if call.operation == "uploadArtifact" && mime == "multipart/form-data" {
            return files::upload(
                &app.store,
                request,
                key.as_deref().ok_or_else(Error::unavailable)?,
            )
            .await;
        }
        if call.operation == "uploadArtifact" && mime == "application/json" {
            return Err(Error::new(
                422,
                "invalid_request",
                "One uploaded file is required.",
            ));
        }
        if mime != "application/json" {
            return Err(Error::new(
                415,
                "unsupported_media_type",
                "Unsupported request body type.",
            ));
        }
        let bytes = to_bytes(request.into_body(), UPLOAD_LIMIT)
            .await
            .map_err(|_| Error::new(413, "payload_too_large", "The request is too large."))?;
        let bounds = app.documents;
        call.body = if bytes.len() > 64 * 1024 {
            tokio::task::spawn_blocking(move || parse_json(&bytes, bounds))
                .await
                .map_err(|_| Error::unavailable())??
        } else {
            parse_json(&bytes, bounds)?
        };
        if let Err(err) = spec.validate(&call.body) {
            zeekagent_storage::conversations::check_container(&app.store, &call).await?;
            return Err(err);
        }
    }
    if write_epoch(&method, &call)
        && call.body["database_epoch"]
            .as_str()
            .or_else(|| call.query.get("database_epoch").map(String::as_str))
            != Some(call.epoch.as_str())
    {
        return Err(Error::new(
            409,
            "dependency_conflict",
            "The coordination database changed.",
        )
        .details(json!({"reason":"database_epoch_changed"})));
    }
    let identity = key
        .map(|v| RequestKey::new(method.as_str(), &path, &v, &call))
        .transpose()?;
    let write = method != Method::GET;
    // Completion is independent of a disconnected caller. Wake active
    // owners only after commit, and never once per streamed text fragment.
    if write
        && (matches!(
            call.operation.as_str(),
            "cancelRun"
                | "patchSession"
                | "patchWorkspace"
                | "deleteSession"
                | "deleteWorkspace"
                | "patchServiceSettings"
                | "cancelJob"
                | "compressContext"
                | "createTurn"
                | "stopProcess"
                | "revokeGrant"
                | "stopHyperTask"
                | "stopHyperObjective"
                | "updateHyperTaskExecutionSettings"
                | "deleteHyperConversation"
                | "updateHyperAgent"
        ) || zeekagent_storage::providers::OPERATIONS.contains(&call.operation.as_str()))
    {
        let reply = tokio::spawn(async move {
            let reply = invoke(app.clone(), call, identity, true).await?;
            app.controls
                .send_modify(|revision| *revision = revision.wrapping_add(1));
            Ok::<_, Error>(reply)
        })
        .await
        .map_err(|_| Error::unavailable())??;
        return response(reply);
    }
    response(invoke(app, call, identity, write).await?)
}

fn write_epoch(method: &Method, call: &Call) -> bool {
    *method != Method::GET && call.operation.contains("Hyper")
}

async fn invoke(
    app: Arc<App>,
    mut call: Call,
    key: Option<RequestKey>,
    write: bool,
) -> Result<Reply> {
    if !write && matches!(call.operation.as_str(), "getHealth" | "getCapabilities") {
        return app.status(&call.operation).await;
    }
    if !write && zeekagent_storage::execution::CHANGE_READS.contains(&call.operation.as_str()) {
        return zeekagent_storage::execution::read_changes(&app.store, call).await;
    }
    #[cfg(windows)]
    if !write && zeekagent_storage::execution::GIT_READS.contains(&call.operation.as_str()) {
        return zeekagent_storage::execution::read_git(
            &app.store,
            call,
            zeekagent_processes::git::read,
        )
        .await;
    }
    if zeekagent_storage::configuration::OPERATIONS.contains(&call.operation.as_str()) {
        call.prepared =
            json!({"running_settings":app.running,"service_limits":app.running["limits"]});
        return zeekagent_storage::configuration::dispatch(&app.store, call, key).await;
    }
    if zeekagent_storage::workflows::OPERATIONS.contains(&call.operation.as_str()) {
        return zeekagent_storage::workflows::dispatch(&app.store, call, key).await;
    }
    if zeekagent_storage::context::PROJECTED.contains(&call.operation.as_str()) {
        return zeekagent_storage::context::dispatch(&app.store, call, key).await;
    }
    if zeekagent_storage::memory::OPERATIONS.contains(&call.operation.as_str()) {
        return zeekagent_storage::memory::dispatch(&app.store, call, key).await;
    }
    if zeekagent_storage::providers::OPERATIONS.contains(&call.operation.as_str()) {
        call.prepared = json!({"service_limits":app.running["limits"]});
        return zeekagent_storage::providers::dispatch(&app.store, call, key).await;
    }
    let service = Arc::clone(&app);
    let profile = app.store.directory().to_owned();
    if let Some(key) = key {
        if matches!(
            call.operation.as_str(),
            "importWorkspace" | "exportWorkspace" | "createGitOperation"
        ) {
            return zeekagent_storage::conversations::transfer(&app.store, call, key).await;
        }
        if call.operation == "previewResume"
            || call.operation == "resumeRun" && call.body["action"] == "replay"
        {
            return zeekagent_storage::execution::replay_request(&app.store, call, key).await;
        }
        if call.operation == "resumeRun" && call.body["action"] == "continue" {
            return zeekagent_storage::execution::continue_request(&app.store, call, key).await;
        }
        let (call, key) = if matches!(
            call.operation.as_str(),
            "createSessionFromMessage" | "createTurn" | "retryTurn"
        ) {
            match zeekagent_storage::conversations::refresh_for_admission(&app.store, call, key)
                .await?
            {
                Ok(pending) => pending,
                Err(reply) => return Ok(reply),
            }
        } else {
            (call, key)
        };
        let (call, key) = if call.operation == "createTurn" {
            let guard = profile.clone();
            match zeekagent_storage::conversations::resolve_task(
                &app.store,
                call,
                key,
                move |db, call| super::prepare(db, call, &guard),
            )
            .await?
            {
                Ok(next) => next,
                Err(reply) => return Ok(reply),
            }
        } else {
            (call, key)
        };
        app.store
            .mutate(
                call,
                key,
                move |db, call| super::prepare(db, call, &profile),
                move |db, call| service.apply(db, call),
            )
            .await
    } else if write {
        let call = app
            .store
            .read(move |db| {
                super::prepare(db, &mut call, &profile)?;
                Ok(call)
            })
            .await?;
        app.store.write(move |db| service.apply(db, &call)).await
    } else {
        zeekagent_storage::execution::read_with_delivery(&app.store, call, move |db, request| {
            super::prepare(db, request, &profile)?;
            service.apply(db, request)
        })
        .await
    }
}
