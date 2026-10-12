use super::SidecarPaths;
use crate::transport::ClientError;
use serde::Deserialize;
use std::{fs::OpenOptions, io::Write, process::Stdio, time::Duration};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    process::{Child, Command},
    task::JoinHandle,
};

pub(super) struct OwnedService {
    pub endpoint: String,
    child: Child,
    drain: Option<JoinHandle<()>>,
}
#[derive(Deserialize)]
struct Ready {
    nonce: String,
    endpoint: String,
    pid: u32,
}

#[derive(Deserialize)]
struct StartupFailure {
    nonce: String,
    reason: StartupFailureReason,
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum StartupFailureReason {
    DatabaseIncompatible,
}

impl OwnedService {
    pub async fn start(
        paths: &SidecarPaths,
        timeout: Duration,
        stop: &tokio_util::sync::CancellationToken,
    ) -> Result<Self, ClientError> {
        if !paths.executable.is_file() || !paths.runtime.join("studio_core.py").is_file() {
            return Err(ClientError::new(
                "sidecar_missing",
                "Bundled CoreService is missing. Run npm run prepare:sidecar or reinstall Studio.",
            ));
        }
        std::fs::create_dir_all(&paths.data_dir)?;
        let log_parent = paths
            .log_path
            .parent()
            .ok_or_else(|| ClientError::new("sidecar_log", "Missing log directory."))?;
        std::fs::create_dir_all(log_parent)?;
        if paths
            .log_path
            .metadata()
            .is_ok_and(|metadata| metadata.len() > 2 * 1024 * 1024)
        {
            let _ = std::fs::remove_file(paths.log_path.with_extension("previous.log"));
            std::fs::rename(
                &paths.log_path,
                paths.log_path.with_extension("previous.log"),
            )?;
        }
        let mut log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&paths.log_path)?;
        let nonce = uuid::Uuid::new_v4().to_string();
        let mut command = Command::new(&paths.executable);
        command
            .arg(&paths.runtime)
            .arg("--data-dir")
            .arg(&paths.data_dir)
            .arg("--nonce")
            .arg(&nonce)
            .current_dir(&paths.data_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log.try_clone()?))
            .env("PYTHONFAULTHANDLER", "1")
            .kill_on_drop(true);
        #[cfg(windows)]
        command.creation_flags(0x08000000);
        let child = command.spawn().map_err(|error| {
            ClientError::new(
                "sidecar_start_failed",
                format!("Unable to start bundled CoreService: {error}"),
            )
        })?;
        let mut owned = Self {
            endpoint: String::new(),
            child,
            drain: None,
        };
        crate::diagnostics::record(
            "service_started",
            serde_json::json!({"pid": owned.child.id()}),
        );
        let stdout = owned.child.stdout.take().expect("Piped sidecar output");
        let mut lines = BufReader::new(stdout).lines();
        let ready = tokio::time::timeout(timeout, async {
            while let Some(line) = lines.next_line().await? {
                if let Some(payload) = line.strip_prefix("STUDIO_CORE_ERROR ") {
                    let failure: StartupFailure = serde_json::from_str(payload).map_err(|_| {
                        ClientError::new("sidecar_protocol", "Invalid sidecar startup message.")
                    })?;
                    if failure.nonce != nonce {
                        return Err(ClientError::new(
                            "sidecar_protocol",
                            "Sidecar startup identity did not match this launch.",
                        ));
                    }
                    return Err(match failure.reason {
                        StartupFailureReason::DatabaseIncompatible => ClientError::new(
                            "sidecar_database_incompatible",
                            "This data directory cannot be opened by the current service. Existing files were preserved. Use a new data directory.",
                        ),
                    });
                }
                if let Some(payload) = line.strip_prefix("STUDIO_CORE_READY ") {
                    let ready: Ready = serde_json::from_str(payload).map_err(|_| {
                        ClientError::new("sidecar_protocol", "Invalid sidecar readiness message.")
                    })?;
                    let url = url::Url::parse(&ready.endpoint).map_err(|_| {
                        ClientError::new("sidecar_protocol", "Invalid sidecar address.")
                    })?;
                    if ready.nonce != nonce
                        || ready.pid == 0
                        || url.scheme() != "http"
                        || url.host_str() != Some("127.0.0.1")
                        || url.port().is_none()
                        || url.path() != "/"
                        || !url.username().is_empty()
                        || url.password().is_some()
                        || url.query().is_some()
                        || url.fragment().is_some()
                    {
                        return Err(ClientError::new(
                            "sidecar_protocol",
                            "Sidecar readiness identity did not match this launch.",
                        ));
                    }
                    return Ok(url.to_string());
                }
            }
            Err(ClientError::new(
                "sidecar_exited",
                "Bundled CoreService exited before becoming ready. Check the sidecar log and data directory lock.",
            ))
        });
        let result = tokio::select! {
            result = ready => result,
            _ = stop.cancelled() => Ok(Err(ClientError::new("studio_exiting", "Studio is shutting down."))),
        };
        match result {
            Ok(Ok(endpoint)) => {
                let _ = writeln!(log, "Studio CoreService ready: {endpoint}");
                owned.endpoint = endpoint;
                crate::diagnostics::record(
                    "service_ready",
                    serde_json::json!({"pid": owned.child.id()}),
                );
                owned.drain = Some(tokio::spawn(async move {
                    while lines.next_line().await.is_ok_and(|line| line.is_some()) {}
                    crate::diagnostics::record("service_output_closed", serde_json::json!({}));
                }));
                Ok(owned)
            }
            error => {
                owned.shutdown().await;
                let mut error = match error {
                    Ok(Err(error)) => error,
                    _ => ClientError::new(
                        "sidecar_timeout",
                        "Bundled CoreService did not become ready within the startup deadline.",
                    ),
                };
                error.details =
                    serde_json::json!({ "log_path": paths.log_path, "data_dir": paths.data_dir });
                Err(error)
            }
        }
    }

    pub fn is_running(&mut self) -> Result<bool, ClientError> {
        let status = self.child.try_wait()?;
        if let Some(status) = status {
            crate::diagnostics::record(
                "service_exit_observed",
                serde_json::json!({"status": status.to_string(), "code": status.code()}),
            );
        }
        Ok(status.is_none())
    }

    pub async fn shutdown(&mut self) {
        crate::diagnostics::record(
            "service_stop_requested",
            serde_json::json!({"pid": self.child.id()}),
        );
        if let Some(mut input) = self.child.stdin.take() {
            let _ =
                tokio::time::timeout(Duration::from_secs(1), input.write_all(b"shutdown\n")).await;
            drop(input);
        }
        if tokio::time::timeout(Duration::from_secs(22), self.child.wait())
            .await
            .is_err()
        {
            let _ = self.child.kill().await;
        }
        if let Some(drain) = self.drain.take() {
            drain.abort();
        }
        if let Ok(Some(status)) = self.child.try_wait() {
            crate::diagnostics::record(
                "service_stopped",
                serde_json::json!({"status": status.to_string(), "code": status.code()}),
            );
        }
    }
}
impl Drop for OwnedService {
    fn drop(&mut self) {
        if let Some(drain) = self.drain.take() {
            drain.abort();
        }
    }
}
