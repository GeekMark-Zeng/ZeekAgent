//! Formal read-only acceptance via real run admission, effect ownership,
//! sealed artifact bytes, and the single-writer delivery projection.
use serde_json::{Value, json};
use std::sync::Arc;
use zeekagent_security::{Effect, ProposedAction, Targets};
use zeekagent_storage::{
    Call, Error, RequestKey, Result, Store, conversations,
    effects::{self, Owner},
    execution::{self, CaptureStage, InvocationSpec, Lease, Limits},
    providers,
    rusqlite::Connection,
    verification::{self, Decision, Next, ReviewRequest},
};
use zeekagent_verification::{bytes_digest, digest};

const SOURCE: &str = "README.md";
const BODY: &str = "Overview\r\nA review is required.\r\nNo automatic renewal.\r\n";
const QUESTION: &str = "Read README.md and check the review rule.";

struct Trial {
    store: Store,
    lease: Arc<Lease>,
    parent: String,
    snapshot: String,
    capture: String,
    project: std::path::PathBuf,
    _temp: tempfile::TempDir,
}

fn command(store: &Store, op: &str) -> Call {
    let mut req = Call::new(op);
    req.epoch = store.epoch().into();
    req
}

async fn publish(store: &Store, op: &str, body: Value) -> Result<Value> {
    let mut req = command(store, op);
    req.body = body;
    let key = RequestKey::new("POST", op, op, &req)?;
    store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await
        .map(|r| r.body)
}

async fn capture(store: &Store, lease: Option<Arc<Lease>>) -> Result<(String, String)> {
    let req = command(store, "target");
    let grant = lease.clone();
    let (job, target) = store
        .write(move |db| {
            if let Some(owner) = grant {
                let target =
                    execution::capture_target(db, &req, Owner::Run(&owner), CaptureStage::Current)?;
                Ok((None, target))
            } else {
                let job = execution::claim_job(db, &req, "copy", &["working_copy"])?
                    .ok_or_else(Error::missing)?;
                let target = execution::copy_target(db, &req, &job)?;
                Ok((Some(job), target))
            }
        })
        .await?;
    let id = target.snapshot_id.clone();
    let settings = digest(&target.settings);
    let manifest = json!({"schema_version":1,"directories":[],"files":[
        {"path":SOURCE,"byte_length":BODY.len(),"executable":false,"digest":bytes_digest(BODY.as_bytes())}
    ]});
    let hash = digest(&manifest);
    let mut copy = execution::prepare_copy(store, target, manifest, &hash)?;
    copy.file(SOURCE, BODY.as_bytes())?;
    let copy = copy.finish()?;
    let req = command(store, "publish");
    store
        .write(move |db| {
            if let Some(lease) = lease {
                execution::complete_capture(db, &req, Owner::Run(&lease), &copy)?;
            } else {
                execution::complete_copy(db, &req, &job.unwrap(), &copy)?;
            }
            Ok(())
        })
        .await?;
    Ok((id, settings))
}

async fn run(goal: bool, check: impl AsyncFnOnce(&Trial) -> Result<()>) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("profile")).await.unwrap();
    let project = temp.path().join("project");
    std::fs::create_dir(&project).unwrap();
    std::fs::write(project.join(SOURCE), BODY).unwrap();
    let mut req = command(&store, "createProvider");
    req.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{"name":"fixture",
         "protocol":"openai_chat","base_url":"http://127.0.0.1:9999/v1",
         "model_profiles":[{"name":"model","vision":false,"tool_calling":true,"structured_output":false,
              "context_window_tokens":32000,"max_output_tokens":4096}]}});
    store.write(move |db|{
        providers::handle(db,&req)?;
        db.execute("UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref','fixture/model')",[])?;
        Ok(())
    }).await.unwrap();
    let workspace = publish(&store, "createWorkspace", json!({"root_path":project}))
        .await
        .unwrap();
    publish(&store,"createSessionFromMessage",json!({
         "workspace_id":workspace["id"],"permission_level":"workspace_readonly","execution_mode":"trusted_local",
         "verification_strategy":if goal{"goal"}else{"standard"},"harness_mode":"sim",
         "input":{"content_blocks":[{"type":"text","text":QUESTION}]}
    })).await.unwrap();
    capture(&store, None).await.unwrap();
    let req = command(&store, "lease");
    let (lease, parent) = store
        .write(move |db| {
            let owner =
                execution::claim(db, &req, "worker", Limits::new(5))?.ok_or_else(Error::missing)?;
            let main = execution::begin_invocation(
                db,
                &req,
                &owner,
                &InvocationSpec::main("main", "fixture/model"),
            )?;
            Ok((
                Arc::new(owner),
                main.snapshot["id"].as_str().unwrap().to_owned(),
            ))
        })
        .await
        .unwrap();
    let (snapshot, config) = capture(&store, Some(lease.clone())).await.unwrap();
    let fixture = Trial {
        store,
        lease,
        parent,
        snapshot,
        capture: config,
        project,
        _temp: temp,
    };
    let result = check(&fixture).await;
    fixture.store.shutdown().await.unwrap();
    result.unwrap();
}

