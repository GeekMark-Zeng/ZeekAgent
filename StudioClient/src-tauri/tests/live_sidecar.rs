use std::{path::PathBuf, time::Duration};
use studio_client::{
    sidecar::{ConnectionMode, ServiceManager, SidecarPaths},
    transport::*,
};
use tokio_util::sync::CancellationToken;

fn paths(root: &std::path::Path) -> SidecarPaths {
    let tauri = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    SidecarPaths {
        executable: tauri.join("binaries/zeekagent-core-x86_64-pc-windows-msvc.exe"),
        runtime: tauri.join("resources/core-runtime"),
        data_dir: root.join("data"),
        log_path: root.join("core.log"),
        config_path: root.join("connection.json"),
    }
}
async fn health(endpoint: &str) -> Result<ServiceResponse, ClientError> {
    call(endpoint, "getHealth", None).await
}
async fn call(
    endpoint: &str,
    operation: &str,
    body: Option<serde_json::Value>,
) -> Result<ServiceResponse, ClientError> {
    CoreClient::new(endpoint)?
        .request(
            &ServiceRequest {
                request_id: uuid::Uuid::new_v4().to_string(),
                operation: operation.into(),
                path: Default::default(),
                query: Default::default(),
                headers: Default::default(),
                body,
            },
            &CancellationToken::new(),
        )
        .await
}

#[tokio::test]
#[ignore = "Requires npm run prepare:sidecar; launches the bundled service"]
async fn bundled_service_starts_once_preserves_data_and_stops_with_its_owner() {
    let directory = tempfile::tempdir().unwrap();
    let paths = paths(directory.path());
    let manager = ServiceManager::new(paths.clone()).unwrap();
    let (first, second) = tokio::join!(manager.connect(None, None), manager.connect(None, None));
    let first = first.unwrap();
    assert_eq!(second.unwrap().endpoint, first.endpoint);
    assert_eq!(first.mode, ConnectionMode::Managed);
    assert_eq!(health(&first.endpoint).await.unwrap().status, 200);
    let project = directory.path().join("project");
    std::fs::create_dir(&project).unwrap();
    let workspace = call(
        &first.endpoint,
        "createWorkspace",
        Some(serde_json::json!({"root_path": project, "name": "Sidecar persistence"})),
    )
    .await
    .unwrap()
    .data;
    let external_directory = tempfile::tempdir().unwrap();
    let external_owner = ServiceManager::new(SidecarPaths {
        config_path: external_directory.path().join("connection.json"),
        ..paths.clone()
    })
    .unwrap();
    external_owner
        .connect(Some(first.endpoint.clone()), Some(ConnectionMode::External))
        .await
        .unwrap();
    external_owner.shutdown().await;
    assert_eq!(health(&first.endpoint).await.unwrap().status, 200);
    manager.shutdown().await;
    assert!(health(&first.endpoint).await.is_err());
    assert!(paths.data_dir.exists());
    let restarted = ServiceManager::new(paths.clone()).unwrap();
    let again = restarted.connect(None, None).await.unwrap();
    assert_eq!(again.data_dir, first.data_dir);
    assert_eq!(health(&again.endpoint).await.unwrap().status, 200);
    let workspaces = call(&again.endpoint, "listWorkspaces", None)
        .await
        .unwrap()
        .data;
    assert!(
        workspaces["items"]
            .as_array()
            .unwrap()
            .iter()
            .any(|item| item["id"] == workspace["id"])
    );
    // An external connection is never stopped, and switching does not interrupt the owned service.
    let external = restarted
        .connect(Some(first.endpoint.clone()), Some(ConnectionMode::External))
        .await
        .unwrap();
    assert_eq!(external.mode, ConnectionMode::External);
    assert_eq!(health(&again.endpoint).await.unwrap().status, 200);
    restarted.shutdown().await;
    assert!(health(&again.endpoint).await.is_err());
}

