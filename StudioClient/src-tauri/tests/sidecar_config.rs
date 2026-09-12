use studio_client::sidecar::{ConnectionConfig, ConnectionMode, ServiceManager, SidecarPaths};
use studio_client::{bridge::BridgeState, transport::ServiceRequest};

#[tokio::test]
async fn requests_are_blocked_before_connection_and_after_failed_sidecar_startup() {
    let directory = tempfile::tempdir().unwrap();
    let bridge = BridgeState::new(paths(directory.path())).unwrap();
    let request = ServiceRequest {
        request_id: uuid::Uuid::new_v4().to_string(),
        operation: "getHealth".into(),
        path: Default::default(),
        query: Default::default(),
        headers: Default::default(),
        body: None,
    };
    assert_eq!(
        bridge.request(&request).await.unwrap_err().code,
        "service_not_ready"
    );
    bridge
        .configure(
            Some("http://127.0.0.1:9123".into()),
            Some(ConnectionMode::External),
        )
        .await
        .unwrap();
    assert_eq!(
        bridge
            .configure(None, Some(ConnectionMode::Managed))
            .await
            .unwrap_err()
            .code,
        "sidecar_missing"
    );
    assert_eq!(
        bridge.request(&request).await.unwrap_err().code,
        "service_not_ready"
    );
}

fn paths(root: &std::path::Path) -> SidecarPaths {
    SidecarPaths {
        executable: root.join("missing.exe"),
        runtime: root.join("missing-runtime"),
        data_dir: root.join("data"),
        log_path: root.join("core.log"),
        config_path: root.join("connection.json"),
    }
}

#[test]
fn an_isolated_profile_changes_only_writable_paths_and_rejects_relative_roots() {
    let root = tempfile::tempdir().unwrap();
    let original = paths(root.path());
    let profile = root.path().join("profile");
    let isolated = original.clone().with_profile(&profile).unwrap();
    assert_eq!(isolated.data_dir, profile.join("data"));
    assert_eq!(isolated.config_path, profile.join("connection.json"));
    assert_eq!(isolated.log_path, profile.join("logs/core.log"));
    assert_eq!(isolated.runtime, original.runtime);
    assert_eq!(isolated.executable, original.executable);
    assert_eq!(
        original
            .with_profile(std::path::Path::new("relative"))
            .err()
            .unwrap()
            .code,
        "invalid_profile"
    );
}

#[test]
fn legacy_endpoint_configuration_adopts_managed_mode_without_losing_external_address() {
    let config: ConnectionConfig =
        serde_json::from_str(r#"{"endpoint":"http://127.0.0.1:9123"}"#).unwrap();
    assert_eq!(config.mode, ConnectionMode::Managed);
    assert_eq!(config.endpoint, "http://127.0.0.1:9123");
}

#[tokio::test]
async fn external_mode_persists_without_starting_a_sidecar_or_creating_service_data() {
    let directory = tempfile::tempdir().unwrap();
    let paths = paths(directory.path());
    let manager = ServiceManager::new(paths.clone()).unwrap();
    let info = manager
        .connect(
            Some("http://127.0.0.1:9123".into()),
            Some(ConnectionMode::External),
        )
        .await
        .unwrap();
    assert_eq!(info.mode, ConnectionMode::External);
    assert_eq!(info.endpoint, "http://127.0.0.1:9123/");
    assert!(info.data_dir.is_none());
    manager.shutdown().await;
    assert!(!paths.data_dir.exists());
    let reopened = ServiceManager::new(paths)
        .unwrap()
        .connect(None, None)
        .await
        .unwrap();
    assert_eq!(reopened.mode, ConnectionMode::External);
    assert_eq!(reopened.endpoint, info.endpoint);
}

#[tokio::test]
async fn invalid_external_address_does_not_replace_saved_connection() {
    let directory = tempfile::tempdir().unwrap();
    let paths = paths(directory.path());
    let manager = ServiceManager::new(paths.clone()).unwrap();
    manager
        .connect(
            Some("http://127.0.0.1:9123".into()),
            Some(ConnectionMode::External),
        )
        .await
        .unwrap();
    let before = std::fs::read(&paths.config_path).unwrap();
    assert_eq!(
        manager
            .connect(
                Some("https://example.com".into()),
                Some(ConnectionMode::External)
            )
            .await
            .unwrap_err()
            .code,
        "invalid_endpoint"
    );
    assert_eq!(std::fs::read(&paths.config_path).unwrap(), before);
}

#[tokio::test]
async fn missing_managed_binary_is_an_explicit_error_instead_of_external_fallback() {
    let directory = tempfile::tempdir().unwrap();
    let manager = ServiceManager::new(paths(directory.path())).unwrap();
    assert_eq!(
        manager.connect(None, None).await.unwrap_err().code,
        "sidecar_missing"
    );
    manager.shutdown().await;
    assert_eq!(
        manager.connect(None, None).await.unwrap_err().code,
        "studio_exiting"
    );
}