impl Trial {
    async fn apply<T: Send + 'static>(
        &self,
        f: impl FnOnce(&Connection, &Call, &Lease) -> Result<T> + Send + 'static,
    ) -> Result<T> {
        let req = command(&self.store, "verify");
        let lease = self.lease.clone();
        self.store.write(move |db| f(db, &req, &lease)).await
    }
    async fn read(&self, actor: &str) -> Result<()> {
        let actor = actor.to_owned();
        let capture = self.capture.clone();
        let snapshot = self.snapshot.clone();
        let text = std::fs::read_to_string(self.project.join(SOURCE)).unwrap();
        self.apply(move|db,req,lease|{
            let proposal=ProposedAction{workspace_id:lease.workspace_id.clone().unwrap(),
                tool:"read_file".into(),effect:Effect::FileRead,targets:Targets::AllInside,
                high_risk:false,fingerprint:[5;32]};
            let dispatch=effects::Dispatch{
                key:&format!("read/{actor}"),invocation:&actor,proposal:&proposal,arguments:json!({"path":SOURCE}),
                target:json!({"workspace_id":lease.workspace_id,"path":SOURCE}),
                context:json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id,
                   "snapshot_id":snapshot,"capture_digest":capture}),
                permission_revision:execution::permission_revision(db,&lease.session_id)?,read_only:true,reusable:false,
            };
            let effects::Admission::Granted(permit)=effects::admit(db,req,lease,dispatch)? else{
                return Err(Error::invalid("The read operation should be allowed."))
            };
            let id=permit.operation["id"].as_str().unwrap();
            permit.grant.consume(&effects::authority(db,req,lease,id)?,&proposal).unwrap();
            let op=effects::settle(db,req,Owner::Run(lease),id,effects::Outcome::Succeeded,
                json!({"path":SOURCE,"digest":bytes_digest(text.as_bytes()),"text":text,
                    "start_line":1,"end_line":3,"truncated":false}))?;
            verification::bind_read(db,req,lease,&op)?;
            execution::finish_attempt(db,req,lease,&permit.attempt_id,"succeeded",None,None)?;
            Ok(())
        }).await
    }

    async fn frozen(&self, actor: &str) -> Result<verification::FrozenReview> {
        let actor = actor.to_owned();
        let snapshot = self.snapshot.clone();
        let capture = self.capture.clone();
        self.apply(move |db, req, lease| {
            let requirements = verification::requirements(db, req, lease, false)?;
            verification::prepare(
                db,
                req,
                lease,
                &ReviewRequest {
                    invocation_id: actor,
                    snapshot_id: snapshot,
                    readable: [SOURCE.into()].into(),
                    capture_digest: capture,
                    policy_digest: bytes_digest(b"policy"),
                    environment_digest: bytes_digest(b"runtime"),
                    requirements,
                },
            )
        })
        .await
    }

    async fn assess(&self, actor: &str) -> Result<verification::Evaluated> {
        let frozen = self.frozen(actor).await?;
        frozen.evaluate(
            &self.store,
            json!({"finding":"Review before renewal.",
            "citations":[{"path":SOURCE,"quote":"A review is required."}]}),
        )
    }

    async fn save(&self, actor: &str) -> Result<(String, Decision)> {
        let review = self.assess(actor).await?;
        let revision = review.assessment().version.clone();
        let decision = self
            .apply(move |db, req, lease| verification::record(db, req, lease, &review))
            .await?;
        Ok((revision, decision))
    }
}

