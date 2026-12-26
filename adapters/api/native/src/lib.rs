//! Loopback HTTP and event transport for the native service.
#![forbid(unsafe_code)]

mod access;
mod browser;
mod catalog;
mod event_io;
mod files;
mod inspection;
pub use inspection::InspectionServer;
mod stream;
mod transport;

use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::Arc;

use axum::{Router, extract::DefaultBodyLimit};
use serde_json::{Value, json};
use tokio::net::TcpListener;
use tokio::sync::watch;
pub use zeekagent_browser::Host as BrowserHost;
use zeekagent_domain::{Call, Reply};
use zeekagent_storage::{
    Error, Result, Store, artifacts,
    rusqlite::{Connection, OptionalExtension},
    settings,
};

use catalog::Catalog;
use transport::{fail, response};
use zeekagent_storage::{conversations, effects, execution, providers};

const BASE_ROUTES: &[&str] = &[
    "getHealth",
    "getCapabilities",
    "streamEvents",
    "getRun",
    "getJob",
    "uploadArtifact",
    "getArtifact",
    "getArtifactContent",
];

fn registered() -> [&'static [&'static str]; 12] {
    [
        BASE_ROUTES,
        zeekagent_storage::memory::OPERATIONS,
        zeekagent_storage::workflows::OPERATIONS,
        zeekagent_storage::hyper::OPERATIONS,
        zeekagent_storage::hyper::handoffs::OPERATIONS,
        zeekagent_storage::context::OPERATIONS,
        zeekagent_storage::delegations::OPERATIONS,
        zeekagent_storage::configuration::OPERATIONS,
        conversations::OPERATIONS,
        providers::OPERATIONS,
        effects::OPERATIONS,
        execution::OPERATIONS,
    ]
}

/// Generated from the same set as the live dispatcher. This reports route
/// registration, leaving behavioral checks to the differential test runner.
pub fn registered_surface() -> Result<Value> {
    Ok(Catalog::load(&registered())?.surface)
}

pub struct Server {
    address: SocketAddr,
    app: Arc<App>,
    listener: event_io::LocalListener,
    released: tokio::sync::oneshot::Receiver<()>,
}

/// Resources for the composition root. No mutable application state or
/// authority can be obtained by the HTTP client through this type.
pub struct Resources {
    pub store: Arc<Store>,
    pub browser: BrowserHost,
    pub settings: Value,
    pub shutdown: watch::Receiver<bool>,
    pub controls: watch::Receiver<u64>,
}

#[derive(Clone, Copy)]
pub struct DocumentLimits {
    pub max_depth: usize,
    pub max_items: usize,
}

impl Default for DocumentLimits {
    fn default() -> Self {
        Self {
            max_depth: 64,
            max_items: 100_000,
        }
    }
}

struct App {
    documents: DocumentLimits,
    address: SocketAddr,
    origins: Vec<String>,
    catalog: Catalog,
    store: Arc<Store>,
    browser: BrowserHost,
    running: Value,
    stop: watch::Sender<bool>,
    controls: watch::Sender<u64>,
    // Dropped after the store reference, including on detached HTTP connection tasks.
    _release: tokio::sync::oneshot::Sender<()>,
}

impl Server {
    pub async fn bind(address: SocketAddr, data: PathBuf, origins: Vec<String>) -> Result<Self> {
        Self::bind_paired(address, data, origins, BrowserHost::new(None)).await
    }

    pub async fn bind_paired(
        address: SocketAddr,
        data: PathBuf,
        origins: Vec<String>,
        browser: BrowserHost,
    ) -> Result<Self> {
        Self::bind_with_limits(address, data, origins, browser, DocumentLimits::default()).await
    }

