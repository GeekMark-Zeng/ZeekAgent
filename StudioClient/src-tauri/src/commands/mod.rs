mod native;
use crate::sidecar::ConnectionMode;
use crate::transport::*;
pub use native::*;
use std::sync::Arc;
use tauri::{State, ipc::Channel};

pub use crate::bridge::BridgeState;
pub(super) fn sink(channel: Channel<BridgeEvent>) -> EventSink {
    Arc::new(move |event| channel.send(event).is_ok())
}
pub(super) fn send_result(
    id: String,
    result: Result<ServiceResponse, ClientError>,
    channel: &Channel<BridgeEvent>,
) {
    let event = match result {
        Ok(response) => BridgeEvent::Response {
            request_id: id,
            response,
        },
        Err(error) => BridgeEvent::Error {
            request_id: id,
            error,
        },
    };
    let _ = channel.send(event);
}
#[tauri::command]
pub async fn service_request(
    request: ServiceRequest,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let result = state.request(&request).await;
    send_result(request.request_id, result, &on_event);
    Ok(())
}

#[tauri::command]
pub async fn provider_runtime(
    request_id: String,
    request: crate::provider_runtime::RuntimeRequest,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let result = state.provider_runtime(&request_id, &request).await;
    send_result(request_id, result, &on_event);
    Ok(())
}
#[tauri::command]
pub async fn subscribe_events(
    subscription: Subscription,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let id = subscription.subscription_id.clone();
    let (client, cancel) = match state.begin(&id) {
        Ok(connection) => connection,
        Err(error) => {
            let _ = on_event.send(BridgeEvent::Error {
                request_id: id,
                error,
            });
            return Ok(());
        }
    };
    let active = state.active.clone();
    tauri::async_runtime::spawn(async move {
        client.subscribe(subscription, cancel, sink(on_event)).await;
        active.lock().expect("Request lock").remove(&id);
    });
    Ok(())
}
#[tauri::command]
pub fn cancel_request(request_id: String, state: State<'_, BridgeState>) {
    state.cancel(&request_id);
}
#[tauri::command]
pub async fn connection(
    request_id: String,
    endpoint: Option<String>,
    mode: Option<ConnectionMode>,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let result = state.configure(endpoint, mode).await;
    let event = match result {
        Ok(info) => BridgeEvent::Connection {
            request_id,
            endpoint: info.endpoint,
            mode: info.mode,
            data_dir: info.data_dir,
            log_path: info.log_path,
            diagnostic_log_path: crate::diagnostics::path(),
        },
        Err(error) => BridgeEvent::Error { request_id, error },
    };
    let _ = on_event.send(event);
    Ok(())
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DiagnosticSource {
    Window,
    Promise,
    React,
}

#[tauri::command]
pub fn record_client_diagnostic(source: DiagnosticSource, category: String, stack: String) {
    let source = match source {
        DiagnosticSource::Window => "window",
        DiagnosticSource::Promise => "promise",
        DiagnosticSource::React => "react",
    };
    crate::diagnostics::record(
        if category == "HeapUsage" {
            "frontend_memory"
        } else {
            "frontend_error"
        },
        serde_json::json!({
            "source": source,
            "category": category.chars().filter(|c| c.is_ascii_alphanumeric()).take(64).collect::<String>(),
            "stack": stack.chars().take(8192).collect::<String>(),
        }),
    );
}
