use super::*;
use sha2::{Digest, Sha256};
use zeekagent_storage::{
    artifacts,
    execution::{
        CopyTarget, JobLease, PreparedCopy, claim_job, complete_copy, copy_target, prepare_copy,
    },
};

fn digest(data: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(data)))
}

pub(super) async fn register(svc: &Fixture<'_>, name: &str) -> Result<Value> {
    let path = svc.projects.join(name);
    std::fs::create_dir(&path).unwrap();
    let mut req = svc.command("createWorkspace");
    req.body = json!({"root_path":path});
    let result = svc.post(req, name).await?.body;
    svc.start(name, result["id"].as_str(), false).await?;
    Ok(result)
}

pub(super) async fn capture(svc: &Fixture<'_>) -> Result<(JobLease, CopyTarget)> {
    svc.write(|db, req| {
        let lease = claim_job(db, req, "copy", &["working_copy"])?.ok_or_else(Error::missing)?;
        let target = copy_target(db, req, &lease)?;
        Ok((lease, target))
    })
    .await
}

pub(super) async fn empty(svc: &Fixture<'_>, target: CopyTarget) -> Result<PreparedCopy> {
    let manifest = json!({"schema_version":1,"directories":[],"files":[]});
    let hash = digest(&serde_json::to_vec(&manifest)?);
    prepare_copy(svc.store, target, manifest, &hash)?.finish()
}

pub(super) async fn close(svc: &Fixture<'_>, job: JobLease, copy: PreparedCopy) -> Result<Value> {
    svc.write(move |db, req| complete_copy(db, req, &job, &copy))
        .await
}

#[tokio::test]
async fn a_real_baseline_requires_all_bytes_and_an_owned_lease() {
    setup(async |svc|{
        let w=register(svc,"first").await?;
        let (job,target)=capture(svc).await?;
        assert_eq!(target.workspace_id,w["id"]);
        assert!(target.root_identity["device"].is_u64());
        let bytes=b"snapshot input";
        let hash=digest(bytes);
        let manifest=json!({"schema_version":1,"directories":["src"],"files":[
            {"path":"src/input.txt","byte_length":bytes.len(),"executable":false,"digest":hash}
        ]});
        let identity=digest(&serde_json::to_vec(&manifest)?);
        let mut sink=prepare_copy(svc.store,target.clone(),manifest,&identity)?;
        assert!(sink.file("../escape",bytes).is_err());
        assert!(sink.file("src/input.txt",b"incorrect data").is_err());
        sink.file("src/input.txt",bytes)?;
        assert!(sink.file("src/input.txt",bytes).is_err());
        let baseline=sink.finish()?;
        assert!(svc.take(5).await?.is_none());
        let finished=close(svc,job,baseline).await?;
        assert_eq!(finished["status"],"succeeded");
        assert_eq!(finished["result"]["snapshot_id"],target.snapshot_id);
        let first=svc.lease().await?;
        assert_eq!(first.working_copy_id.as_ref(),Some(&target.working_copy_id));
        let stored=svc.store.read(move |db|{
            let raw:String=db.query_row(
                "SELECT id FROM zeek_artifacts WHERE json_extract(snapshot_json,'$.origin.snapshot_id')=? AND
                 json_extract(snapshot_json,'$.origin.snapshot_role')='file'",[target.snapshot_id],|r|r.get(0)
            )?;
            Ok(raw)
        }).await?;
        let (record,recovered)=artifacts::download(svc.store,stored).await?;
        assert_eq!(bytes,recovered.as_slice());
        assert_eq!(record["digest"],hash);
        Ok(())
    }).await
}

