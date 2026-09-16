use serde_json::json;
use std::path::{Path, PathBuf};
use studio_client::{
    bridge::BridgeState,
    provider_runtime::{RuntimeAction, RuntimeRequest, execute},
    sidecar::{ConnectionMode, SidecarPaths},
};
use tokio_util::sync::CancellationToken;

fn paths(root: &Path) -> SidecarPaths {
    let studio = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    SidecarPaths {
        executable: studio.join("binaries/zeekagent-core-x86_64-pc-windows-msvc.exe"),
        runtime: studio.join("resources/core-runtime"),
        data_dir: root.join("data"),
        log_path: root.join("core.log"),
        config_path: root.join("connection.json"),
    }
}
fn request(id: &str, action: RuntimeAction) -> RuntimeRequest {
    RuntimeRequest {
        integration_id: id.into(),
        action,
        proxy_env: None,
    }
}

#[test]
fn installer_accepts_only_known_bundled_adapters_and_proxy_variable_names() {
    let mut selected = request("chatgroq", RuntimeAction::Install);
    selected.proxy_env = Some("HTTPS_PROXY".into());
    assert!(selected.validate().is_ok());
    selected.proxy_env = Some("https://user:secret@proxy.test".into());
    assert_eq!(
        selected.validate().unwrap_err().code,
        "invalid_proxy_variable"
    );
    for id in ["../lock.json", "chatopenai", "azurechatopenai"] {
        assert_eq!(
            request(id, RuntimeAction::Install)
                .validate()
                .unwrap_err()
                .code,
            "sdk_not_supported"
        );
    }
}
#[test]
fn installer_ipc_does_not_accept_executable_paths_or_secret_values() {
    for property in ["executable", "python_path", "data_dir", "api_key"] {
        let mut value =
            json!({"integration_id": "chatgroq", "action": "install", "proxy_env": null});
        value[property] = json!("untrusted");
        assert!(serde_json::from_value::<RuntimeRequest>(value).is_err());
    }
    assert!(
        serde_json::from_value::<RuntimeRequest>(
            json!({"integration_id":"chatgroq","action":"run"})
        )
        .is_err()
    );
}
#[test]
fn installer_accepts_every_generated_sdk_identity_but_not_protocol_only_entries() {
    let catalog: serde_json::Value =
        serde_json::from_str(include_str!("../contract/provider-support.json")).unwrap();
    for (id, entry) in catalog.as_object().unwrap() {
        assert_eq!(
            request(id, RuntimeAction::Inspect).validate().is_ok(),
            !entry["sdkPlatforms"].as_array().unwrap().is_empty(),
            "{id}"
        );
    }
}
#[cfg(windows)]
#[tokio::test]
async fn apple_runtime_is_not_installed_into_a_windows_service() {
    let root = tempfile::tempdir().unwrap();
    let result = execute(
        paths(root.path()),
        &request("chatapplefoundationmodels", RuntimeAction::Install),
        CancellationToken::new(),
    )
    .await;
    assert_eq!(result.unwrap_err().code, "sdk_platform_unavailable");
    assert!(!root.path().join("data").exists());
}
#[tokio::test]
async fn external_service_cannot_install_into_the_managed_data_directory() {
    let root = tempfile::tempdir().unwrap();
    let paths = paths(root.path());
    let state = BridgeState::new(paths.clone()).unwrap();
    state
        .configure(None, Some(ConnectionMode::External))
        .await
        .unwrap();
    let result = state
        .provider_runtime(
            &uuid::Uuid::new_v4().to_string(),
            &request("chatgroq", RuntimeAction::Install),
        )
        .await;
    assert_eq!(result.unwrap_err().code, "managed_service_required");
    assert!(!paths.data_dir.exists());
}
#[cfg(windows)]
#[tokio::test]
async fn cancelled_setup_does_not_start_a_process_or_create_an_environment() {
    let root = tempfile::tempdir().unwrap();
    let selected_paths = paths(root.path());
    let token = CancellationToken::new();
    token.cancel();
    let result = execute(
        selected_paths.clone(),
        &request("chatgroq", RuntimeAction::Install),
        token,
    )
    .await;
    assert_eq!(result.unwrap_err().code, "sdk_install_cancelled");
    assert!(!selected_paths.data_dir.exists());
}
#[cfg(windows)]
#[tokio::test]
#[ignore = "Requires npm run prepare:sidecar; inspects real bundled SDK plans without downloading"]
async fn bundled_catalog_plans_return_real_references_without_claiming_installation() {
    let root = tempfile::tempdir().unwrap();
    let selected_paths = paths(root.path());
    let mut references = std::collections::HashSet::new();
    let catalog: serde_json::Value =
        serde_json::from_str(include_str!("../contract/provider-support.json")).unwrap();
    for (id, metadata) in catalog.as_object().unwrap() {
        if !metadata["sdkPlatforms"]
            .as_array()
            .unwrap()
            .iter()
            .any(|platform| platform == "win32-amd64")
        {
            continue;
        }
        let result = execute(
            selected_paths.clone(),
            &request(id, RuntimeAction::Inspect),
            CancellationToken::new(),
        )
        .await
        .unwrap();
        assert_eq!(result.data["integration_id"], id.as_str());
        assert_eq!(result.data["installed"], false);
        assert!(result.data["packages"].as_u64().unwrap() > 10);
        assert_eq!(result.data["source_builds"], metadata["sourceBuilds"]);
        assert!(references.insert(result.data["sdk_runtime_ref"].as_str().unwrap().to_string()));
    }
    assert!(!selected_paths.data_dir.exists());
}

