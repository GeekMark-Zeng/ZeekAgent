use studio_client::workspace_directories::{WorkspaceDirectory, inspect};
use tokio_util::sync::CancellationToken;

#[tokio::test]
async fn distinguishes_existing_missing_and_non_directory_roots_without_mutating_them() {
    let root = tempfile::tempdir().unwrap();
    let file = root.path().join("file");
    std::fs::write(&file, "unchanged").unwrap();
    let missing = root.path().join("removed");
    let directories = [root.path().to_path_buf(), missing.clone(), file.clone()]
        .into_iter()
        .enumerate()
        .map(|(index, path)| WorkspaceDirectory {
            workspace_id: index.to_string(),
            root_path: path.to_string_lossy().into(),
        })
        .collect();
    let response = inspect(directories, CancellationToken::new())
        .await
        .unwrap();
    assert_eq!(response.data["items"][0]["status"], "available");
    assert_eq!(response.data["items"][1]["status"], "missing");
    assert_eq!(response.data["items"][2]["status"], "missing");
    assert_eq!(std::fs::read_to_string(file).unwrap(), "unchanged");
    assert!(!missing.exists());
}

#[tokio::test]
async fn refresh_detects_a_directory_restored_since_the_previous_check() {
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("workspace");
    let request = || {
        vec![WorkspaceDirectory {
            workspace_id: "workspace".into(),
            root_path: path.to_string_lossy().into(),
        }]
    };
    assert_eq!(
        inspect(request(), CancellationToken::new())
            .await
            .unwrap()
            .data["items"][0]["status"],
        "missing"
    );
    std::fs::create_dir(&path).unwrap();
    assert_eq!(
        inspect(request(), CancellationToken::new())
            .await
            .unwrap()
            .data["items"][0]["status"],
        "available"
    );
}

#[tokio::test]
async fn does_not_treat_unresolvable_relative_paths_as_missing() {
    let response = inspect(
        vec![WorkspaceDirectory {
            workspace_id: "unknown".into(),
            root_path: "relative/path".into(),
        }],
        CancellationToken::new(),
    )
    .await
    .unwrap();
    assert_eq!(response.data["items"][0]["status"], "unknown");
}

#[tokio::test]
async fn rejects_unbounded_batches() {
    let roots = vec![
        WorkspaceDirectory {
            workspace_id: "large".into(),
            root_path: String::new()
        };
        201
    ];
    assert_eq!(
        inspect(roots, CancellationToken::new())
            .await
            .unwrap_err()
            .code,
        "invalid_request"
    );
}
