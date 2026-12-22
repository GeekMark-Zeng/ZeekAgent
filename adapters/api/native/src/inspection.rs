//! Explicitly invoked offline history inspection. No application, writer,
//! dispatcher, browser host, provider or workspace watcher is constructed.
use std::{
    convert::Infallible,
    net::{Ipv4Addr, SocketAddr},
    path::PathBuf,
    sync::Arc,
    time::Duration,
};

use axum::{
    Json, Router,
    extract::{ConnectInfo, Request, State},
    http::{HeaderValue, Method, header},
    response::{
        IntoResponse, Response, Sse,
        sse::{Event, KeepAlive},
    },
};
use serde_json::json;
use tokio::{net::TcpListener, sync::watch};
use zeekagent_domain::{Reply, new_id};
use zeekagent_storage::{Error, Result, events::Subscription, history::Inspection};

use super::{Catalog, access, fail, response};

const NOTICE: &str =
    "History review is read-only. Switch to the active service to perform this action.";
const PUBLIC: &[&str] = &["getHealth", "getCapabilities", "streamEvents"];

pub struct InspectionServer {
    listener: TcpListener,
    app: Arc<Review>,
}

struct Review {
    address: SocketAddr,
    catalog: Catalog,
    store: Inspection,
    stop: watch::Sender<bool>,
}

impl InspectionServer {
    pub async fn bind(address: SocketAddr, data: PathBuf, digest: &str) -> Result<Self> {
        if address.ip() != Ipv4Addr::LOCALHOST
            || digest.len() != 64
            || !digest
                .bytes()
                .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
        {
            return Err(Error::invalid(
                "History review requires 127.0.0.1 and an exact review digest.",
            ));
        }
        let expected = digest.to_owned();
        // Bind only after the reviewed projection, all retained inputs and
        // database integrity checks succeed against the supplied identity.
        let (catalog, store) = tokio::task::spawn_blocking(move || {
            let mut exposed = Inspection::READS.to_vec();
            exposed.push(PUBLIC);
            let catalog = Catalog::load(&exposed)?;
            let store = Inspection::open(&data, &expected)?;
            Ok::<_, Error>((catalog, store))
        })
        .await
        .map_err(|_| Error::unavailable())??;
        let listener = TcpListener::bind(address)
            .await
            .map_err(|_| Error::unavailable())?;
        let address = listener.local_addr().map_err(|_| Error::unavailable())?;
        Ok(Self {
            listener,
            app: Arc::new(Review {
                address,
                catalog,
                store,
                stop: watch::channel(false).0,
            }),
        })
    }
    pub fn address(&self) -> SocketAddr {
        self.app.address
    }
    pub async fn serve(self, stop: impl Future<Output = ()> + Send + 'static) -> Result<()> {
        let shutdown = self.app.stop.clone();
        let router = Router::new().fallback(handle).with_state(self.app);
        axum::serve(
            self.listener,
            router.into_make_service_with_connect_info::<SocketAddr>(),
        )
        .with_graceful_shutdown(async move {
            stop.await;
            shutdown.send_replace(true);
        })
        .await
        .map_err(|_| Error::unavailable())
    }
}

fn denied() -> Error {
    Error::new(403, "permission_denied", NOTICE).details(json!({"reason":"history_review"}))
}

async fn handle(
    State(app): State<Arc<Review>>,
    ConnectInfo(peer): ConnectInfo<SocketAddr>,
    request: Request,
) -> Response {
    let id = new_id("req");
    let mut result = dispatch(&app, peer, request)
        .await
        .unwrap_or_else(|e| fail(e, &id));
    let headers = result.headers_mut();
    access::decorate(headers, &id, None);
    headers.insert(
        "x-zeekagent-mode",
        HeaderValue::from_static("history-review"),
    );
    headers.insert(
        header::CACHE_CONTROL,
        HeaderValue::from_static("no-store, no-transform"),
    );
    headers.insert("referrer-policy", HeaderValue::from_static("no-referrer"));
    result
}

async fn dispatch(app: &Review, peer: SocketAddr, request: Request) -> Result<Response> {
    // A paired desktop host uses a literal loopback endpoint and no browser
    // origin. No origin or host from the archived configuration is trusted.
    let headers = request.headers();
    access::check(peer, app.address.port(), headers, &[])?;
    if access::one(headers, "host")? != Some(app.address.to_string().as_str())
        || request.uri().authority().is_some()
    {
        return Err(Error::new(
            403,
            "host_rejected",
            "Use the exact review listener address.",
        ));
    }
    if *app.stop.borrow() {
        return Err(Error::unavailable());
    }
    if request.method() != Method::GET
        || headers.contains_key(header::TRANSFER_ENCODING)
        || access::one(headers, "content-length")?.is_some_and(|n| n != "0")
        || headers.contains_key(header::IF_MATCH)
        || headers.contains_key("idempotency-key")
    {
        return Err(denied());
    }
    let path = request.uri().path();
    match path {
        "/readyz" => {
            return response(Reply::json(
                200,
                json!({"status":"ready","mode":"history-review"}),
            ));
        }
        "/openapi.json" => return Ok(Json(&app.catalog.openapi).into_response()),
        _ => (),
    }
    let (spec, mut call) = app.catalog.resolve(path, "GET").map_err(|err| {
        if matches!(err.status, 405 | 501) {
            denied()
        } else {
            err
        }
    })?;
    spec.parameters(&mut call, request.uri().query().unwrap_or(""))?;
    let note = json!({"code":"history_review","severity":"info","path":null,
        "details":{"read_only":true},"message":NOTICE});
    let reply = match call.operation.as_str() {
        "getHealth" => Reply::json(
            200,
            json!({"status":"ok","storage":"ready",
            "service_version":env!("CARGO_PKG_VERSION"),"diagnostics":[note]}),
        ),
        "getCapabilities" => Reply::json(
            200,
            json!({
                "api_version":"v1","openapi_version":"3.1.0","workflow_node_types":[],
                "execution_backends":[],"pty":false,"client_authentication":"none",
                "limits":app.store.limits(),"implemented_operations":app.catalog.implemented,
                "diagnostics":[note]
            }),
        ),
        "streamEvents" => {
            let scope = Subscription::new(
                call.query.get("session_id").cloned(),
                call.query.get("run_id").cloned(),
                call.query
                    .get("exclude_deltas")
                    .is_some_and(|s| s == "true"),
            )?;
            let cursor = access::one(headers, "last-event-id")?
                .filter(|s| !s.is_empty())
                .map(str::to_owned)
                .or_else(|| call.query.get("after").cloned());
            app.store.subscribe(scope, cursor).await?;
            let mut stop = app.stop.subscribe();
            let frames = async_stream::stream! {
                yield Ok::<_,Infallible>(Event::default().comment("history-review"));
                let _=stop.wait_for(|closed|*closed).await;
            };
            return Ok(Sse::new(frames)
                .keep_alive(
                    KeepAlive::new()
                        .interval(Duration::from_secs(12))
                        .text("history-review"),
                )
                .into_response());
        }
        _ => app.store.read(call).await?,
    };
    response(reply)
}
