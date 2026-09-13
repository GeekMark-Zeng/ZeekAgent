mod process;

use crate::transport::{ClientError, CoreClient};
use process::OwnedService;
use serde::{Deserialize, Serialize};
use std::{
    path::PathBuf,
    sync::atomic::{AtomicBool, Ordering},
    time::Duration,
};
use tokio::sync::Mutex;

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ConnectionMode {
    #[default]
    Managed,
    External,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct ConnectionConfig {
    #[serde(default)]
    pub mode: ConnectionMode,
    #[serde(default = "default_endpoint")]
    pub endpoint: String,
}
fn default_endpoint() -> String {
    "http://127.0.0.1:8765".into()
}
impl Default for ConnectionConfig {
    fn default() -> Self {
        Self {
            mode: ConnectionMode::Managed,
            endpoint: default_endpoint(),
        }
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct ConnectionInfo {
    pub mode: ConnectionMode,
    pub endpoint: String,
    pub data_dir: Option<String>,
    pub log_path: Option<String>,
}

#[derive(Clone)]
pub struct SidecarPaths {
    pub executable: PathBuf,
    pub runtime: PathBuf,
    pub data_dir: PathBuf,
    pub log_path: PathBuf,
    pub config_path: PathBuf,
}
impl SidecarPaths {
    pub fn with_profile(mut self, profile: &std::path::Path) -> Result<Self, ClientError> {
        if !profile.is_absolute() {
            return Err(ClientError::new(
                "invalid_profile",
                "STUDIO_PROFILE_DIR must be an absolute directory.",
            ));
        }
        self.data_dir = profile.join(
            self.data_dir
                .file_name()
                .unwrap_or_else(|| std::ffi::OsStr::new("core")),
        );
        self.log_path = profile.join("logs").join(
            self.log_path
                .file_name()
                .unwrap_or_else(|| std::ffi::OsStr::new("core.log")),
        );
        self.config_path = profile.join("connection.json");
        Ok(self)
    }
}

struct Inner {
    config: ConnectionConfig,
    process: Option<OwnedService>,
}
pub struct ServiceManager {
    paths: SidecarPaths,
    inner: Mutex<Inner>,
    stopping: AtomicBool,
    startup_timeout: Duration,
    stop: tokio_util::sync::CancellationToken,
}
impl ServiceManager {
    pub fn new(paths: SidecarPaths) -> Result<Self, ClientError> {
        let config = match std::fs::read(&paths.config_path) {
            Ok(bytes) => serde_json::from_slice(&bytes).map_err(|_| {
                ClientError::new(
                    "configuration_error",
                    "Unable to read connection.json. Repair the file before starting Studio.",
                )
            })?,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                ConnectionConfig::default()
            }
            Err(error) => return Err(error.into()),
        };
        Ok(Self {
            paths,
            inner: Mutex::new(Inner {
                config,
                process: None,
            }),
            stopping: AtomicBool::new(false),
            startup_timeout: Duration::from_secs(60),
            stop: tokio_util::sync::CancellationToken::new(),
        })
    }

    pub fn with_startup_timeout(mut self, timeout: Duration) -> Self {
        self.startup_timeout = timeout;
        self
    }

    pub async fn connect(
        &self,
        endpoint: Option<String>,
        mode: Option<ConnectionMode>,
    ) -> Result<ConnectionInfo, ClientError> {
        let mut inner = self.inner.lock().await;
        if self.stopping.load(Ordering::SeqCst) {
            return Err(ClientError::new(
                "studio_exiting",
                "Studio is shutting down.",
            ));
        }
        let mut config = inner.config.clone();
        if let Some(mode) = mode {
            config.mode = mode;
        }
        if let Some(endpoint) = endpoint {
            config.endpoint = CoreClient::new(&endpoint)?.endpoint().into();
        }
        // Validate before persisting or touching an existing owned process.
        if config.mode == ConnectionMode::External {
            CoreClient::new(&config.endpoint)?;
        }
        self.save(&config)?;
        inner.config = config.clone();
        if config.mode == ConnectionMode::External {
            // Switching the UI does not interrupt tasks in a previously started sidecar.
            // Its lifetime remains owned by Studio until application exit.
            return Ok(ConnectionInfo {
                mode: config.mode,
                endpoint: config.endpoint,
                data_dir: None,
                log_path: None,
            });
        }
        if let Some(child) = inner.process.as_mut() {
            if child.is_running()? {
                return Ok(self.info(child.endpoint.clone()));
            }
        }
        inner.process = None;
        let child = OwnedService::start(&self.paths, self.startup_timeout, &self.stop).await?;
        let info = self.info(child.endpoint.clone());
        inner.process = Some(child);
        Ok(info)
    }

    fn info(&self, endpoint: String) -> ConnectionInfo {
        ConnectionInfo {
            mode: ConnectionMode::Managed,
            endpoint,
            data_dir: Some(self.paths.data_dir.display().to_string()),
            log_path: Some(self.paths.log_path.display().to_string()),
        }
    }

    pub(crate) async fn runtime_paths(&self, endpoint: &str) -> Result<SidecarPaths, ClientError> {
        let inner = self.inner.lock().await;
        if inner.config.mode != ConnectionMode::Managed
            || inner
                .process
                .as_ref()
                .is_none_or(|process| process.endpoint != endpoint)
        {
            return Err(ClientError::new(
                "managed_service_required",
                "Install SDK dependencies in the built-in service, or use the external service CLI and enter its runtime reference.",
            ));
        }
        Ok(self.paths.clone())
    }

    fn save(&self, config: &ConnectionConfig) -> Result<(), ClientError> {
        let parent = self.paths.config_path.parent().ok_or_else(|| {
            ClientError::new("configuration_error", "Missing configuration directory.")
        })?;
        std::fs::create_dir_all(parent)?;
        let mut temporary = tempfile::NamedTempFile::new_in(parent)?;
        serde_json::to_writer(&mut temporary, config).map_err(|_| {
            ClientError::new("configuration_error", "Unable to save connection settings.")
        })?;
        temporary
            .persist(&self.paths.config_path)
            .map_err(|error| ClientError::from(error.error))?;
        Ok(())
    }

    pub async fn shutdown(&self) {
        self.stopping.store(true, Ordering::SeqCst);
        self.stop.cancel();
        if let Some(mut child) = self.inner.lock().await.process.take() {
            child.shutdown().await;
        }
    }
}
