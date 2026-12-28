//! Detached, synthetic repository. Its two test objects are a compressed
//! empty tree and a commit with no parent. No branch or remote is involved.
use super::*;
use std::fs;
use tempfile::TempDir;
const HEAD: &str = "75291a245e06ea962e4e803dc6bd12d4f9be68d7";

fn repo() -> TempDir {
    let temp = tempfile::tempdir().unwrap();
    let git = temp.path().join(".git");
    fs::create_dir_all(git.join("refs/heads")).unwrap();
    fs::write(
        git.join("config"),
        "[core]\nrepositoryformatversion = 0\nbare = false\n",
    )
    .unwrap();
    fs::write(git.join("HEAD"), format!("{HEAD}\n")).unwrap();
    for (hash, data) in [
        (
            "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
            "789c2b294a4d55306000000a2c0201",
        ),
        (
            HEAD,
            concat!(
                "789c958d410ac23014445de7147f2f480c694c40c46df75e203f9d60a0b1127fa1c7af955ec059bc",
                "59bd9934d55a84ce1773900690656fba21396b123b7088da697496b31f5c30de67066cd056c5599e53a3472b71a42",
                "b9658df23ee7b9f041fb97d57f51e3a6e54e9f726f8d753fdabc826e4b2c8dca0564847386c"
            ),
        ),
    ] {
        let prefix = git.join("objects").join(&hash[..2]);
        fs::create_dir_all(&prefix).unwrap();
        fs::write(prefix.join(&hash[2..]), hex::decode(data).unwrap()).unwrap();
    }
    temp
}

async fn issue(
    host: &Runs,
    owner: Arc<Lease>,
    actor: &str,
    key: &str,
    name: &str,
    args: Value,
) -> Result<Progress> {
    let job = Job {
        owner,
        invocation: actor.into(),
        key: key.into(),
        public_call: None,
        suite_source: None,
        read_only: false,
    };
    host.dispatch(
        job,
        Request {
            name: name.into(),
            arguments: args,
        },
        &Cancellation::new(),
    )
    .await
}

async fn finish(host: &Runs, owner: Arc<Lease>, out: Progress) -> Result<Observation> {
    let receipt = match out {
        Progress::Skip(response) => panic!("Skipped: {}", response.value),
        Progress::Pending => panic!("Unexpected second authorization"),
        Progress::Background(_) => panic!("Repository actions cannot spawn background work"),
        Progress::Finished(receipt) => receipt,
    };
    let req = call(&host.store, "result");
    host.store
        .write(move |db| {
            let attempt = receipt.attempt.clone();
            let result = receipt.settle(db, &req, &owner)?.ok_or_else(invalid)?;
            execution::finish_attempt(
                db,
                &req,
                &owner,
                &attempt,
                if result.failed { "failed" } else { "succeeded" },
                None,
                None,
            )?;
            Ok(result)
        })
        .await
}

#[tokio::test]
async fn overwrite_keeps_private_recovery_images_out_of_the_tool_response() {
    let project = tempfile::tempdir().unwrap();
    fs::write(project.path().join("source.txt"), "old").unwrap();
    fixture::run(
        Some(project.path()),
        "workspace_full",
        async |host, owner, actor| {
            let before = zeekagent_verification::bytes_digest(b"old");
            let after = zeekagent_verification::bytes_digest(b"new");
            let args = json!({"path":"source.txt","content":"new","expected_digest":before});
            let progress =
                issue(host, owner.clone(), actor, "overwrite", "write_file", args).await?;
            let response = finish(host, owner.clone(), progress).await?;
            let result = response.value;
            assert!(!response.failed, "{result}");
            assert_eq!(result["before_digest"], before);
            assert_eq!(result["digest"], after);
            let operation = result["operation_id"].as_str().unwrap().to_owned();
            let invocation = actor.to_owned();
            host.store
                .read(move |db| {
                    let saved = effects::get(db, &operation)?;
                    assert_eq!(saved["result"], effects::file_result(db, &operation)?);
                    for key in ["before_artifact_id", "after_artifact_id"] {
                        let private = saved["result"][key].as_str().unwrap();
                        assert!(!zeekagent_storage::delegations::artifact_allowed(
                            db,
                            &owner,
                            &invocation,
                            private
                        )?);
                        assert!(
                            result.get(key).is_none(),
                            "Published recovery handle: {key}"
                        );
                    }
                    Ok(())
                })
                .await
        },
    )
    .await;
}

