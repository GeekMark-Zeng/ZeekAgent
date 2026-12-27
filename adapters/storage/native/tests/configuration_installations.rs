//! Package plans and their physical content use synthetic private fixtures.
//! No ambient provider, plugin, credentials or remote repositories are read.
use serde_json::{Value, json};
use std::{fs, path::Path, sync::Arc};
use zeekagent_models::client::Cancellation;
use zeekagent_storage::{Call, Reply, RequestKey, Result, Store, configuration, execution};

async fn isolated(f: impl AsyncFnOnce(&Arc<Store>, &Path) -> Result<()>) {
    let root = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(root.path().join("profile")).await.unwrap());
    configuration::startup(&store).await.unwrap();
    let result = f(&store, root.path()).await;
    Arc::try_unwrap(store)
        .ok()
        .unwrap()
        .shutdown()
        .await
        .unwrap();
    result.unwrap()
}

fn id(v: &Value) -> &str {
    v["id"].as_str().unwrap()
}

async fn send(
    store: &Store,
    cmd: &str,
    scope: Option<&Value>,
    body: Value,
    key: Option<&str>,
) -> Result<Reply> {
    let mut req = Call::new(cmd);
    req.body = body;
    if let Some(row) = scope {
        req.version = row["version"].as_i64();
        let field = if cmd.contains("Plugin") {
            "plugin_id"
        } else if cmd.contains("Mcp") {
            "server_id"
        } else if cmd.contains("Skill") {
            "skill_id"
        } else {
            "plan_id"
        };
        req.path.insert(field.into(), id(row).into());
    }
    let token = key
        .map(|key| RequestKey::new("POST", cmd, key, &req))
        .transpose()?;
    configuration::dispatch(store, req, token).await
}

async fn list(store: &Store, name: &str) -> Result<Vec<Value>> {
    Ok(
        send(store, name, None, Value::Null, None).await?.body["items"]
            .as_array()
            .unwrap()
            .clone(),
    )
}

async fn plan(store: &Store, dir: &Path, kind: &str, key: &str, rename: bool) -> Result<Value> {
    let cmd = if kind == "plugin" {
        "planPluginImport"
    } else {
        "planSkillImport"
    };
    let response = send(
        store,
        cmd,
        None,
        json!({"source_ref":{"kind":"local","path":dir},
        "write_scope":{"scope":"user"},"conflict_policy":if rename{"rename"}else{"reject"}}),
        Some(key),
    )
    .await?;
    assert_eq!(response.status, 201);
    Ok(response.body)
}
async fn execute(store: &Store, plan: &Value) -> Result<Value> {
    let response = send(
        store,
        "executeInstallationPlan",
        Some(plan),
        json!({"plan_digest":plan["digest"],"expected_version":plan["version"]}),
        Some(id(plan)),
    )
    .await?;
    assert_eq!(response.status, 202);
    Ok(response.body)
}
async fn run(store: &Arc<Store>, plan: &Value) -> Result<Value> {
    let task = execute(store, plan).await?;
    assert_eq!(task, execute(store, plan).await?);
    let mut req = Call::new("worker");
    req.epoch = store.epoch().into();
    let lease = store
        .write(move |db| execution::claim_job(db, &req, "installer", &["installation"]))
        .await?
        .unwrap();
    assert_eq!(lease.job_id, task["job_id"]);
    configuration::installation_job(store.clone(), lease, Cancellation::new()).await
}

fn skill(root: &Path) {
    fs::create_dir_all(root).unwrap();
    fs::write(
        root.join("SKILL.md"),
        "---\nname: sample\ndescription: Read items.\n---\nReview items.\n",
    )
    .unwrap();
    fs::write(root.join("notes.txt"), "Reviewed bytes").unwrap();
}

fn plugin(root: &Path, name: &str, python: bool) {
    skill(&root.join("skills/sample"));
    let connection = if python {
        json!({"transport":"stdio","execution_mode":"trusted_local","command":"python",
        "args":["server.py"]})
    } else {
        json!({"transport":"streamable_http","url":"https://example.test/mcp",
        "auth":{"type":"none"}})
    };
    fs::write(
        root.join("mcp.json"),
        json!({"mcpServers":{"server":{"enabled":false,"connection":connection}}}).to_string(),
    )
    .unwrap();
    fs::write(
        root.join("server.py"),
        "Not executable. Installation must treat the entry as opaque bytes.\n",
    )
    .unwrap();
    fs::write(
        root.join("plugin.json"),
        json!({"name":name,"version":"1.0.0",
        "components":{"skills":["skills/sample"],"mcp":["mcp.json"]}})
        .to_string(),
    )
    .unwrap();
}