    pub async fn bind_with_limits(
        address: SocketAddr,
        data: PathBuf,
        origins: Vec<String>,
        browser: BrowserHost,
        documents: DocumentLimits,
    ) -> Result<Self> {
        if documents.max_depth == 0 || documents.max_items == 0 {
            return Err(Error::invalid("Document limits must be positive."));
        }
        if !address.ip().is_loopback() || !origins.iter().all(|s| access::valid_origin(s)) {
            return Err(Error::invalid(
                "Expected a local listener and exact local origins.",
            ));
        }
        let listener = TcpListener::bind(address)
            .await
            .map_err(|_| Error::unavailable())?;
        let address = listener.local_addr().map_err(|_| Error::unavailable())?;
        let catalog = tokio::task::spawn_blocking(|| Catalog::load(&registered()))
            .await
            .map_err(|_| Error::unavailable())??;
        let store = Store::open_with_origins(data, origins.clone()).await?;
        zeekagent_storage::configuration::install_address(&store, address)?;
        zeekagent_storage::configuration::startup(&store).await?;
        let running = store.read(settings::read).await?;
        let origins = if origins.is_empty() {
            serde_json::from_value::<Vec<String>>(running["allowed_origins"].clone())?
        } else {
            origins
        };
        if !origins.iter().all(|s| access::valid_origin(s)) {
            return Err(Error::invalid("Invalid stored browser origins."));
        }
        let (stop, _) = watch::channel(false);
        let (release, released) = tokio::sync::oneshot::channel();
        let app = Arc::new(App {
            documents,
            address,
            origins,
            store: Arc::new(store),
            browser,
            catalog,
            running,
            stop,
            controls: watch::channel(0).0,
            _release: release,
        });
        Ok(Self {
            address,
            app,
            listener: event_io::LocalListener::new(listener),
            released,
        })
    }

    pub fn address(&self) -> SocketAddr {
        self.address
    }

    pub fn resources(&self) -> Resources {
        Resources {
            store: self.app.store.clone(),
            browser: self.app.browser.clone(),
            settings: self.app.running.clone(),
            shutdown: self.app.stop.subscribe(),
            controls: self.app.controls.subscribe(),
        }
    }

    pub async fn serve(self, shutdown: impl Future<Output = ()> + Send + 'static) -> Result<()> {
        let mut stopped = self.app.stop.subscribe();
        self.serve_with(shutdown, async move {
            let _ = stopped.wait_for(|stop| *stop).await;
            Ok(())
        })
        .await
    }

    /// Wait for both the dispatcher and transport before dropping storage.
    /// A failed dispatcher closes admission instead of leaving a healthy idle endpoint.
    pub async fn serve_with(
        self,
        shutdown: impl Future<Output = ()> + Send + 'static,
        workers: impl Future<Output = Result<()>> + Send + 'static,
    ) -> Result<()> {
        let app = self.app;
        let router = Router::new()
            .fallback(transport::handle)
            .layer(DefaultBodyLimit::max(artifacts::UPLOAD_LIMIT))
            .with_state(app.clone());
        let signal = app.stop.clone();
        let browser = app.browser.clone();
        let mut failed = signal.subscribe();
        let finally = signal.clone();
        let end_workers = signal.clone();
        let http = async move {
            let result = axum::serve(
                self.listener,
                router.into_make_service_with_connect_info::<event_io::Peer>(),
            )
            .with_graceful_shutdown(async move {
                tokio::select! {
                    _=shutdown=>{},
                    _=failed.wait_for(|stop| *stop)=>{},
                }
                signal.send_replace(true);
                browser.shutdown();
            })
            .await;
            finally.send_replace(true);
            result
        };
        let background = async move {
            let result = workers.await;
            end_workers.send_replace(true);
            result
        };
        let (result, executed) = tokio::join!(http, background);
        // Axum may have observed the last connection closing while its task
        // still owns the router. Wait for the actual final borrower to drop.
        let store = app.store.clone();
        app.browser.shutdown();
        drop(app);
        let _ = self.released.await;
        let store = Arc::try_unwrap(store).map_err(|_| Error::outstanding())?;
        store.shutdown().await?;
        executed?;
        result.map_err(|_| Error::unavailable())
    }
}

