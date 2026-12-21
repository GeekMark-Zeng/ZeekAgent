use super::*;
use zeekagent_storage::{
    effects::{self, Owner, Plan},
    rusqlite::params,
};

fn steer(svc: &Fixture<'_>, run: &Value, text: &str) -> Call {
    svc.command_for(
        run,
        "submitRunInput",
        json!({
            "kind":"steer","input":{"content_blocks":[{"type":"text","text":text}]}
        }),
    )
}

async fn snapshot(svc: &Fixture<'_>, run: &str) -> Result<Value> {
    let mut req = svc.command("getRunSnapshot");
    req.path.insert("run_id".into(), run.into());
    svc.store
        .read(move |db| Ok(conversations::handle(db, &req)?.body))
        .await
}

async fn ask(svc: &Fixture<'_>, lease: &Lease) -> Result<Value> {
    svc.checkpoint(lease, "answer").await?;
    svc.apply(
        lease,
        Action::Ask {
            prompt: "Publish the results?".into(),
            input_schema: json!({"type":"object","properties":{"content_blocks":{
            "type":"array","minItems":1,"maxItems":1,"items":{"type":"object","required":["text"],
                "properties":{"text":{"enum":["yes","no"]}}
            }
        }},"required":["content_blocks"]}),
            reason: "Choose whether to publish.".into(),
        },
    )
    .await?;
    snapshot(svc, &lease.run_id).await
}

fn answer(svc: &Fixture<'_>, view: &Value, text: &str) -> Call {
    svc.command_for(
        &view["run"],
        "submitRunInput",
        json!({
            "kind":"answer","question_id":view["questions"][0]["id"],
            "input":{"content_blocks":[{"type":"text","text":text}]}
        }),
    )
}

async fn consume(svc: &Fixture<'_>, lease: &Lease, preserve: bool) -> Result<execution::Boundary> {
    let lease = lease.clone();
    svc.write(move |db, req| execution::boundary(db, req, &lease, preserve))
        .await
}

