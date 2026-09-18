use crate::transport::{ClientError, ServiceResponse};
use futures_util::{StreamExt, stream};
use serde::{Deserialize, Serialize};
use std::{io::ErrorKind, path::Path, time::Duration};
use tokio_util::sync::CancellationToken;

#[derive(Clone, Deserialize)]
pub struct WorkspaceDirectory {
    pub workspace_id: String,
    pub root_path: String,
}

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum DirectoryStatus {
    Available,
    Missing,
    Inaccessible,
    Unknown,
}

#[derive(Serialize)]
struct DirectoryResult {
    workspace_id: String,
    root_path: String,
    status: DirectoryStatus,
}

/// Inspect metadata only; never create, remove or read files in a workspace.
pub async fn inspect(
    directories: Vec<WorkspaceDirectory>,
    cancel: CancellationToken,
) -> Result<ServiceResponse, ClientError> {
    if directories.len() > 200 || directories.iter().any(|item| item.root_path.len() > 32768) {
        return Err(ClientError::new(
            "invalid_request",
            "Too many workspace directories.",
        ));
    }
    let checks = stream::iter(directories)
        .map(|directory| async move {
            let path = Path::new(&directory.root_path);
            let status = if !path.is_absolute() {
                DirectoryStatus::Unknown
            } else {
                match tokio::time::timeout(Duration::from_secs(2), tokio::fs::metadata(path)).await
                {
                    Ok(Ok(metadata)) if metadata.is_dir() => DirectoryStatus::Available,
                    Ok(Ok(_)) => DirectoryStatus::Missing,
                    Ok(Err(error))
                        if [ErrorKind::NotFound, ErrorKind::NotADirectory]
                            .contains(&error.kind()) =>
                    {
                        DirectoryStatus::Missing
                    }
                    Ok(Err(error)) if error.kind() == ErrorKind::PermissionDenied => {
                        DirectoryStatus::Inaccessible
                    }
                    _ => DirectoryStatus::Unknown,
                }
            };
            DirectoryResult {
                workspace_id: directory.workspace_id,
                root_path: directory.root_path,
                status,
            }
        })
        .buffered(8)
        .collect::<Vec<_>>();
    let items = tokio::select! {
        _ = cancel.cancelled() => return Err(ClientError::cancelled()),
        items = checks => items,
    };
    Ok(ServiceResponse {
        status: 200,
        headers: Default::default(),
        data: serde_json::json!({ "items": items }),
        body_base64: None,
    })
}