#[tokio::test]
async fn a_partial_manifest_never_releases_a_run() {
    setup(async |svc| {
        register(svc, "first").await?;
        let (_, target) = capture(svc).await?;
        let manifest = json!({"schema_version":1,"directories":[],"files":[
            {"path":"file.txt","byte_length":4,"executable":false,"digest":digest(b"data")}
        ]});
        let hash = digest(&serde_json::to_vec(&manifest)?);
        let sink = prepare_copy(svc.store, target, manifest, &hash)?;
        assert!(sink.finish().is_err());
        assert!(svc.take(5).await?.is_none());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_superseded_session_cannot_publish_its_prepared_copy() {
    setup(async |svc| {
        register(svc, "first").await?;
        let (job, target) = capture(svc).await?;
        let ready = empty(svc, target).await?;
        svc.write(|db, _| {
            db.execute(
                "UPDATE zeek_sessions SET permission_level='workspace_readonly', version=version+1",
                [],
            )?;
            Ok(())
        })
        .await?;
        assert_eq!(close(svc, job, ready).await.unwrap_err().status, 409);
        assert!(svc.take(5).await?.is_none());
        let count = svc
            .store
            .read(|db| {
                Ok(
                    db.query_row("SELECT count(*) FROM zeek_snapshots", [], |r| {
                        r.get::<_, u64>(0)
                    })?,
                )
            })
            .await?;
        assert_eq!(count, 0);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn two_sessions_on_one_workspace_never_receive_parallel_execution_leases() {
    setup(async |svc| {
        let one = register(svc, "first").await?;
        svc.start("second", one["id"].as_str(), false).await?;
        let (first, target) = capture(svc).await?;
        assert!(
            svc.write(|db, req| claim_job(db, req, "other", &["working_copy"]))
                .await?
                .is_none()
        );
        close(svc, first, empty(svc, target).await?).await?;
        let first = svc.lease().await?;
        svc.checkpoint(&first, "review").await?;
        let suspended = svc
            .apply(
                &first,
                Action::Pause {
                    reason: "Review".into(),
                },
            )
            .await?;
        assert!(
            svc.write(|db, req| claim_job(db, req, "other", &["working_copy"]))
                .await?
                .is_none()
        );
        svc.post(svc.command_for(&suspended, "cancelRun", json!({})), "stop")
            .await?;
        let (second, target) = capture(svc).await?;
        close(svc, second, empty(svc, target).await?).await?;
        assert_ne!(first.run_id, svc.lease().await?.run_id);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn copy_ownership_is_isolated_across_workspaces() {
    setup(async |svc| {
        register(svc, "first").await?;
        register(svc, "second").await?;
        let (left, a) = capture(svc).await?;
        let (right, b) = capture(svc).await?;
        assert_ne!(a.workspace_id, b.workspace_id);
        assert!(
            close(svc, left.clone(), empty(svc, b.clone()).await?)
                .await
                .is_err()
        );
        close(svc, left, empty(svc, a).await?).await?;
        close(svc, right, empty(svc, b).await?).await?;
        let first = svc.lease().await?;
        let second = svc.lease().await?;
        assert_ne!(first.workspace_id, second.workspace_id);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_crashed_copy_can_requeue_only_with_a_new_owner() {
    setup(async |svc| {
        register(svc, "first").await?;
        let (job, target) = capture(svc).await?;
        let prepared = empty(svc, target).await?;
        svc.write(execution::recover_jobs).await?;
        let (next, refresh) = capture(svc).await?;
        assert_eq!(job.job_id, next.job_id);
        assert_ne!(job.token, next.token);
        assert!(close(svc, job, prepared).await.is_err());
        close(svc, next, empty(svc, refresh).await?).await?;
        assert!(svc.take(5).await?.is_some());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn control_directories_are_never_exposed_as_project_outputs() {
    setup(async |svc| {
        register(svc, "first").await?;
        let (_, target) = capture(svc).await?;
        for dir in [".ZeEk", "src/.git", ".GIT"] {
            let manifest = json!({"schema_version":1,"directories":[dir],"files":[]});
            let hash = digest(&serde_json::to_vec(&manifest)?);
            assert!(
                prepare_copy(svc.store, target.clone(), manifest, &hash).is_err(),
                "{dir}"
            );
        }
        let excludes = target.settings["exclude"].as_array().unwrap();
        assert!(excludes.contains(&json!(".zeek/")));
        assert!(excludes.contains(&json!(".git/")));
        Ok(())
    })
    .await
}

pub(super) async fn activate(svc: &Fixture<'_>) -> Result<Lease> {
    register(svc, "project").await?;
    let (job, target) = capture(svc).await?;
    close(svc, job, empty(svc, target).await?).await?;
    svc.lease().await
}

pub(super) async fn begin_op(svc: &Fixture<'_>, lease: &Lease, key: &str) -> Result<String> {
    begin_action(svc, lease, key, "run_command").await
}

async fn begin_action(
    svc: &Fixture<'_>,
    lease: &Lease,
    key: &str,
    tool: &'static str,
) -> Result<String> {
    use zeekagent_storage::effects::{self, Owner, Plan};
    let own = lease.clone();
    let name = key.to_owned();
    svc.write(move |db, req| {
        let op = effects::register(
            db,
            req,
            Owner::Run(&own),
            Plan {
                key: &name,
                invocation: None,
                action: json!({"tool":tool}),
                target: json!({"workspace_id":own.workspace_id}),
                context: json!({"mode":"trusted_local","working_copy_id":own.working_copy_id}),
                permission_epoch: 1,
            },
        )?;
        let id = op["id"].as_str().unwrap().to_owned();
        db.execute(
            "UPDATE zeek_operations SET status='running',version=2,claim_token=?1,
             snapshot_json=json_set(snapshot_json,'$.version',2,'$.status','running') WHERE id=?2",
            [own.token, id.clone()],
        )?;
        Ok(id)
    })
    .await
}

#[tokio::test]
async fn a_failed_operation_cannot_hide_a_captured_partial_workspace_change() {
    use zeekagent_storage::effects::{self, Outcome, Owner};
    for tool in ["git_pull", "delete_directory", "run_shell"] {
        setup(async |svc| {
            let lease = activate(svc).await?;
            let op = begin_action(svc, &lease, "partial", tool).await?;
            point(svc, &lease, &op, false, b"before").await?;
            point(svc, &lease, &op, true, b"after").await?;
            let record = svc
                .write(move |db, req| {
                    effects::settle(
                        db,
                        req,
                        Owner::Run(&lease),
                        &op,
                        Outcome::Failed,
                        json!({"error":"Partial external change."}),
                    )?;
                    execution::recorded_changes(db, &lease.run_id)
                })
                .await?;
            assert_eq!(record["total"], 1, "{tool}");
            assert_eq!(record["files"][0]["before_hash"], digest(b"before"));
            assert_eq!(record["files"][0]["after_hash"], digest(b"after"));
            Ok(())
        })
        .await;
    }
}

#[tokio::test]
async fn a_captured_change_does_not_settle_an_interrupted_checkout() {
    use zeekagent_storage::effects::{self, Outcome, Owner};
    setup(async |svc| {
        let lease = activate(svc).await?;
        let op = begin_action(svc, &lease, "interrupted", "git_pull").await?;
        point(svc, &lease, &op, false, b"before").await?;
        point(svc, &lease, &op, true, b"partial").await?;
        let record = svc
            .write(move |db, req| {
                effects::settle(
                    db,
                    req,
                    Owner::Run(&lease),
                    &op,
                    Outcome::Unknown,
                    Value::Null,
                )?;
                assert!(effects::ensure_settled(db, Some(&lease.run_id), None).is_err());
                execution::recorded_changes(db, &lease.run_id)
            })
            .await?;
        assert_eq!(record["unknown_operations"], 1);
        assert_eq!(record["total"], 1);
        assert_eq!(record["files"][0]["after_hash"], digest(b"partial"));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_successful_action_without_a_captured_difference_is_not_a_file_change() {
    use zeekagent_storage::effects::{self, Outcome, Owner};
    for tool in ["git_pull", "delete_directory"] {
        setup(async |svc| {
            let lease = activate(svc).await?;
            let op = begin_action(svc, &lease, "unchanged", tool).await?;
            point(svc, &lease, &op, false, b"same").await?;
            point(svc, &lease, &op, true, b"same").await?;
            let record = svc
                .write(move |db, req| {
                    effects::settle(
                        db,
                        req,
                        Owner::Run(&lease),
                        &op,
                        Outcome::Succeeded,
                        json!({"status":"completed","changed_count":9}),
                    )?;
                    execution::recorded_changes(db, &lease.run_id)
                })
                .await?;
            assert_eq!(record["total"], 0, "{tool}");
            Ok(())
        })
        .await;
    }
}

pub(super) async fn point(
    svc: &Fixture<'_>,
    lease: &Lease,
    id: &str,
    after: bool,
    bytes: &[u8],
) -> Result<Value> {
    use zeekagent_storage::{
        effects::Owner,
        execution::{CaptureStage, capture_target, complete_capture},
    };
    let owned = lease.clone();
    let op = id.to_owned();
    let target = svc
        .write(move |db, req| {
            capture_target(
                db,
                req,
                Owner::Run(&owned),
                if after {
                    CaptureStage::After(&op)
                } else {
                    CaptureStage::Before(&op)
                },
            )
        })
        .await?;
    let manifest = json!({"schema_version":1,"directories":[],"files":[
        {"path":"note.txt","byte_length":bytes.len(),"executable":false,"digest":digest(bytes)}
    ]});
    let hash = digest(&serde_json::to_vec(&manifest)?);
    let mut receiver = prepare_copy(svc.store, target, manifest, &hash)?;
    receiver.file("note.txt", bytes)?;
    let captured = receiver.finish()?;
    let own = lease.clone();
    svc.write(move |db, req| {
        let receipt = complete_capture(db, req, Owner::Run(&own), &captured)?;
        assert_eq!(
            complete_capture(db, req, Owner::Run(&own), &captured)?,
            receipt
        );
        Ok(receipt)
    })
    .await
}

#[tokio::test]
async fn an_operation_can_only_compare_its_own_before_and_after_objects() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let op = begin_op(svc, &lease, "first").await?;
        let other = begin_op(svc, &lease, "unrelated").await?;
        let first = point(svc, &lease, &op, false, b"before\n").await?;
        assert!(point(svc, &lease, &other, true, b"other\n").await.is_err());
        assert!(
            point(svc, &lease, &op, false, b"replacement\n")
                .await
                .is_err()
        );
        let last = point(svc, &lease, &op, true, b"after\n").await?;
        assert_eq!(last["changed_count"], 1);
        let current = last["snapshot_id"].as_str().unwrap().to_owned();
        let file = svc
            .store
            .read(move |db| {
                let raw: String = db.query_row(
                    "SELECT file_json FROM zeek_capture_changes WHERE snapshot_id=?",
                    [current],
                    |r| r.get(0),
                )?;
                Ok(serde_json::from_str::<Value>(&raw)?)
            })
            .await?;
        assert_eq!(file["before_snapshot_id"], first["snapshot_id"]);
        assert_eq!(file["after_snapshot_id"], last["snapshot_id"]);
        assert_eq!(file["before_hash"], digest(b"before\n"));
        assert_eq!(file["after_hash"], digest(b"after\n"));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn publishing_a_title_during_a_command_preserves_the_capture_authority() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let op = begin_op(svc, &lease, "edit").await?;
        point(svc, &lease, &op, false, b"before\n").await?;
        svc.write(|db, req| {
            let title = claim_job(db, req, "title", &["session_title"])?.unwrap();
            execution::complete_title(db, req, &title, "Generated", None)?;
            Ok(())
        })
        .await?;
        let after = point(svc, &lease, &op, true, b"after\n").await?;
        assert_eq!(after["changed_count"], 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn temporary_permission_changes_invalidate_captures_even_after_restore() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let op = begin_op(svc, &lease, "edit").await?;
        point(svc, &lease, &op, false, b"before\n").await?;
        let id = lease.session_id.clone();
        svc.write(move |db, req| {
            for level in ["workspace_readonly", "workspace_full"] {
                let mut edit = Call::new("patchSession");
                edit.epoch = req.epoch.clone();
                edit.path.insert("session_id".into(), id.clone());
                edit.version = Some(db.query_row(
                    "SELECT version FROM zeek_sessions WHERE id=?",
                    [&id],
                    |r| r.get(0),
                )?);
                edit.body = json!({"permission_level":level});
                conversations::handle(db, &edit)?;
            }
            Ok(())
        })
        .await?;
        assert!(point(svc, &lease, &op, true, b"after\n").await.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_current_verification_capture_requires_the_same_lease_and_retention_pin() {
    use execution::{CaptureStage, capture_target, complete_capture, verify_current_capture};
    use zeekagent_storage::effects::Owner;
    setup(async |svc| {
        let lease = activate(svc).await?;
        let first = lease.clone();
        let target = svc
            .write(move |db, req| {
                capture_target(db, req, Owner::Run(&first), CaptureStage::Current)
            })
            .await?;
        let prepared = empty(svc, target).await?;
        let own = lease.clone();
        let id = svc
            .write(move |db, req| {
                let capture = complete_capture(db, req, Owner::Run(&own), &prepared)?;
                let id = capture["snapshot_id"].as_str().unwrap();
                verify_current_capture(db, req, Owner::Run(&own), id)?;
                Ok(id.to_owned())
            })
            .await?;
        let op = begin_op(svc, &lease, "other").await?;
        let prior = point(svc, &lease, &op, false, b"before").await?;
        svc.write(move |db, req| {
            assert!(
                verify_current_capture(
                    db,
                    req,
                    Owner::Run(&lease),
                    prior["snapshot_id"].as_str().unwrap()
                )
                .is_err()
            );
            db.execute("DELETE FROM zeek_retention_pins WHERE target_id=?", [&id])?;
            assert!(verify_current_capture(db, req, Owner::Run(&lease), &id).is_err());
            Ok(())
        })
        .await
    })
    .await;
}