#[tokio::test]
async fn a_durable_answer_rejoins_the_original_question_exactly_once() {
    setup(async |svc| {
        svc.start("Question", None, false).await?;
        let lease = svc.lease().await?;
        let view = ask(svc, &lease).await?;
        assert_eq!(view["run"]["status"], "waiting_input");
        assert_eq!(view["questions"][0]["status"], "pending");
        assert_eq!(
            svc.post(answer(svc, &view, "other"), "bad")
                .await
                .unwrap_err()
                .status,
            422
        );
        assert!(svc.take(1).await?.is_none());
        let accepted = svc.post(answer(svc, &view, "yes"), "first").await?;
        assert_eq!(
            svc.post(answer(svc, &view, "yes"), "first").await?,
            accepted
        );
        let next = svc.lease().await?;
        assert_eq!(next.run_id, lease.run_id);
        assert_ne!(next.token, lease.token);
        let batch = consume(svc, &next, false).await?;
        assert_eq!(batch.applied.len(), 1);
        assert_eq!(batch.lease.generation, lease.generation);
        assert!(consume(svc, &batch.lease, false).await?.applied.is_empty());
        let saved = snapshot(svc, &lease.run_id).await?;
        assert_eq!(saved["questions"][0]["status"], "answered");
        assert_eq!(saved["inputs"][0]["status"], "applied");
        assert_eq!(saved["messages"][1]["source_ids"][0], accepted.body["id"]);
        assert_eq!(
            saved["messages"][1]["content_blocks"][0]["data"]["question_id"],
            view["questions"][0]["id"]
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn steering_inputs_are_ordered_and_fence_old_generations() {
    setup(async |svc| {
        svc.start("Steer", None, false).await?;
        let lease = svc.lease().await?;
        svc.post(steer(svc, &lease.run, "One"), "first").await?;
        let current = svc.get_run(&lease.run_id).await?;
        svc.post(steer(svc, &current, "Two"), "second").await?;
        let next = consume(svc, &lease, false).await?;
        assert_eq!(next.lease.generation, lease.generation + 1);
        assert_eq!(next.applied[0]["input"]["content_blocks"][0]["text"], "One");
        assert_eq!(next.applied[1]["input"]["content_blocks"][0]["text"], "Two");
        assert_eq!(
            svc.apply(&lease, finish(Outcome::Failed))
                .await
                .unwrap_err()
                .code,
            "run_generation_conflict"
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn applied_steering_events_name_the_generation_that_received_the_input() {
    setup(async |svc| {
        svc.start("Steer", None, false).await?;
        let lease = svc.lease().await?;
        svc.post(steer(svc, &lease.run, "New scope"), "first")
            .await?;
        let consumed = consume(svc, &lease, false).await?;
        let generation = svc
            .store
            .read(|db| {
                Ok(db.query_row(
                    "SELECT generation FROM zeek_events WHERE type='input.applied'",
                    [],
                    |r| r.get::<_, i64>(0),
                )?)
            })
            .await?;
        assert_eq!(consumed.lease.generation, generation);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn preserved_generation_does_not_preserve_an_obsolete_verification_decision() {
    setup(async |svc| {
        svc.start("Hello", None, false).await?;
        let lease = svc.lease().await?;
        let actor = lease.clone();
        svc.write(move |db, req| {
            execution::record_disposition(
                db,
                req,
                &actor,
                "not_required",
                "intent-1",
                json!({"kind":"conversation"}),
            )
        })
        .await?;
        svc.post(steer(svc, &lease.run, "How are you?"), "first")
            .await?;
        let consumed = consume(svc, &lease, true).await?;
        assert_eq!(consumed.lease.generation, lease.generation);
        assert_eq!(
            svc.apply(&lease, finish(Outcome::Succeeded))
                .await
                .unwrap_err()
                .status,
            409
        );
        let actor = consumed.lease.clone();
        svc.write(move |db, req| {
            execution::record_disposition(
                db,
                req,
                &actor,
                "not_required",
                "intent-2",
                json!({"kind":"conversation"}),
            )
        })
        .await?;
        assert_eq!(
            svc.apply(&consumed.lease, finish(Outcome::Succeeded))
                .await?["status"],
            "succeeded"
        );
        Ok(())
    })
    .await
}

fn prepare_approval(db: &Connection, req: &Call, lease: &Lease) -> Result<String> {
    let mut request = effects::register(
        db,
        req,
        Owner::Run(lease),
        Plan {
            key: "approval",
            invocation: None,
            action: json!({"tool":"review"}),
            target: json!({"file":"note"}),
            context: json!({"mode":"trusted_local"}),
            permission_epoch: 1,
        },
    )?;
    let id = "approval_1";
    let op = request["id"].take();
    request["id"] = json!(id);
    request["operation_id"] = op.clone();
    request["request_version"] = request["version"].clone();
    request["status"] = json!("pending");
    db.execute(
        "INSERT INTO zeek_approvals(id,version,operation_id,request_version,run_id,status,snapshot_json)
         VALUES(?,1,?,1,?,'pending',?)",
        params![id,op.as_str(),lease.run_id,request.to_string()]
    )?;
    Ok(id.to_owned())
}

async fn wait_for_decision(svc: &Fixture<'_>, lease: &Lease) -> Result<Value> {
    svc.checkpoint(lease, "approval").await?;
    let own = lease.clone();
    svc.write(move |db, req| {
        let id = prepare_approval(db, req, &own)?;
        execution::apply(
            db,
            req,
            &own,
            Action::WaitApproval {
                approval_ids: vec![id],
            },
        )
    })
    .await
}

async fn decide_approval(svc: &Fixture<'_>, id: &str, status: &'static str) -> Result<()> {
    let owner = id.to_owned();
    svc.write(move |db, req| {
        db.execute(
            "UPDATE zeek_approvals SET version=2,status=?1,decision_json=json_object('status',?1),
             snapshot_json=json_set(snapshot_json,'$.status',?1,'$.version',2) WHERE run_id=?2",
            [status, &owner],
        )?;
        execution::resume_approved(db, req, &owner)
    })
    .await
}

#[tokio::test]
async fn a_rejected_approval_wakes_the_owner_without_issuing_authority() {
    setup(async |svc| {
        svc.start("Wait", None, false).await?;
        let lease = svc.lease().await?;
        let waiting = wait_for_decision(svc, &lease).await?;
        assert_eq!(waiting["status"], "waiting_approval");
        assert!(svc.take(1).await?.is_none());
        decide_approval(svc, &lease.run_id, "rejected").await?;
        let active = svc.lease().await?;
        assert_eq!(active.run_id, lease.run_id);
        assert_ne!(active.token, lease.token);
        let view = snapshot(svc, &active.run_id).await?;
        assert_eq!(view["approvals"][0]["status"], "rejected");
        assert_eq!(view["run"]["pending_approval_ids"], json!([]));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cancelling_a_ready_approval_withdraws_the_unused_grant() {
    setup(async |svc| {
        svc.start("Wait", None, false).await?;
        let lease = svc.lease().await?;
        wait_for_decision(svc, &lease).await?;
        decide_approval(svc, &lease.run_id, "approved").await?;
        let ready = svc.get_run(&lease.run_id).await?;
        svc.post(svc.command_for(&ready, "cancelRun", json!({})), "stop")
            .await?;
        let view = snapshot(svc, &lease.run_id).await?;
        assert_eq!(view["approvals"][0]["status"], "superseded");
        assert!(svc.take(1).await?.is_none());
        Ok(())
    })
    .await
}

async fn upload(svc: &Fixture<'_>) -> Result<()> {
    svc.write(|db, _| {
        for (id, media) in [("file", "text/plain"), ("image", "image/png")] {
            let item = json!({"id":id,"media_type":media,"status":"ready",
              "origin":{"kind":"upload","purpose":"message","session_id":null}});
            db.execute(
                "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",
                params![id, item.to_string()],
            )?;
        }
        Ok(())
    })
    .await
}

#[tokio::test]
async fn attached_inputs_select_each_artifact_once_and_keep_explicit_image_detail() {
    setup(async |svc| {
        upload(svc).await?;
        let mut start = svc.command("createSessionFromMessage");
        start.body = json!({"workspace_id":null,"execution_mode":"trusted_local","input":{
            "content_blocks":[{"type":"image","artifact_id":"image","detail":"high"}],
            "attachments":["image","file"]}});
        let run = svc.post(start, "first").await?.body;
        let messages = snapshot(svc, run["run"]["run_id"].as_str().unwrap()).await?;
        let blocks = messages["messages"][0]["content_blocks"]
            .as_array()
            .unwrap();
        assert_eq!(blocks.len(), 2);
        assert_eq!(blocks[0]["type"], "image");
        assert_eq!(blocks[0]["data"]["detail"], "high");
        assert_eq!(blocks[1]["type"], "artifact");
        assert_eq!(blocks[1]["artifact_id"], "file");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn applied_inputs_include_their_authorized_attachment() {
    setup(async |svc| {
        upload(svc).await?;
        svc.start("Start", None, false).await?;
        let lease = svc.lease().await?;
        let mut change = steer(svc, &lease.run, "Read it");
        change.body["input"]["attachments"] = json!(["file"]);
        let input = svc.post(change, "next").await?.body;
        consume(svc, &lease, false).await?;
        let snapshot = snapshot(svc, &lease.run_id).await?;
        let message = &snapshot["messages"][1];
        assert_eq!(message["source_ids"][0], input["id"]);
        assert_eq!(message["content_blocks"][1]["artifact_id"], "file");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn cancelling_approval_closes_the_waiting_invocation_without_starting_an_effect() {
    setup(async |svc| {
        svc.start("Approval", None, false).await?;
        let lease = svc.lease().await?;
        let own = lease.clone();
        let id = svc
            .write(move |db, req| {
                let spec = execution::InvocationSpec::main("main", "fixture/model");
                let result = execution::begin_invocation(db, req, &own, &spec)?;
                Ok(result.snapshot["id"].as_str().unwrap().to_owned())
            })
            .await?;
        let wait = wait_for_decision(svc, &lease).await?;
        let reply = svc
            .post(svc.command_for(&wait, "cancelRun", json!({})), "stop")
            .await?;
        assert_eq!(reply.body["status"], "cancelled");
        svc.store
            .read(move |db| {
                assert_eq!(execution::get_invocation(db, &id)?["status"], "cancelled");
                assert_eq!(
                    db.query_row(
                        "SELECT status FROM zeek_operations WHERE run_id=?",
                        [lease.run_id],
                        |r| r.get::<_, String>(0)
                    )?,
                    "not_started"
                );
                Ok(())
            })
            .await
    })
    .await;
}