async fn installed(store: &Arc<Store>, path: &Path, key: &str) -> Result<Value> {
    let reviewed = plan(store, path, "plugin", key, false).await?;
    let task = run(store, &reviewed).await?;
    assert_eq!(task["status"], "succeeded", "{task}");
    let resource = json!({"id":task["result"]["installed_resource_id"]});
    let value = send(store, "getPlugin", Some(&resource), Value::Null, None)
        .await?
        .body;
    assert_eq!(
        value["status"],
        "installed",
        "{} / {}",
        value["source"]["path"],
        store.directory().display()
    );
    Ok(value)
}

#[tokio::test]
async fn execution_uses_reviewed_archive_even_when_the_original_directory_changes() {
    isolated(async |store, root| {
        let dir = root.join("source");
        skill(&dir);
        let before = plan(store, &dir, "skill", "skill", false).await?;
        assert!(!store.directory().join("skills/sample").exists());
        fs::write(dir.join("notes.txt"), "Edited later").unwrap();
        assert_eq!(before, plan(store, &dir, "skill", "skill", false).await?);
        let task = run(store, &before).await?;
        assert_eq!(task["status"], "succeeded", "{task}");
        let item = json!({"id": task["result"]["installed_resource_id"]});
        let result = send(store, "getSkill", Some(&item), Value::Null, None)
            .await?
            .body;
        assert_eq!(result["definition"]["name"], "sample");
        assert_eq!(result["resource_paths"], json!(["notes.txt"]));
        assert_eq!(
            fs::read_to_string(store.directory().join("skills/sample/notes.txt")).unwrap(),
            "Reviewed bytes"
        );
        assert_eq!(
            send(
                store,
                "getInstallationPlan",
                Some(&before),
                Value::Null,
                None
            )
            .await?
            .body["status"],
            "completed"
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn distinct_plugin_namespaces_keep_their_component_switches_when_parent_is_disabled() {
    isolated(async |store, root| {
        let dir = root.join("plugin");
        plugin(&dir, "first", false);
        let first = installed(store, &dir, "a").await?;
        plugin(&dir, "second", false);
        let second = installed(store, &dir, "b").await?;
        assert_eq!(list(store, "listPlugins").await?.len(), 2);
        let disabled = send(
            store,
            "patchPlugin",
            Some(&first),
            json!({"enabled":false}),
            None,
        )
        .await?
        .body;
        let skills = list(store, "listSkills").await?;
        for (name, expected) in [("first", false), ("second", true)] {
            assert!(
                skills.iter().any(|s| s["source"]["qualified_name"]
                    == format!("plugin:user:{name}/sample")
                    && s["enabled"] == expected),
                "{}: {:?}",
                name,
                skills
                    .iter()
                    .filter(|s| s["source"]["scope"] == "plugin")
                    .map(|s| (&s["source"]["qualified_name"], &s["enabled"]))
                    .collect::<Vec<_>>()
            );
        }
        let first_server = list(store, "listMcpServers")
            .await?
            .into_iter()
            .find(|s| s["source"]["qualified_name"] == "plugin:user:first/server")
            .unwrap();
        let masked = send(
            store,
            "patchMcpServer",
            Some(&first_server),
            json!({"enabled":true}),
            None,
        )
        .await?;
        assert_eq!(masked.body["enabled"], false);
        send(
            store,
            "patchPlugin",
            Some(&disabled),
            json!({"enabled":true}),
            None,
        )
        .await?;
        let row = send(store, "getMcpServer", Some(&masked.body), Value::Null, None)
            .await?
            .body;
        assert_eq!(row["enabled"], true);
        send(store, "deletePlugin", Some(&second), Value::Null, None).await?;
        let replacement = installed(store, &dir, "replacement").await?;
        assert_ne!(id(&second), id(&replacement));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn editing_an_unreferenced_file_blocks_all_plugin_components_before_use() {
    isolated(async |store, root| {
        let dir = root.join("source");
        plugin(&dir, "sample", false);
        let item = installed(store, &dir, "plugin").await?;
        let server = list(store, "listMcpServers").await?.pop().unwrap();
        let path = Path::new(item["source"]["path"].as_str().unwrap());
        fs::write(path.join("server.py"), "Unreviewed edit").unwrap();
        assert_eq!(
            send(store, "getMcpServer", Some(&server), Value::Null, None)
                .await
                .unwrap_err()
                .status,
            409
        );
        let current = send(store, "getPlugin", Some(&item), Value::Null, None)
            .await?
            .body;
        assert_eq!(current["status"], "unavailable");
        assert_eq!(current["diagnostics"][0]["code"], "plugin_integrity_failed");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn missing_runtime_never_publishes_partial_components() {
    isolated(async |store, root| {
        let dir = root.join("source");
        plugin(&dir, "sample", true);
        let preview = plan(store, &dir, "plugin", "unavailable", false).await?;
        let task = run(store, &preview).await?;
        assert_eq!(task["status"], "failed");
        assert!(list(store, "listPlugins").await?.is_empty());
        assert!(list(store, "listMcpServers").await?.is_empty());
        assert!(
            !list(store, "listSkills")
                .await?
                .iter()
                .any(|s| s["definition"]["name"] == "sample")
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn installation_requires_the_exact_reviewed_digest_and_an_absent_destination() {
    isolated(async |store, root| {
        let dir = root.join("source");
        skill(&dir);
        let before = plan(store, &dir, "skill", "skill", false).await?;
        let mut wrong = before.clone();
        wrong["digest"] = json!(format!("sha256:{}", "a".repeat(64)));
        assert_eq!(execute(store, &wrong).await.unwrap_err().status, 409);
        let target = store.directory().join("skills/sample");
        fs::create_dir_all(&target).unwrap();
        let task = run(store, &before).await?;
        assert_eq!(task["status"], "failed");
        assert!(target.read_dir().unwrap().next().is_none());
        let after = plan(store, &dir, "skill", "rename", true).await?;
        assert_eq!(after["diagnostics"][0]["code"], "installation_renamed");
        assert_eq!(run(store, &after).await?["status"], "succeeded");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn linked_local_sources_and_nonportable_archive_entries_never_reach_approval() {
    isolated(async |store, root| {
        use std::io::Write;
        let dir = root.join("untrusted");
        skill(&dir);
        let file = root.join("private");
        fs::write(&file, "Synthetic private record").unwrap();
        fs::hard_link(&file, dir.join("other.txt")).unwrap();
        assert_eq!(
            plan(store, &dir, "skill", "link", false)
                .await
                .unwrap_err()
                .status,
            403
        );
        for (i, path) in [
            "../outside",
            "misleading/./asset",
            "AUX.txt",
            "file:stream",
            "C:/test",
        ]
        .iter()
        .enumerate()
        {
            let item = root.join(format!("{i}.zip"));
            let mut zip = zip::ZipWriter::new(fs::File::create_new(&item).unwrap());
            zip.start_file("SKILL.md", zip::write::SimpleFileOptions::default())
                .unwrap();
            zip.write_all(&fs::read(dir.join("SKILL.md")).unwrap())
                .unwrap();
            zip.start_file(*path, zip::write::SimpleFileOptions::default())
                .unwrap();
            zip.write_all(b"foo").unwrap();
            zip.finish().unwrap();
            assert!(
                plan(store, &item, "skill", &format!("zip{i}"), false)
                    .await
                    .is_err()
            );
        }
        Ok(())
    })
    .await
}

#[cfg(windows)]
#[tokio::test]
async fn reviewed_python_template_uses_a_private_empty_environment_without_running_server_code() {
    use zeekagent_sandbox::{Sandbox, Toolchain};
    isolated(async |store, root| {
        let repo = Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(3)
            .unwrap();
        let broker = repo
            .join("resources/vendor/mxc/win32-x86_64/wxc-exec.exe")
            .canonicalize()
            .unwrap();
        let home = [
            "C:/Python314",
            "C:/Python313",
            "C:/Python312",
            "C:/Python311",
        ]
        .into_iter()
        .map(std::path::PathBuf::from)
        .find(|p| p.join("python.exe").is_file())
        .expect("This integration check requires the external plugin toolchain.");
        let sandbox = Sandbox::probe(
            &broker,
            [Toolchain {
                name: "python".into(),
                executable: home.join("python.exe"),
                installation: Some(home),
            }],
        )
        .unwrap();
        configuration::install_mcp_sandbox(store, sandbox)?;
        let dir = root.join("sample");
        plugin(&dir, "example", true);
        let item = installed(store, &dir, "python").await?;
        let environment = item["environment_id"].as_str().unwrap();
        let path = store
            .directory()
            .join("environments")
            .join(environment)
            .join("Scripts/python.exe");
        assert!(path.is_file());
        let servers = list(store, "listMcpServers").await?;
        assert_eq!(servers.len(), 1);
        let command = Path::new(servers[0]["connection"]["command"].as_str().unwrap());
        assert_eq!(
            command.canonicalize().unwrap(),
            path.canonicalize().unwrap()
        );
        assert_eq!(servers[0]["connection"]["args"], json!(["-B", "server.py"]));
        assert_eq!(servers[0]["enabled"], false);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn only_unpinned_empty_plugin_environments_can_use_the_installed_minor_release() {
    isolated(async |store, root| {
        for (name,requirements,pinned) in [
            ("empty",json!({}),false),
            ("explicit",json!({"python":"3.12"}),true),
            ("locked",json!({"packages":[{"name":"example","version":"1.0.0","sha256":["a".repeat(64)]}]}),true),
        ] {
            let dir=root.join(name);
            plugin(&dir,name,true);
            let file=dir.join("plugin.json");
            let mut manifest:Value=serde_json::from_slice(&fs::read(&file).unwrap()).unwrap();
            manifest["requirements"]=requirements;
            fs::write(file,manifest.to_string()).unwrap();
            let reviewed=plan(store,&dir,"plugin",name,false).await?;
            let first=reviewed["dependencies"][0].as_str().unwrap();
            assert_eq!(first.starts_with("Python 3.12 "),pinned,"{name}: {first}");
        }
        Ok(())
    }).await
}

#[tokio::test]
async fn git_sources_cannot_request_ambient_authority_or_select_a_transport_helper() {
    isolated(async |store, _| {
        for (idx, url) in [
            "ssh://host/remote",
            "https://alice:secret@github.com/a/b",
            "file:///C:/repo",
            "https://localhost/dev",
            "git+ssh://github.com/project/repo",
        ]
        .iter()
        .enumerate()
        {
            let body =
                json!({"source_ref":{"kind":"git","url":url},"write_scope":{"scope":"user"}});
            let error = send(
                store,
                "planPluginImport",
                None,
                body,
                Some(&format!("reject{idx}")),
            )
            .await
            .unwrap_err();
            assert!(matches!(error.status, 403 | 422 | 503));
            assert!(!format!("{error:?}").contains("secret"));
        }
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cancellation_before_publication_releases_the_plan_name_for_a_new_review() {
    isolated(async |store, root| {
        let dir = root.join("review");
        skill(&dir);
        let first = plan(store, &dir, "skill", "first-review", false).await?;
        let accepted = execute(store, &first).await?;
        let mut req = Call::new("worker");
        req.epoch = store.epoch().into();
        let job = store
            .write(move |db| execution::claim_job(db, &req, "installer", &["installation"]))
            .await?
            .unwrap();
        assert_eq!(job.job_id, accepted["job_id"]);
        let cancel = Cancellation::new();
        cancel.cancel();
        let result = configuration::installation_job(store.clone(), job, cancel).await?;
        assert_eq!(result["status"], "cancelled");
        assert!(!store.directory().join("skills/sample").exists());
        let status = send(
            store,
            "getInstallationPlan",
            Some(&first),
            Value::Null,
            None,
        )
        .await?
        .body;
        assert_eq!(status["status"], "failed");
        let replacement = plan(store, &dir, "skill", "replacement", false).await?;
        assert_eq!(run(store, &replacement).await?["status"], "succeeded");
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn an_old_retry_cannot_steal_the_name_from_a_newly_authorized_installation() {
    isolated(async |store, root| {
        let dir = root.join("original");
        skill(&dir);
        let first = plan(store, &dir, "skill", "original", false).await?;
        let path = store.directory().join("skills/sample");
        fs::create_dir_all(&path).unwrap();
        let failed = run(store, &first).await?;
        assert_eq!(failed["status"], "failed");
        fs::rename(&path, root.join("unrelated")).unwrap();
        let second = root.join("approved");
        skill(&second);
        fs::write(second.join("notes.txt"), b"Newly reviewed").unwrap();
        let next = plan(store, &second, "skill", "new", false).await?;
        execute(store, &next).await?;
        let mut req = Call::new("resumeJob");
        req.epoch = store.epoch().into();
        req.version = failed["version"].as_i64();
        req.path.insert("job_id".into(), id(&failed).into());
        req.body = json!({"expected_version":req.version});
        let claim = store
            .write(move |db| {
                execution::handle(db, &req)?;
                execution::claim_job(db, &req, "resumed", &["installation"])
            })
            .await?
            .unwrap();
        assert_eq!(claim.job_id, id(&failed));
        let stale =
            configuration::installation_job(store.clone(), claim, Cancellation::new()).await?;
        assert_eq!(stale["status"], "failed");
        assert!(!path.exists());
        assert_eq!(run(store, &next).await?["status"], "succeeded");
        assert_eq!(fs::read(path.join("notes.txt")).unwrap(), b"Newly reviewed");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn resuming_a_failed_job_reclaims_the_name_when_no_new_plan_owns_it() {
    isolated(async |store, root| {
        let dir = root.join("original");
        skill(&dir);
        let review = plan(store, &dir, "skill", "original", false).await?;
        let path = store.directory().join("skills/sample");
        fs::create_dir_all(&path).unwrap();
        let failed = run(store, &review).await?;
        assert_eq!(failed["status"], "failed");
        fs::rename(&path, root.join("unrelated")).unwrap();
        let mut req = Call::new("resumeJob");
        req.epoch = store.epoch().into();
        req.version = failed["version"].as_i64();
        req.path.insert("job_id".into(), id(&failed).into());
        req.body = json!({"expected_version":req.version});
        let job = store
            .write(move |db| {
                execution::handle(db, &req)?;
                execution::claim_job(db, &req, "resumed", &["installation"])
            })
            .await?
            .unwrap();
        let result =
            configuration::installation_job(store.clone(), job, Cancellation::new()).await?;
        assert_eq!(result["status"], "succeeded");
        assert_eq!(fs::read(path.join("notes.txt")).unwrap(), b"Reviewed bytes");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn recovering_an_interrupted_cancellation_does_not_leave_an_installation_claim() {
    isolated(async |store, root| {
        let path = root.join("sample");
        skill(&path);
        let review = plan(store, &path, "skill", "first-plan", false).await?;
        execute(store, &review).await?;
        let mut req = Call::new("restart");
        req.epoch = store.epoch().into();
        let status = store
            .write(move |db| {
                let lease =
                    execution::claim_job(db, &req, "installer", &["installation"])?.unwrap();
                // Simulate the committed stop signal before the worker acknowledges it.
                db.execute(
                    "UPDATE zeek_jobs SET status='cancelling',snapshot_json=json_set(snapshot_json,
                '$.status','cancelling') WHERE id=?",
                    [lease.job_id],
                )?;
                execution::recover_jobs(db, &req)
            })
            .await?;
        assert_eq!(status[0]["status"], "cancelled");
        let snapshot = send(
            store,
            "getInstallationPlan",
            Some(&review),
            Value::Null,
            None,
        )
        .await?
        .body;
        assert_eq!(snapshot["status"], "failed");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cancellation_after_a_pending_directory_move_keeps_the_name_reserved_for_recovery() {
    isolated(async|store,root|{
        let path=root.join("review");
        skill(&path);
        let review=plan(store,&path,"skill","pending",false).await?;
        execute(store,&review).await?;
        let mut req=Call::new("restart");
        req.epoch=store.epoch().into();
        let plan_id=id(&review).to_owned();
        let status=store.write(move|db|{
            let lease=execution::claim_job(db,&req,"installer",&["installation"])?.unwrap();
            db.execute("UPDATE zeek_jobs SET status='cancelling',snapshot_json=json_set(snapshot_json,
                '$.status','cancelling') WHERE id=?",[lease.job_id])?;
            // A damaged publication cannot authorize adoption or release of any path.
            db.execute("INSERT INTO zeek_installation_publications(id,owner,target,stage_path,identity,digest)
                VALUES(?,'','skills/sample','skills/.install-invalid','{}','invalid')",[plan_id])?;
            execution::recover_jobs(db,&req)
        }).await?;
        assert_eq!(status[0]["status"],"recovery_required");
        let replacement=plan(store,&path,"skill","replacement",false).await?;
        assert_eq!(execute(store,&replacement).await.unwrap_err().status,409);
        assert!(!store.directory().join("skills/sample").exists());
        Ok(())
    }).await
}
