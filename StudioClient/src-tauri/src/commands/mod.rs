mod native;
use crate::transport::*;
pub use native::*;
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    path::PathBuf,
    sync::{Arc, Mutex},
};
use tauri::{State, ipc::Channel};
use tokio_util::sync::CancellationToken;

pub struct BridgeState {
    client: Mutex<CoreClient>,
    active: Arc<Mutex<HashMap<String, CancellationToken>>>,
    config_path: PathBuf,
}
#[derive(Deserialize, Serialize)]
struct ConnectionConfig {
    endpoint: String,
}
impl BridgeState {
    pub fn new(config_path: PathBuf) -> Result<Self, ClientError> {
        let endpoint = std::fs::read(&config_path)
            .ok()
            .and_then(|data| serde_json::from_slice::<ConnectionConfig>(&data).ok())
            .map(|config| config.endpoint)
            .unwrap_or_else(|| "http://127.0.0.1:8765".into());
        Ok(Self {
            client: Mutex::new(
                CoreClient::new(&endpoint).or_else(|_| CoreClient::new("http://127.0.0.1:8765"))?,
            ),
            active: Arc::new(Mutex::new(HashMap::new())),
            config_path,
        })
    }
    fn client(&self) -> CoreClient {
        self.client.lock().expect("Client lock").clone()
    }
    fn register(&self, id: &str) -> Result<CancellationToken, ClientError> {
        uuid::Uuid::parse_str(id).map_err(|_| {
            ClientError::new("invalid_request_id", "A UUID request identity is required.")
        })?;
        let mut active = self.active.lock().expect("Request lock");
        if active.contains_key(id) {
            return Err(ClientError::new(
                "request_active",
                "This request is already active.",
            ));
        }
        let token = CancellationToken::new();
        active.insert(id.into(), token.clone());
        Ok(token)
    }
    fn finish(&self, id: &str) {
        self.active.lock().expect("Request lock").remove(id);
    }
}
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
    let result = match state.register(&request.request_id) {
        Ok(cancel) => {
            let result = state.client().request(&request, &cancel).await;
            state.finish(&request.request_id);
            result
        }
        Err(error) => Err(error),
    };
    send_result(request.request_id, result, &on_event);
    Ok(())
}
#[tauri::command]
pub async fn subscribe_events(
    subscription: Subscription,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let id = subscription.subscription_id.clone();
    let cancel = match state.register(&id) {
        Ok(cancel) => cancel,
        Err(error) => {
            let _ = on_event.send(BridgeEvent::Error {
                request_id: id,
                error,
            });
            return Ok(());
        }
    };
    let client = state.client();
    let active = state.active.clone();
    tauri::async_runtime::spawn(async move {
        client.subscribe(subscription, cancel, sink(on_event)).await;
        active.lock().expect("Request lock").remove(&id);
    });
    Ok(())
}
#[tauri::command]
pub fn cancel_request(request_id: String, state: State<'_, BridgeState>) {
    if let Some(token) = state.active.lock().expect("Request lock").get(&request_id) {
        token.cancel();
    }
}
#[tauri::command]
pub async fn connection(
    request_id: String,
    endpoint: Option<String>,
    on_event: Channel<BridgeEvent>,
    state: State<'_, BridgeState>,
) -> Result<(), ()> {
    let result = (|| -> Result<String, ClientError> {
        if let Some(endpoint) = endpoint {
            let client = CoreClient::new(&endpoint)?;
            let endpoint = client.endpoint().to_owned();
            let parent = state.config_path.parent().ok_or_else(|| {
                ClientError::new("configuration_error", "Missing configuration directory.")
            })?;
            std::fs::create_dir_all(parent)?;
            let mut temporary = tempfile::NamedTempFile::new_in(parent)?;
            serde_json::to_writer(
                &mut temporary,
                &ConnectionConfig {
                    endpoint: endpoint.clone(),
                },
            )
            .map_err(|_| {
                ClientError::new("configuration_error", "Unable to save connection settings.")
            })?;
            temporary
                .persist(&state.config_path)
                .map_err(|error| ClientError::from(error.error))?;
            for token in state.active.lock().expect("Request lock").values() {
                token.cancel();
            }
            *state.client.lock().expect("Client lock") = client;
        }
        Ok(state.client().endpoint().to_owned())
    })();
    let event = match result {
        Ok(endpoint) => BridgeEvent::Connection {
            request_id,
            endpoint,
        },
        Err(error) => BridgeEvent::Error { request_id, error },
    };
    let _ = on_event.send(event);
    Ok(())
}