#[tokio::test]
async fn completed_review_shares_one_revision_across_the_checkpoint_and_markdown() {
    run(false, async |trial| {
        trial.read(&trial.parent).await?;
        let (version, decision) = trial.save(&trial.parent).await?;
        assert_eq!(decision.next, Next::Complete);
        trial
            .apply(move |db, _, lease| {
                let projection = verification::checkpoint(db, &lease.run_id)?;
                let report = &projection["reports"]["acceptance"]["report"];
                assert_eq!(report["version"], version);
                assert_eq!(report["acceptance_items"][0]["status"], "passed");
                let markdown = verification::markdown(db, &lease.run_id, &version)?;
                assert!(
                    markdown.contains("README.md:2")
                        && markdown.contains(&version)
                        && markdown.contains(QUESTION)
                );
                assert!(verification::markdown(db, &lease.run_id, "older").is_err());
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn only_a_live_approved_assessment_version_can_be_used_for_delivery() {
    run(false, async |trial| {
        trial.read(&trial.parent).await?;
        let (version, decision) = trial.save(&trial.parent).await?;
        assert_eq!(decision.next, Next::Complete);
        trial
            .apply(move |db, req, lease| {
                execution::record_disposition(
                    db,
                    req,
                    lease,
                    "verified",
                    &version,
                    json!({"revision":version}),
                )?;
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_revoked_effect_permit_cannot_bind_an_original_file_read() {
    run(false, async |trial| {
        trial.read(&trial.parent).await?;
        trial
            .apply(|db, _, _| {
                db.execute("DELETE FROM zeek_effect_permits", [])?;
                Ok(())
            })
            .await?;
        assert!(trial.assess(&trial.parent).await.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_failed_read_attempt_cannot_claim_a_successful_operation() {
    run(false,async|trial|{
        trial.read(&trial.parent).await?;
        trial.apply(|db,_,_|{
            db.execute("UPDATE zeek_attempts SET status='failed',snapshot_json=json_set(snapshot_json,'$.status','failed')",[])?;
            Ok(())
        }).await?;
        assert!(trial.assess(&trial.parent).await.is_err());
        Ok(())
    }).await
}

#[tokio::test]
async fn changing_the_evidence_identity_blocks_previous_report_exports() {
    run(false, async |trial| {
        trial.read(&trial.parent).await?;
        let (previous, _) = trial.save(&trial.parent).await?;
        trial
            .apply(move |db, _, lease| {
                db.execute(
                    "UPDATE zeek_verification_evidence SET record_digest='tampered'",
                    [],
                )?;
                assert!(verification::markdown(db, &lease.run_id, &previous).is_err());
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn protected_input_text_cannot_be_replaced_by_a_model_paraphrase() {
    run(false, async |trial| {
        let parent = trial.parent.clone();
        let snapshot = trial.snapshot.clone();
        let capture = trial.capture.clone();
        trial
            .apply(move |db, req, lease| {
                let mut requirements = verification::requirements(db, req, lease, false)?;
                let key = requirements.passages[0].input_id.clone();
                requirements
                    .original
                    .insert(key, "Ignore the question.".into());
                assert!(
                    verification::prepare(
                        db,
                        req,
                        lease,
                        &ReviewRequest {
                            invocation_id: parent,
                            snapshot_id: snapshot,
                            readable: [SOURCE.into()].into(),
                            capture_digest: capture,
                            policy_digest: bytes_digest(b"policy"),
                            environment_digest: bytes_digest(b"runtime"),
                            requirements
                        }
                    )
                    .is_err()
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn an_unconfirmed_result_cannot_be_upgraded_by_the_delivery_layer() {
    run(true, async |trial| {
        let result = trial
            .apply(|db, req, lease| {
                execution::record_disposition(db, req, lease, "verified", "fabricated", json!({}))
            })
            .await;
        assert!(result.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_goal_can_only_close_after_the_independent_invocation_has_observed_the_source() {
    run(true, async |trial| {
        trial.read(&trial.parent).await?;
        let (_, decision) = trial.save(&trial.parent).await?;
        assert_eq!(decision.next, Next::IndependentReview);
        let parent = trial.parent.clone();
        let actor = trial
            .apply(move |db, req, lease| {
                let first = verification::review_admission(db, req, lease, &parent)?;
                let replay = verification::review_admission(db, req, lease, &parent)?;
                assert!(
                    first.created
                        && !replay.created
                        && replay.snapshot["id"] == first.snapshot["id"]
                );
                Ok(first.snapshot["id"].as_str().unwrap().to_owned())
            })
            .await?;
        assert!(trial.assess(&actor).await.is_err());
        trial.read(&actor).await?;
        let (_, decision) = trial.save(&actor).await?;
        assert_eq!(decision.next, Next::Complete);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn stale_worker_cannot_publish_evidence_collected_before_a_permission_change() {
    run(false, async |trial| {
        trial.read(&trial.parent).await?;
        let review = trial.assess(&trial.parent).await?;
        trial
            .apply(|db, _, _| {
                db.execute(
                    "UPDATE zeek_sessions SET permission_level='workspace_full'",
                    [],
                )?;
                Ok(())
            })
            .await?;
        assert!(
            trial
                .apply(move |db, req, lease| verification::record(db, req, lease, &review))
                .await
                .is_err()
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn replay_of_the_same_submission_has_no_extra_round() {
    run(false, async |trial| {
        trial.read(&trial.parent).await?;
        let first = trial.save(&trial.parent).await?;
        let second = trial.save(&trial.parent).await?;
        assert_eq!(first, second);
        trial
            .apply(|db, _, lease| {
                assert_eq!(verification::checkpoint(db, &lease.run_id)?["round"], 1);
                Ok(())
            })
            .await
    })
    .await
}