#[cfg(windows)]
#[tokio::test]
#[ignore = "Downloads the reviewed Groq SDK into an isolated data directory; set STUDIO_TEST_PROXY_ENV to a proxy variable name if needed"]
async fn managed_bridge_installs_a_real_sdk_and_core_accepts_its_reference() {
    let root = tempfile::tempdir().unwrap();
    let state = BridgeState::new(paths(root.path())).unwrap();
    state.configure(None, None).await.unwrap();
    let mut selected = request("chatgroq", RuntimeAction::Install);
    selected.proxy_env = std::env::var("STUDIO_TEST_PROXY_ENV").ok();
    let installed = state
        .provider_runtime(&uuid::Uuid::new_v4().to_string(), &selected)
        .await;
    if installed.is_err() {
        state.shutdown().await;
    }
    let installed = installed.unwrap().data;
    assert_eq!(installed["installed"], true);
    let inspected = state
        .provider_runtime(
            &uuid::Uuid::new_v4().to_string(),
            &request("chatgroq", RuntimeAction::Inspect),
        )
        .await
        .unwrap()
        .data;
    assert_eq!(installed["sdk_runtime_ref"], inspected["sdk_runtime_ref"]);
    assert_eq!(inspected["installed"], true);
    let result = state.request(&studio_client::transport::ServiceRequest {
        request_id: uuid::Uuid::new_v4().to_string(), operation: "createProvider".into(), path: Default::default(), query: Default::default(), headers: Default::default(),
        body: Some(json!({"definition": {"name": "SDK verification", "integration_id": "chatgroq", "sdk_runtime_ref": installed["sdk_runtime_ref"], "protocol": "openai_chat", "base_url": "http://127.0.0.1:1", "model_profiles": []}, "write_scope": {"scope": "user"}, "enabled": true})),
    }).await;
    state.shutdown().await;
    let provider = result.unwrap().data;
    assert_eq!(
        provider["definition"]["sdk_runtime_ref"],
        installed["sdk_runtime_ref"]
    );
    assert!(
        !provider["diagnostics"]
            .as_array()
            .unwrap()
            .iter()
            .any(|item| item["code"] == "sdk_runtime_unavailable")
    );
}
