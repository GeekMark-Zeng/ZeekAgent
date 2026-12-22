//! A prepared review owns one source, input revision and frozen file scope.
include!("verification/fixture.rs");
use zeekagent_storage::{
    artifacts,
    verification::{self, Materialized, ReviewRequest},
};

const LEAF: &str = "delivery/receipt.txt";
const CONTENT: &[u8] = b"Reviewed.";

async fn review(trial: &Trial, readable: bool) -> Result<Materialized> {
    let actor = trial.parent.clone();
    let (operation, attempt) = trial
        .apply(move |db, req, lease| {
            let action = ProposedAction {
                workspace_id: lease.workspace_id.clone().unwrap(),
                tool: "write_file".into(),
                effect: Effect::FileWrite,
                targets: Targets::AllInside,
                high_risk: false,
                fingerprint: [7; 32],
            };
            let plan = effects::Dispatch {
                public_call: None,
                key: "create",
                invocation: &actor,
                proposal: &action,
                arguments: json!({"path":LEAF}),
                target: json!({"path":LEAF,"workspace_id":lease.workspace_id}),
                context: json!({"mode":"trusted_local","working_copy_id":lease.working_copy_id}),
                permission_revision: execution::permission_revision(db, &lease.session_id)?,
                read_only: false,
                reusable: false,
            };
            let effects::Admission::Granted(permit) = effects::admit(db, req, lease, plan)? else {
                return Err(Error::missing());
            };
            let id = permit.operation["id"].as_str().unwrap();
            permit
                .grant
                .consume(&effects::authority(db, req, lease, id)?, &action)
                .unwrap();
            Ok((id.to_owned(), permit.attempt_id))
        })
        .await?;
    let output = artifacts::prepare_output(
        &trial.store,
        Owner::Run(&trial.lease),
        &operation,
        LEAF,
        "text/plain",
        CONTENT,
        4096,
    )?;
    let intent = effects::FileIntent {
        operation_id: operation.clone(),
        path: LEAF.into(),
        fingerprint: [7; 32],
        before: None,
        after: Some(output),
        created_parents: if trial.project.join("delivery").is_dir() {
            vec![]
        } else {
            vec!["delivery".into()]
        },
        staging_path: None,
    };
    trial
        .apply(move |db, req, lease| effects::save_file_intent(db, req, lease, intent))
        .await?;
    std::fs::create_dir_all(trial.project.join("delivery")).unwrap();
    std::fs::write(trial.project.join(LEAF), CONTENT).unwrap();
    let target = trial
        .apply(move |db, req, lease| {
            effects::settle(
                db,
                req,
                Owner::Run(lease),
                &operation,
                effects::Outcome::Succeeded,
                effects::file_result(db, &operation)?,
            )?;
            execution::finish_attempt(db, req, lease, &attempt, "succeeded", None, None)?;
            execution::capture_target(db, req, Owner::Run(lease), CaptureStage::Current)
        })
        .await?;
    let current = target.snapshot_id.clone();
    assert_ne!(current, trial.snapshot);
    let directories = ["delivery", "other"]
        .into_iter()
        .filter(|name| trial.project.join(name).is_dir())
        .collect::<Vec<_>>();
    let manifest = json!({"schema_version":1,"directories":directories,"files":[
        {"path":SOURCE,"byte_length":BODY.len(),"executable":false,"digest":bytes_digest(BODY.as_bytes())},
        {"path":LEAF,"byte_length":CONTENT.len(),"executable":false,"digest":bytes_digest(CONTENT)}
    ]});
    let hash = digest(&manifest);
    let mut receiver = execution::prepare_copy(&trial.store, target, manifest, &hash)?;
    receiver.file(SOURCE, BODY.as_bytes())?;
    receiver.file(LEAF, CONTENT)?;
    let copy = receiver.finish()?;
    let parent = trial.parent.clone();
    let capture = trial.capture.clone();
    let frozen = trial
        .apply(move |db, req, lease| {
            execution::complete_capture(db, req, Owner::Run(lease), &copy)?;
            let mut files = std::collections::BTreeSet::from([SOURCE.to_owned()]);
            if readable {
                files.insert(LEAF.into());
            }
            verification::prepare(
                db,
                req,
                lease,
                &ReviewRequest {
                    invocation_id: parent,
                    snapshot_id: current,
                    readable: files,
                    capture_digest: capture,
                    policy_digest: bytes_digest(b"policy"),
                    environment_digest: bytes_digest(b"runtime"),
                    requirements: verification::requirements(db, req, lease, false)?,
                },
            )
        })
        .await?;
    frozen.inspect(&trial.store).await
}

