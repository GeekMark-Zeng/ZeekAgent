//! Formal read-only acceptance via real run admission, effect ownership,
//! sealed artifact bytes, and the single-writer delivery projection.
include!("verification/fixture.rs");
#[path = "verification/configured.rs"]
mod configured;
#[path = "verification/effective.rs"]
mod effective;
use zeekagent_storage::verification::{self, Decision, Next, ReviewRequest};

async fn run(goal: bool, check: impl AsyncFnOnce(&Trial) -> Result<()>) {
    with_workspace(goal, "sim", "workspace_readonly", check).await
}

impl Trial {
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
                public_call:None,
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

async fn reviewer(trial: &Trial) -> Result<String> {
    trial.read(&trial.parent).await?;
    trial.save(&trial.parent).await?;
    let parent = trial.parent.clone();
    trial
        .apply(move |db, req, lease| {
            let entry = verification::review_admission(db, req, lease, &parent)?;
            Ok(entry.snapshot["id"].as_str().unwrap().to_owned())
        })
        .await
}

#[tokio::test]
async fn interrupted_provider_dispatch_must_not_receive_a_second_reservation() {
    run(true, async |trial| {
        let actor = reviewer(trial).await?;
        let original = actor.clone();
        trial
            .apply(move |db, req, lease| {
                let slot = verification::reserve_step(
                    db,
                    req,
                    lease,
                    &original,
                    0,
                    &bytes_digest(b"model"),
                )?;
                assert!(matches!(slot, verification::Resume::Begin(_)));
                Ok(())
            })
            .await?;
        let error = trial
            .apply(move |db, req, lease| {
                verification::reserve_step(db, req, lease, &actor, 0, &bytes_digest(b"model"))
                    .map(|_| ())
            })
            .await
            .unwrap_err();
        assert_eq!(error.code, "operation_result_unknown");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_completed_provider_step_is_only_replayed_for_its_original_request() {
    run(true, async |trial| {
        let actor = reviewer(trial).await?;
        trial
            .apply(move |db, req, lease| {
                let hash = bytes_digest(b"model");
                assert!(!verification::started_with(db, req, lease, &actor, &hash)?);
                let verification::Resume::Begin(slot) =
                    verification::reserve_step(db, req, lease, &actor, 0, &hash)?
                else {
                    return Err(Error::invalid("Missing dispatch reservation."));
                };
                let expected = json!({"calls":[{"name":"read_file","arguments":{"path":SOURCE}}]});
                verification::settle_step(db, req, lease, slot, &expected)?;
                assert!(verification::started_with(db, req, lease, &actor, &hash)?);
                assert!(!verification::started_with(
                    db,
                    req,
                    lease,
                    &actor,
                    &bytes_digest(b"other")
                )?);
                assert!(
                    matches!(verification::reserve_step(db,req,lease,&actor,0,&hash)?,
                verification::Resume::Recorded(reply) if reply==expected)
                );
                assert!(
                    verification::reserve_step(
                        db,
                        req,
                        lease,
                        &actor,
                        0,
                        &bytes_digest(b"changed")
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