#[tokio::test]
#[ignore = "Requires npm run prepare:sidecar; launches the bundled service"]
async fn exit_during_startup_cancels_readiness_and_releases_the_service_directory() {
    let directory = tempfile::tempdir().unwrap();
    let paths = paths(directory.path());
    let manager = std::sync::Arc::new(ServiceManager::new(paths.clone()).unwrap());
    let starting = {
        let manager = manager.clone();
        tokio::spawn(async move { manager.connect(None, None).await })
    };
    tokio::time::timeout(Duration::from_secs(5), async {
        while !paths.config_path.exists() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    })
    .await
    .unwrap();
    manager.shutdown().await;
    match starting.await.unwrap() {
        Ok(info) => assert!(health(&info.endpoint).await.is_err()),
        Err(error) => assert_eq!(error.code, "studio_exiting"),
    }
    let reopened = ServiceManager::new(paths).unwrap();
    let info = reopened.connect(None, None).await.unwrap();
    assert_eq!(health(&info.endpoint).await.unwrap().status, 200);
    reopened.shutdown().await;
}

#[tokio::test]
#[ignore = "Requires npm run prepare:sidecar; launches the bundled service"]
async fn occupied_data_directory_reports_startup_failure_without_touching_the_owner() {
    let directory = tempfile::tempdir().unwrap();
    let paths = paths(directory.path());
    let manager = ServiceManager::new(paths.clone()).unwrap();
    let first = manager.connect(None, None).await.unwrap();
    let other = ServiceManager::new(paths).unwrap();
    let error = other.connect(None, None).await.unwrap_err();
    assert_eq!(error.code, "sidecar_exited");
    assert!(error.details["log_path"].is_string());
    assert_eq!(health(&first.endpoint).await.unwrap().status, 200);
    other.shutdown().await;
    manager.shutdown().await;
}

#[tokio::test]
#[ignore = "Requires npm run prepare:sidecar; launches the bundled service"]
async fn incompatible_database_reports_actionable_failure_and_preserves_existing_data() {
    let directory = tempfile::tempdir().unwrap();
    let paths = paths(directory.path());
    std::fs::create_dir(&paths.data_dir).unwrap();
    let database = paths.data_dir.join("zeek.db");
    let created = std::process::Command::new(paths.runtime.join("python.exe"))
        .args([
            "-I",
            "-c",
            "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute('CREATE TABLE preserved (value TEXT)'); c.execute(\"INSERT INTO preserved VALUES ('keep existing data')\"); c.commit(); c.close()",
        ])
        .arg(&database)
        .output()
        .unwrap();
    assert!(created.status.success());
    let original = std::fs::read(&database).unwrap();
    let manager = ServiceManager::new(paths.clone()).unwrap();
    let error = manager.connect(None, None).await.unwrap_err();
    manager.shutdown().await;
    assert_eq!(error.code, "sidecar_database_incompatible");
    assert!(error.message.contains("new data directory"));
    assert_eq!(
        error.details["data_dir"],
        paths.data_dir.display().to_string()
    );
    assert_eq!(std::fs::read(&database).unwrap(), original);
}

#[tokio::test]
#[ignore = "Requires npm run prepare:sidecar; launches the bundled service"]
async fn startup_deadline_cleans_up_the_process_and_releases_the_data_lock() {
    let directory = tempfile::tempdir().unwrap();
    let paths = paths(directory.path());
    let manager = ServiceManager::new(paths.clone())
        .unwrap()
        .with_startup_timeout(Duration::from_millis(1));
    assert_eq!(
        manager.connect(None, None).await.unwrap_err().code,
        "sidecar_timeout"
    );
    let restarted = ServiceManager::new(paths).unwrap();
    let info = restarted.connect(None, None).await.unwrap();
    assert_eq!(health(&info.endpoint).await.unwrap().status, 200);
    restarted.shutdown().await;
}