async fn steering(trial: &Trial, preserve: bool) -> Result<()> {
    let view = review(trial, true).await?;
    let req = command(&trial.store, "initialObservation");
    let before = view
        .task_start(
            &trial.store,
            command(&trial.store, "initialObservation"),
            trial.lease.clone(),
        )
        .await?
        .unwrap();
    assert_eq!(before["absent_from_capture"], json!(["delivery"]));
    assert_eq!(before["recorded_operations"]["file_edits"], 1);
    let next = trial
        .apply(move |db, req, lease| {
            let current = execution::validate_lease(db, req, lease)?;
            let mut steer = Call::new("submitRunInput");
            steer.epoch = req.epoch.clone();
            steer.version = current["version"].as_i64();
            steer.path.insert("run_id".into(), lease.run_id.clone());
            steer.body = json!({"kind":"steer","expected_generation":lease.generation,
            "input":{"content_blocks":[{"type":"text","text":"Check the new input."}]}});
            execution::handle(db, &steer)?;
            execution::boundary(db, req, lease, preserve)
        })
        .await?;
    assert_eq!(next.applied.len(), 1);
    assert_eq!(next.lease.generation == trial.lease.generation, preserve);
    match view
        .task_start(&trial.store, req, Arc::new(next.lease))
        .await
    {
        Ok(Some(_)) => panic!("A superseded review supplied task provenance to a new input."),
        Err(error) => assert_eq!(error.status, 409),
        Ok(None) => {}
    }
    Ok(())
}

#[tokio::test]
async fn a_new_generation_cannot_inherit_the_previous_review_origin() {
    with_workspace(true, "sim", "workspace_full", async |t| {
        steering(t, false).await
    })
    .await;
}

#[tokio::test]
async fn a_new_input_revision_cannot_reuse_provenance_even_when_the_generation_is_preserved() {
    with_workspace(true, "sim", "workspace_full", async |t| {
        steering(t, true).await
    })
    .await;
}

#[tokio::test]
async fn an_unreadable_changed_file_cannot_expose_its_directory_history() {
    with_workspace(true, "sim", "workspace_full", async |trial| {
        let view = review(trial, false).await?;
        let req = command(&trial.store, "initialObservation");
        let start = view
            .task_start(&trial.store, req, trial.lease.clone())
            .await?;
        assert!(
            start.is_none(),
            "An unapproved subtree was disclosed to the reviewer."
        );
        Ok(())
    })
    .await;
}

