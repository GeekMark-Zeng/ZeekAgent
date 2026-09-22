use super::{BridgeState, send_result, sink};
use crate::transport::*;
use tauri::{AppHandle, State, ipc::Channel};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

#[tauri::command]
pub async fn list_system_fonts(request_id: String, on_event: Channel<BridgeEvent>) {
    send_result(request_id, crate::system_fonts::list().await, &on_event);
}

#[tauri::command]
pub async fn inspect_workspace_directories(
    request_id: String,
    directories: Vec<crate::workspace_directories::WorkspaceDirectory>,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let result = match state.begin(&request_id) {
        Ok((_, cancel)) => {
            let result = crate::workspace_directories::inspect(directories, cancel).await;
            state.finish(&request_id);
            result
        }
        Err(error) => Err(error),
    };
    send_result(request_id, result, &on_event);
    Ok(())
}

#[tauri::command]
pub async fn upload_file(
    app: AppHandle,
    request_id: String,
    purpose: String,
    session_id: Option<String>,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let (sender, receiver) = tokio::sync::oneshot::channel();
    app.dialog().file().pick_file(move |path| {
        let _ = sender.send(path);
    });
    let result = async {
        let selected = receiver
            .await
            .map_err(|_| ClientError::cancelled())?
            .ok_or_else(ClientError::cancelled)?;
        let path = selected
            .into_path()
            .map_err(|_| ClientError::new("invalid_file", "Select a local file."))?;
        let (client, cancel) = state.begin(&request_id)?;
        let result = client
            .upload(
                &request_id,
                &path,
                &purpose,
                session_id.as_deref(),
                &cancel,
                sink(on_event.clone()),
            )
            .await;
        state.finish(&request_id);
        result
    }
    .await;
    send_result(request_id, result, &on_event);
    Ok(())
}
#[tauri::command]
pub async fn download_file(
    app: AppHandle,
    request_id: String,
    artifact_id: String,
    filename: String,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let safe_name = std::path::Path::new(&filename)
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("artifact")
        .to_owned();
    let (sender, receiver) = tokio::sync::oneshot::channel();
    app.dialog()
        .file()
        .set_file_name(safe_name)
        .save_file(move |path| {
            let _ = sender.send(path);
        });
    let result = async {
        let selected = receiver
            .await
            .map_err(|_| ClientError::cancelled())?
            .ok_or_else(ClientError::cancelled)?;
        let path = selected
            .into_path()
            .map_err(|_| ClientError::new("invalid_file", "Select a local file."))?;
        let (client, cancel) = state.begin(&request_id)?;
        let result = client
            .download(
                &request_id,
                &artifact_id,
                &path,
                &cancel,
                sink(on_event.clone()),
            )
            .await;
        state.finish(&request_id);
        result.map(|bytes| (path, bytes))
    }
    .await;
    let event = match result {
        Ok((path, bytes)) => BridgeEvent::FileSaved {
            request_id,
            path: path.display().to_string(),
            bytes,
        },
        Err(error) => BridgeEvent::Error { request_id, error },
    };
    let _ = on_event.send(event);
    Ok(())
}
#[tauri::command]
pub async fn choose_directory(app: AppHandle, request_id: String, on_event: Channel<BridgeEvent>) {
    let (sender, receiver) = tokio::sync::oneshot::channel();
    app.dialog().file().pick_folder(move |path| {
        let _ = sender.send(path);
    });
    let path = receiver
        .await
        .ok()
        .flatten()
        .and_then(|path| path.into_path().ok())
        .map(|path| path.display().to_string());
    let _ = on_event.send(BridgeEvent::Selection { request_id, path });
}
#[tauri::command]
pub async fn open_external(
    app: AppHandle,
    request_id: String,
    url: String,
    on_event: Channel<BridgeEvent>,
) {
    let result = (|| -> Result<ServiceResponse, ClientError> {
        let parsed = url::Url::parse(&url)
            .map_err(|_| ClientError::new("invalid_url", "Invalid external URL."))?;
        if !["http", "https"].contains(&parsed.scheme())
            || parsed.host_str().is_none()
            || !parsed.username().is_empty()
            || parsed.password().is_some()
        {
            return Err(ClientError::new(
                "invalid_url",
                "Only HTTP(S) authorization links can be opened.",
            ));
        }
        app.opener()
            .open_url(url, None::<&str>)
            .map_err(|_| ClientError::new("open_failed", "Unable to open the system browser."))?;
        Ok(ServiceResponse {
            status: 204,
            headers: Default::default(),
            data: serde_json::Value::Null,
            body_base64: None,
        })
    })();
    send_result(request_id, result, &on_event);
}
