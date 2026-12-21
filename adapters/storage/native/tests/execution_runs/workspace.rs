use super::*;
use std::{fs, path::PathBuf, time::Duration};

async fn workspace(svc: &Fixture<'_>, name: &str) -> Result<(String, PathBuf)> {
    let root = svc.projects.join(name);
    fs::create_dir(&root).unwrap();
    let mut req = svc.command("createWorkspace");
    req.body = json!({"root_path":root});
    let result = svc.post(req, name).await?;
    Ok((result.body["id"].as_str().unwrap().to_string(), root))
}

async fn preview(
    svc: &Fixture<'_>,
    workspace: &str,
    path: &str,
    params: &[(&str, &str)],
) -> Result<Value> {
    let mut req = svc.command("getWorkspacePreview");
    req.path.insert("workspace_id".into(), workspace.into());
    req.query.insert("path".into(), path.into());
    for (key, value) in params {
        req.query.insert(key.to_string(), value.to_string());
    }
    Ok(execution::read_workspace(svc.store, req).await?.body)
}

#[tokio::test]
async fn directory_paging_filters_control_paths_before_sorting_and_limiting() {
    setup(async |svc| {
        let (id, root) = workspace(svc, "Browse").await?;
        for folder in [".zeek", ".git", "folder"] {
            fs::create_dir(root.join(folder)).unwrap();
        }
        for file in ["Alpha.txt", "beta.txt"] {
            fs::write(root.join(file), b"plain").unwrap();
        }
        let first = preview(svc, &id, ".", &[("limit", "2")]).await?;
        assert_eq!(
            first["entries"],
            json!([
                {"kind":"directory","path":"folder"},{"kind":"file","path":"Alpha.txt"}
            ])
        );
        assert_eq!(first["next_offset"], 2);
        let tail = preview(svc, &id, ".", &[("offset", "2")]).await?;
        assert_eq!(tail["entries"], json!([{"kind":"file","path":"beta.txt"}]));
        assert!(tail["next_offset"].is_null());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cached_pages_recheck_the_selected_file_and_workspace() {
    setup(async |svc| {
        let (id, root) = workspace(svc, "Indexed").await?;
        let (other, destination) = workspace(svc, "Other").await?;
        let file = root.join("note.md");
        let text = "line\n".repeat(180);
        fs::write(&file, &text).unwrap();
        fs::write(destination.join("note.md"), &text).unwrap();
        let original = preview(svc, &id, "note.md", &[("full", "true")]).await?;
        assert_eq!(original["kind"], "text");
        let token = original["page"]["document_id"].as_str().unwrap();
        let page = [("full", "true"), ("document_id", token), ("offset", "64")];
        assert_eq!(
            preview(svc, &id, "note.md", &page).await?["page"]["offset"],
            64
        );
        assert_eq!(
            preview(svc, &other, "note.md", &page)
                .await
                .unwrap_err()
                .status,
            409
        );
        fs::write(&file, "changed").unwrap();
        assert_eq!(
            preview(svc, &id, "note.md", &page)
                .await
                .unwrap_err()
                .status,
            409
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn linked_files_and_parent_or_control_paths_are_not_previewable() {
    setup(async |svc| {
        let (id, root) = workspace(svc, "Protected").await?;
        let outside = svc.projects.join("private.txt");
        fs::write(&outside, b"unavailable").unwrap();
        fs::hard_link(&outside, root.join("alias.txt")).unwrap();
        fs::create_dir(root.join(".zeek")).unwrap();
        fs::write(root.join(".zeek/config.yaml"), b"hidden").unwrap();
        for path in [
            "../private.txt",
            "alias.txt",
            ".zeek/config.yaml",
            "alias.txt::$DATA",
        ] {
            assert!(preview(svc, &id, path, &[]).await.is_err(), "{path}");
        }
        Ok(())
    })
    .await
}

#[tokio::test]
async fn preview_distinguishes_passive_images_binary_and_partial_unicode_text() {
    setup(async |svc| {
        let (id, root) = workspace(svc, "Files").await?;
        fs::write(root.join("data.bin"), b"a\0b").unwrap();
        fs::write(root.join("image.png"), b"\x89PNG\r\n\x1a\npixels").unwrap();
        let text = "a".repeat(128 * 1024 - 1) + "\u{20ac}";
        fs::write(root.join("large.md"), text).unwrap();
        let sample = preview(svc, &id, "large.md", &[]).await?;
        assert_eq!(sample["kind"], "text");
        assert_eq!(sample["text"].as_str().unwrap().len(), 128 * 1024 - 1);
        assert_eq!(sample["truncated"], true);
        assert_eq!(
            preview(svc, &id, "image.png", &[]).await?["media_type"],
            "image/png"
        );
        assert_eq!(preview(svc, &id, "data.bin", &[]).await?["kind"], "binary");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_real_watcher_emits_no_path_and_rejects_reassociation() {
    setup(async |svc| {
        let (id, root) = workspace(svc, "Events").await?;
        let mut stream = execution::WorkspaceWatch::open(svc.store, &id).await?;
        let first = stream.next(svc.store).await?.unwrap();
        assert_eq!(first["type"], "workspace.watch_ready");
        fs::write(root.join("sensitive.txt"), "No file bytes").unwrap();
        let next = tokio::time::timeout(Duration::from_secs(5), stream.next(svc.store))
            .await
            .unwrap()?
            .unwrap();
        assert_eq!(next["sequence"], 2);
        assert_eq!(next["type"], "workspace.files_changed");
        assert_eq!(next["payload"], json!({"workspace_id":id}));
        assert!(!next.to_string().contains("sensitive"));
        let replacement = svc.projects.join("Replacement");
        fs::create_dir(&replacement).unwrap();
        let mut cmd = svc.command("reassociateWorkspace");
        cmd.body = json!({"root_path":replacement});
        cmd.version = Some(1);
        cmd.path.insert("workspace_id".into(), id);
        svc.post(cmd, "move").await?;
        fs::write(root.join("old.txt"), "Old source").unwrap();
        let error = tokio::time::timeout(Duration::from_secs(6), stream.next(svc.store))
            .await
            .unwrap()
            .unwrap_err();
        assert_eq!(error.status, 409);
        Ok(())
    })
    .await
}
