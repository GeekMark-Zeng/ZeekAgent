use crate::{
    sidecar::SidecarPaths,
    transport::{ClientError, ServiceResponse},
};
use serde::Deserialize;
use serde_json::Value;
use std::{collections::HashMap, process::Stdio, sync::OnceLock, time::Duration};
use tokio::{io::AsyncReadExt, process::Command};
use tokio_util::sync::CancellationToken;

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RuntimeAction {
    Inspect,
    Install,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RuntimeRequest {
    pub integration_id: String,
    pub action: RuntimeAction,
    pub proxy_env: Option<String>,
}

impl RuntimeRequest {
    pub fn validate(&self) -> Result<(), ClientError> {
        if !support(&self.integration_id).is_some_and(|entry| {
            entry["sdkPlatforms"]
                .as_array()
                .is_some_and(|platforms| !platforms.is_empty())
        }) {
            return Err(ClientError::new(
                "sdk_not_supported",
                "This integration has no bundled SDK installer.",
            ));
        }
        if let Some(name) = &self.proxy_env {
            if name.is_empty()
                || name.len() > 100
                || !name.bytes().enumerate().all(|(i, b)| {
                    b == b'_' || b.is_ascii_alphabetic() || (i > 0 && b.is_ascii_digit())
                })
            {
                return Err(ClientError::new(
                    "invalid_proxy_variable",
                    "Choose an environment variable name, not a proxy URL.",
                ));
            }
        }
        Ok(())
    }
}

fn support(id: &str) -> Option<&'static Value> {
    static SUPPORT: OnceLock<HashMap<String, Value>> = OnceLock::new();
    SUPPORT
        .get_or_init(|| {
            serde_json::from_str(include_str!("../contract/provider-support.json"))
                .expect("Generated provider support")
        })
        .get(id)
}

pub async fn execute(
    paths: SidecarPaths,
    request: &RuntimeRequest,
    cancel: CancellationToken,
) -> Result<ServiceResponse, ClientError> {
    request.validate()?;
    if !cfg!(windows)
        || !support(&request.integration_id).is_some_and(|entry| {
            entry["sdkPlatforms"]
                .as_array()
                .is_some_and(|platforms| platforms.iter().any(|platform| platform == "win32-amd64"))
        })
    {
        return Err(ClientError::new(
            "sdk_platform_unavailable",
            "Bundled SDK installation currently supports Windows x64. Install a matching platform lock with CoreService CLI.",
        ));
    }
    if cancel.is_cancelled() {
        return Err(cancelled());
    }
    if !paths.runtime.join("studio_provider_runtime.py").is_file() {
        return Err(ClientError::new(
            "sdk_installer_missing",
            "Update the bundled CoreService runtime before installing provider dependencies.",
        ));
    }
    let mut command = Command::new(&paths.executable);
    command
        .arg(&paths.runtime)
        .arg("--provider-runtime")
        .arg(match request.action {
            RuntimeAction::Inspect => "inspect",
            RuntimeAction::Install => "install",
        })
        .arg(&request.integration_id)
        .arg("--data-dir")
        .arg(&paths.data_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true);
    if let Some(name) = &request.proxy_env {
        command.arg("--proxy-env").arg(name);
    }
    #[cfg(windows)]
    command.creation_flags(0x08000000);
    let mut child = command.spawn().map_err(|_| {
        ClientError::new(
            "sdk_installer_failed",
            "Unable to start the bundled SDK installer.",
        )
    })?;
    let mut stdout = child
        .stdout
        .take()
        .expect("Piped installer output")
        .take(32769);
    let timeout = match request.action {
        RuntimeAction::Inspect => 30,
        RuntimeAction::Install => 660,
    };
    let result = tokio::select! {
        _ = cancel.cancelled() => Err(cancelled()),
        result = tokio::time::timeout(Duration::from_secs(timeout), async {
            let mut bytes = Vec::new();
            stdout.read_to_end(&mut bytes).await?;
            if bytes.len() > 32768 { return Err(ClientError::new("sdk_installer_output", "SDK installer exceeded its output limit.")); }
            let status = child.wait().await?;
            if !status.success() { return Err(ClientError::new("sdk_install_failed", "SDK setup failed. Check the platform, network, and selected proxy environment variable, then retry.")); }
            let data: Value = serde_json::from_slice(&bytes).map_err(|_| ClientError::new("sdk_installer_output", "Invalid SDK installer response."))?;
            validate_result(&data, request)?;
            Ok(ServiceResponse { status: 200, headers: Default::default(), data, body_base64: None })
        }) => result.unwrap_or_else(|_| Err(ClientError::new("sdk_install_timeout", "SDK setup timed out. Retry to resume installation of the same locked environment."))),
    };
    if result.is_err() {
        let _ = child.kill().await;
        let _ = child.wait().await;
    }
    result
}

fn cancelled() -> ClientError {
    ClientError::new(
        "sdk_install_cancelled",
        "SDK setup cancelled. No provider was created by the installer.",
    )
}

fn validate_result(data: &Value, request: &RuntimeRequest) -> Result<(), ClientError> {
    let reference = data["sdk_runtime_ref"].as_str().unwrap_or_default();
    if data["integration_id"].as_str() != Some(&request.integration_id)
        || !reference.starts_with("sdk_")
        || reference.len() != 68
        || !reference[4..]
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        || data["installed"].as_bool().is_none()
        || (matches!(request.action, RuntimeAction::Install) && data["installed"] != true)
    {
        return Err(ClientError::new(
            "sdk_installer_identity",
            "SDK installer returned an unexpected environment identity.",
        ));
    }
    Ok(())
}