#[tokio::test]
async fn source_copy_is_one_atomic_workspace_change_with_no_model_supplied_bytes() {
    let project = tempfile::tempdir().unwrap();
    fixture::run(Some(project.path()),"workspace_full",async |host,owner,actor|{
        let bytes=b"\xef\xbb\xbf\r\n\0\xff\n";
        let digest=zeekagent_verification::bytes_digest(bytes);
        fs::write(project.path().join("original.bin"),bytes).unwrap();
        let mut args=json!({"source_path":"original.bin","source_digest":digest,"path":"files/copy.bin"});
        for (key,input) in [("source_path",json!("../other.bin")),
            ("source_digest",json!(zeekagent_verification::bytes_digest(b"old"))),
            ("content",json!("mixed"))]{
            let mut invalid=args.clone();
            invalid[key]=input;
            let out=issue(host,owner.clone(),actor,key,"write_file",invalid).await?;
            assert!(matches!(out,Progress::Skip(_)),"{key}");
            assert!(!project.path().join("files").exists());
        }
        let out=issue(host,owner.clone(),actor,"copy","write_file",args.take()).await?;
        let response=finish(host,owner.clone(),out).await?;
        assert!(!response.failed,"{}",response.value);
        assert_eq!(response.value["digest"],digest);
        assert_eq!(fs::read(project.path().join("files/copy.bin")).unwrap(),bytes);
        let id=response.value["operation_id"].as_str().unwrap().to_owned();
        host.store.read(move|db|{
            let op=effects::get(db,&id)?;
            assert_eq!(op["normalized_action"]["arguments"]["source_path"],"original.bin");
            assert_eq!(op["normalized_action"]["arguments"]["source_digest"],digest);
            assert!(op["normalized_action"]["arguments"].get("content").is_none());
            let changes=execution::recorded_changes(db,&owner.run_id)?;
            assert_eq!(changes["total"],1);
            assert_eq!(changes["files"][0]["path"],"files/copy.bin");
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn source_copy_refuses_a_write_only_agent_even_with_a_known_digest() {
    let project = tempfile::tempdir().unwrap();
    let config = project.path().join(".zeek/agents");
    fs::create_dir_all(&config).unwrap();
    fs::write(
        config.join("zeekagent.yaml"),
        json!({"name":"zeekagent","type":"main","extends":"builtin","tools":["write_file"]})
            .to_string(),
    )
    .unwrap();
    fixture::run(Some(project.path()),"workspace_full",async |host,owner,actor|{
        let model=owner.clone();
        let tools=host.store.read(move|db|zeekagent_storage::configuration::allowed_tools(db,&model.configuration)).await?;
        assert!(tools.contains("write_file")&&!tools.contains("read_file"),"{tools:?}");
        fs::write(project.path().join("original.bin"),b"data").unwrap();
        let args=json!({"source_path":"original.bin","source_digest":zeekagent_verification::bytes_digest(b"data"),
            "path":"copy.bin"});
        let out=issue(host,owner.clone(),actor,"copy","write_file",args).await?;
        assert!(matches!(out,Progress::Skip(_)));
        assert!(!project.path().join("copy.bin").exists());
        host.store.read(move|db|{
            let count:u64=db.query_row("SELECT count(*) FROM zeek_operations WHERE run_id=?",[owner.run_id.as_str()],|r|r.get(0))?;
            assert_eq!(count,0);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn source_copy_rechecks_the_configured_byte_limit_before_admission() {
    let project = tempfile::tempdir().unwrap();
    fixture::run(Some(project.path()),"workspace_full",async|host,owner,actor|{
        let input=vec![55;4096];
        fs::write(project.path().join("source.bin"),&input).unwrap();
        let args=json!({"path":"result.bin","source_path":"source.bin","source_digest":zeekagent_verification::bytes_digest(&input)});
        let job=Job{owner,invocation:actor.into(),key:"copy".into(),public_call:None,suite_source:None,read_only:false};
        let request=Request{name:"write_file".into(),arguments:args};
        let target=job.target(&host.store,"write_file").await?;
        let stop=Cancellation::new();
        let Ok(plan)=host.prepare_local(&job,target,request,&stop).await? else{panic!("Expected an admitted source");};
        host.store.write(|db|{
            db.execute("UPDATE zeek_settings SET body=json_set(body,'$.working_copies.max_file_bytes',1024)",[])?;
            Ok(())
        }).await?;
        let progress=host.execute_plan(job,plan,&stop,None).await?;
        assert!(matches!(progress,Progress::Skip(_)));
        assert!(!project.path().join("result.bin").exists());
        Ok(())
    }).await
}

async fn propose(host: &Runs, owner: Arc<Lease>, actor: &str) -> Result<Progress> {
    issue(
        host,
        owner,
        actor,
        "commit",
        "git_commit",
        json!({"branch":"HEAD","expected_head":HEAD,"message":"Approved copy"}),
    )
    .await
}

async fn approve(host: &Runs) -> Result<Arc<Lease>> {
    let mut req = call(&host.store, "decideApproval");
    host.store
        .write(move |db| {
            let raw: String = db.query_row(
                "SELECT snapshot_json FROM zeek_approvals WHERE status='pending'",
                [],
                |r| r.get(0),
            )?;
            let item: Value = serde_json::from_str(&raw)?;
            assert_eq!(item["target"]["expected_head"], HEAD);
            assert!(item["target"]["prepared_tree"].is_string());
            assert_eq!(item["allowed_grant_scopes"], json!(["none"]));
            req.path.insert("approval_id".into(), id(&item)?.into());
            req.version = Some(1);
            req.body = json!({"decision":"approve","expected_version":1,
            "action_digest":item["action_digest"],"grant_scope":"none"});
            effects::handle(db, &req)?;
            Ok(Arc::new(
                execution::claim(db, &req, "approved", Limits::new(1))?.ok_or_else(invalid)?,
            ))
        })
        .await
}

#[tokio::test]
async fn readonly_git_uses_the_actual_scoped_working_copy() {
    let sample = repo();
    fixture::run(
        Some(sample.path()),
        "workspace_readonly",
        async |host, owner, actor| {
            fs::write(sample.path().join("local.txt"), b"new").unwrap();
            let out = issue(
                host,
                owner.clone(),
                actor,
                "status",
                "git_status",
                json!({}),
            )
            .await?;
            let answer = finish(host, owner, out).await?;
            assert!(!answer.failed, "{}", answer.value);
            assert_eq!(answer.value["head"], HEAD);
            assert_eq!(answer.value["entries"][0]["path"], "local.txt");
            Ok(())
        },
    )
    .await
}

#[tokio::test]
async fn a_full_permission_model_waits_for_approval_on_the_exact_commit() {
    let sample = repo();
    fixture::run(Some(sample.path()), "full", async |host, owner, actor| {
        fs::write(sample.path().join("local.txt"), b"new").unwrap();
        match propose(host, owner, actor).await? {
            Progress::Pending => (),
            Progress::Skip(obs) => panic!("Denied: {}", obs.value),
            _ => panic!("Unapproved change"),
        }
        assert_eq!(
            fs::read_to_string(sample.path().join(".git/HEAD"))
                .unwrap()
                .trim(),
            HEAD
        );
        let lease = approve(host).await?;
        let out = propose(host, lease.clone(), actor).await?;
        let response = finish(host, lease, out).await?;
        assert!(!response.failed, "{}", response.value);
        let new_head = fs::read_to_string(sample.path().join(".git/HEAD")).unwrap();
        assert_ne!(new_head.trim(), HEAD);
        assert_eq!(response.value["head"], new_head.trim());
        assert_eq!(response.value["branch"], "HEAD");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_later_file_edit_cannot_use_the_previous_commit_approval() {
    let sample = repo();
    fixture::run(
        Some(sample.path()),
        "workspace_full",
        async |host, owner, actor| {
            let filename = sample.path().join("local.txt");
            fs::write(&filename, b"first").unwrap();
            let first = propose(host, owner, actor).await?;
            if let Progress::Skip(obs) = &first {
                panic!("Skipped: {}", obs.value)
            }
            assert!(matches!(first, Progress::Pending));
            let lease = approve(host).await?;
            fs::write(&filename, b"other").unwrap();
            let response = propose(host, lease, actor).await?;
            assert!(matches!(response, Progress::Skip(_)));
            assert_eq!(
                fs::read_to_string(sample.path().join(".git/HEAD"))
                    .unwrap()
                    .trim(),
                HEAD
            );
            assert_eq!(fs::read(&filename).unwrap(), b"other");
            Ok(())
        },
    )
    .await
}

#[tokio::test]
async fn removing_a_directory_retains_the_exact_before_image_and_change_rows() {
    let project = tempfile::tempdir().unwrap();
    fixture::run(
        Some(project.path()),
        "workspace_full",
        async |host, owner, actor| {
            let folder = project.path().join("selection");
            fs::create_dir_all(folder.join("empty")).unwrap();
            fs::write(folder.join("entry.txt"), b"original").unwrap();
            let out = issue(
                host,
                owner.clone(),
                actor,
                "remove",
                "delete_directory",
                json!({"path":"selection"}),
            )
            .await?;
            let response = finish(host, owner.clone(), out).await?;
            assert!(!response.failed, "{}", response.value);
            assert!(!folder.exists());
            let changes = host
                .store
                .read(move |db| execution::recorded_changes(db, &owner.run_id))
                .await?;
            assert_eq!(changes["total"], 1, "{changes}");
            assert_eq!(changes["files"][0]["path"], "selection/entry.txt");
            assert_eq!(changes["files"][0]["kind"], "delete");
            assert!(
                changes["files"][0]["before_hash"]
                    .as_str()
                    .unwrap()
                    .starts_with("sha256:")
            );
            Ok(())
        },
    )
    .await
}
