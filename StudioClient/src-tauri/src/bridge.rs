use crate::{
    sidecar::{ConnectionInfo, ConnectionMode, ServiceManager, SidecarPaths},
    transport::*,
};
use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
};
use tokio_util::sync::CancellationToken;

pub struct BridgeState {
    client: Mutex<Option<CoreClient>>,
    pub(crate) active: Arc<Mutex<HashMap<String, CancellationToken>>>,
    service: ServiceManager,
    connection_lock: tokio::sync::Mutex<()>,
}
impl BridgeState {
    pub fn new(paths: SidecarPaths) -> Result<Self, ClientError> {
        Ok(Self {
            client: Mutex::new(None),
            active: Arc::new(Mutex::new(HashMap::new())),
            service: ServiceManager::new(paths)?,
            connection_lock: tokio::sync::Mutex::new(()),
        })
    }
    pub async fn configure(
        &self,
        endpoint: Option<String>,
        mode: Option<ConnectionMode>,
    ) -> Result<ConnectionInfo, ClientError> {
        let _guard = self.connection_lock.lock().await;
        self.disconnect();
        let info = self
            .service
            .connect(endpoint, mode)
            .await
            .map_err(|error| {
                crate::diagnostics::record(
                    "connection_failed",
                    serde_json::json!({"code": error.code}),
                );
                error
            })?;
        *self.client.lock().expect("Client lock") = Some(CoreClient::new(&info.endpoint)?);
        crate::diagnostics::record("connection_ready", serde_json::json!({"mode": info.mode}));
        Ok(info)
    }
    fn disconnect(&self) {
        let mut client = self.client.lock().expect("Client lock");
        *client = None;
        for token in self.active.lock().expect("Request lock").values() {
            token.cancel();
        }
    }
    pub async fn shutdown(&self) {
        self.disconnect();
        self.service.shutdown().await;
    }

    pub(crate) fn begin(&self, id: &str) -> Result<(CoreClient, CancellationToken), ClientError> {
        // Holding the client lock while registering makes connection changes cancel
        // every request bound to the previous address, including concurrent starts.
        let client = self.client.lock().expect("Client lock");
        let client = client.as_ref().ok_or_else(|| {
            ClientError::new(
                "service_not_ready",
                "Connect to the background service before sending requests.",
            )
        })?;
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
        Ok((client.clone(), token))
    }
    pub(crate) fn finish(&self, id: &str) {
        self.active.lock().expect("Request lock").remove(id);
    }
    pub fn cancel(&self, id: &str) {
        if let Some(token) = self.active.lock().expect("Request lock").get(id) {
            token.cancel();
        }
    }
    pub async fn request(&self, request: &ServiceRequest) -> Result<ServiceResponse, ClientError> {
        let (client, cancel) = self.begin(&request.request_id)?;
        let started = std::time::Instant::now();
        let result = client.request(request, &cancel).await;
        self.finish(&request.request_id);
        if let Err(error) = &result {
            if error.code != "client_cancelled" {
                crate::diagnostics::record(
                    "request_failed",
                    serde_json::json!({
                        "request_id": request.request_id, "operation": request.operation,
                        "code": error.code, "status": error.status, "elapsed_ms": started.elapsed().as_millis(),
                        "transport": if error.code == "connection_failed" { error.details.clone() } else { serde_json::Value::Null },
                    }),
                );
            }
        }
        result
    }
    pub async fn provider_runtime(
        &self,
        id: &str,
        request: &crate::provider_runtime::RuntimeRequest,
    ) -> Result<ServiceResponse, ClientError> {
        request.validate()?;
        let (client, cancel) = self.begin(id)?;
        let result = match self.service.runtime_paths(client.endpoint()).await {
            Ok(paths) => crate::provider_runtime::execute(paths, request, cancel).await,
            Err(error) => Err(error),
        };
        self.finish(id);
        result
    }
}