async fn foreign_manifest(trial: &Trial) -> Result<()> {
    let owner = &trial.store;
    let other = trial.project.with_file_name("other");
    std::fs::create_dir_all(other.join("delivery")).unwrap();
    let mut registration = command(owner, "createWorkspace");
    registration.body = json!({"root_path":other});
    let registration_key = RequestKey::new("POST", "createWorkspace", "other", &registration)?;
    let workspace = owner
        .mutate(
            registration,
            registration_key,
            conversations::prepare,
            conversations::handle,
        )
        .await?
        .body;
    let mut start = command(owner, "createSessionFromMessage");
    start.body = json!({"workspace_id":workspace["id"],"permission_level":"workspace_readonly",
            "execution_mode":"trusted_local","harness_mode":"sim",
            "input":{"content_blocks":[{"type":"text","text":"Inspect the other project."}]}});
    let key = RequestKey::new("POST", "createSessionFromMessage", "other", &start)?;
    owner
        .mutate(start, key, conversations::prepare, conversations::handle)
        .await?;
    let (job, target) = trial
        .apply(|db, req, _| {
            let job = execution::claim_job(db, req, "other", &["working_copy"])?.unwrap();
            let target = execution::copy_target(db, req, &job)?;
            Ok((job, target))
        })
        .await?;
    assert_eq!(target.workspace_id, workspace["id"]);
    let foreign = target.snapshot_id.clone();
    let manifest = json!({"schema_version":1,"directories":["delivery"],"files":[]});
    let copy =
        execution::prepare_copy(owner, target, manifest.clone(), &digest(&manifest))?.finish()?;
    trial
        .apply(move |db, req, lease| {
            execution::complete_copy(db, req, &job, &copy)?;
            // Model an accidental cross-project link. Both manifests,
            // blobs, workspace identities and capture settings remain valid.
            let updated = db.execute(
                "UPDATE zeek_snapshots SET snapshot_json=json_set(snapshot_json,'$.manifest',
                    json((SELECT json_extract(snapshot_json,'$.manifest') FROM zeek_snapshots WHERE id=?1)))
                 WHERE id=(SELECT json_extract(snapshot_json,'$.initial_snapshot_id')
                     FROM zeek_working_copies WHERE id=?2) AND workspace_id<>?3",
                zeekagent_storage::rusqlite::params![foreign, lease.working_copy_id, workspace["id"].as_str()],
            )?;
            assert_eq!(updated, 1);
            Ok(())
        })
        .await
}

#[tokio::test]
async fn a_valid_manifest_from_another_workspace_cannot_turn_an_absent_subtree_into_an_empty_one() {
    with_workspace(true, "sim", "workspace_full", async |trial| {
        let view = review(trial, true).await?;
        foreign_manifest(trial).await?;
        let req = command(&trial.store, "initialObservation");
        match view
            .task_start(&trial.store, req, trial.lease.clone())
            .await
        {
            Ok(Some(value)) => {
                panic!("Another project's manifest supplied this task's origin: {value}")
            }
            Err(error) => assert!(matches!(error.status, 409 | 503)),
            Ok(None) => {}
        }
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn an_after_image_from_another_generation_cannot_prove_a_complete_creation_chain() {
    with_workspace_dirs(true, "sim", "workspace_full", &["delivery","other"], async |trial| {
        let view = review(trial, true).await?;
        let req = || command(&trial.store, "initialObservation");
        let before = view.task_start(&trial.store, req(), trial.lease.clone()).await?.unwrap();
        assert_eq!(before["empty_captured_subtrees"], json!(["delivery"]));
        assert_eq!(before["recorded_operations"]["created_and_traced_files"], 1);
        trial.apply(|db, _, lease| {
            let modified = db.execute(
                "UPDATE zeek_artifacts SET snapshot_json=json_set(snapshot_json,'$.origin.generation',?1+1)
                 WHERE id=(SELECT after_artifact_id FROM zeek_file_intents WHERE path=?2)
                   AND json_extract(snapshot_json,'$.origin.generation')=?1",
                zeekagent_storage::rusqlite::params![lease.generation, LEAF],
            )?;
            assert_eq!(modified, 1);
            Ok(())
        }).await?;
        match view.task_start(&trial.store, req(), trial.lease.clone()).await {
            Ok(Some(start)) => assert!(start["recorded_operations"]["created_and_traced_files"].is_null()),
            Err(error) => assert!(matches!(error.status, 409 | 503)),
            Ok(None) => {}
        }
        Ok(())
    }).await;
}