fn prepare(db: &Connection, call: &mut Call, profile: &std::path::Path) -> Result<()> {
    if matches!(
        call.operation.as_str(),
        "ensureHyperWorkspace" | "createHyperObjective" | "submitHyperObjectiveInput"
    ) {
        return zeekagent_storage::hyper::prepare_registration(db, call, profile);
    }
    if call.operation == "resolveOperation" {
        return zeekagent_storage::effects::prepare_resolution(db, call, profile);
    }
    if conversations::OPERATIONS.contains(&call.operation.as_str()) {
        conversations::prepare(db, call)?;
        let path = match call.operation.as_str() {
            "createWorkspace" | "reassociateWorkspace" => call.prepared["path"].as_str(),
            "patchSession" => call.prepared["root_path"].as_str(),
            "createSessionFromMessage" | "createTurn" => {
                call.prepared["workspace"]["root_path"].as_str()
            }
            _ => None,
        };
        if let Some(root) = path {
            let root = std::fs::canonicalize(root).map_err(|_| Error::unavailable())?;
            let image = std::env::current_exe()
                .and_then(std::fs::canonicalize)
                .map_err(|_| Error::unavailable())?;
            let bin = image.parent().ok_or_else(Error::unavailable)?;
            if root.starts_with(profile) || profile.starts_with(&root) || root.starts_with(bin) {
                return Err(Error::new(
                    403,
                    "permission_denied",
                    "A service directory is not a workspace.",
                ));
            }
        }
    }
    Ok(())
}

fn snapshot(db: &Connection, call: &Call) -> Result<Reply> {
    let (sql, key) = if call.operation == "getRun" {
        let id = call.parameter("run_id").ok_or_else(Error::missing)?;
        zeekagent_storage::visible_run(db, id)?;
        ("SELECT snapshot_json,version FROM zeek_runs WHERE id=?", id)
    } else {
        let id = call.parameter("job_id").ok_or_else(Error::missing)?;
        zeekagent_storage::visible_job(db, id)?;
        ("SELECT snapshot_json,version FROM zeek_jobs WHERE id=?", id)
    };
    let (raw, version) = db
        .query_row(sql, [key], |r| Ok((r.get::<_, String>(0)?, r.get(1)?)))
        .optional()?
        .ok_or_else(Error::missing)?;
    Ok(Reply::json(200, serde_json::from_str(&raw)?).version(version))
}

impl App {
    fn apply(&self, db: &Connection, call: &Call) -> Result<Reply> {
        match call.operation.as_str() {
            "getHealth" => Ok(Reply::json(
                200,
                json!({
                    "status":"ok", "service_version":env!("CARGO_PKG_VERSION"),"storage":"ready","diagnostics":[]
                }),
            )),
            "getCapabilities" => Ok(Reply::json(
                200,
                json!({
                    "api_version":"v1","openapi_version":"3.1.0","workflow_node_types":[],
                    "execution_backends":[],"pty":false,"client_authentication":"none",
                    "limits":self.running["limits"],"implemented_operations":self.catalog.implemented,
                    "diagnostics":[{"code":"implementation_in_progress","severity":"info","path":null,"details":{},
                        "message":"Only the listed operations are implemented in this release."}]
                }),
            )),
            "getRun" | "getJob" => snapshot(db, call),
            "getArtifact" => {
                let row = artifacts::get(
                    db,
                    call.parameter("artifact_id").ok_or_else(Error::missing)?,
                )?;
                let version = row["version"].as_i64().ok_or_else(Error::unavailable)?;
                Ok(Reply::json(200, row).version(version))
            }
            op if conversations::OPERATIONS.contains(&op) => conversations::handle(db, call),
            op if zeekagent_storage::context::OPERATIONS.contains(&op) => {
                zeekagent_storage::context::handle(db, call)
            }
            op if zeekagent_storage::hyper::OPERATIONS.contains(&op)
                || zeekagent_storage::hyper::handoffs::OPERATIONS.contains(&op) =>
            {
                zeekagent_storage::hyper::handle(db, call, &self.running["limits"])
            }
            op if execution::OPERATIONS.contains(&op) => execution::handle(db, call),
            op if zeekagent_storage::delegations::OPERATIONS.contains(&op) => {
                zeekagent_storage::delegations::handle(db, call)
            }
            op if effects::OPERATIONS.contains(&op) => effects::handle(db, call),
            _ => Err(Error::missing()),
        }
    }
}
