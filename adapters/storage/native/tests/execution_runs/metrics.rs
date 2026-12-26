use super::*;
use zeekagent_storage::execution::{AttemptSpec, Delta, InvocationSpec};

fn read(id: &str, op: &str) -> Call {
    let mut req = Call::new(op);
    req.path.insert("run_id".into(), id.into());
    req
}
fn actor(db: &Connection, req: &Call, lease: &Lease) -> Result<String> {
    let accepted = execution::begin_invocation(
        db,
        req,
        lease,
        &InvocationSpec::main("main", "fixture/model"),
    )?;
    Ok(accepted.snapshot["id"].as_str().unwrap().to_owned())
}

#[tokio::test]
async fn partial_counts_and_context_estimates_remain_separate_from_exact_usage() {
    setup(async |svc|{
        svc.start("Metrics",None,false).await?;
        let lease=svc.lease().await?;
        svc.write(move|db,req|{
            let actor=actor(db,req,&lease)?;
            for (key,input) in [("first",Some(0)),("second",None)]{
                let attempt=execution::begin_attempt(db,req,&lease,&AttemptSpec::model(&actor,key,"fixture/model"))?;
                let id=attempt.snapshot["id"].as_str().unwrap();
                let ctx=json!({"id":key,"version":1,"diagnostics":[
                    {"code":"context_token_estimate","details":{"activity":"implementation","tool_tokens":4}},
                    {"code":"working_context","details":{"archived":2,"last_action":"archive","private":"do not emit"}},
                    {"code":"context_compressed","details":{"input_tokens_before":50,"input_tokens_after":21}}
                ]});
                db.execute("INSERT INTO zeek_contexts(id,version,session_id,invocation_id,attempt_id,context_epoch,
                    snapshot_json) VALUES(?,1,?,?,?,0,?)",rusqlite::params![key,lease.session_id,actor,id,ctx.to_string()])?;
                let measured=json!({"input_tokens":input,"output_tokens":6,"estimated":false,"source":"provider"});
                execution::finish_attempt(db,req,&lease,id,"succeeded",Some(measured),None)?;
            }
            let report=execution::handle(db,&read(&lease.run_id,"getRunMetrics"))?.body;
            assert_eq!(report["requests"],2);
            assert_eq!(report["actor"]["main"]["output_tokens"],12);
            assert_eq!(report["partial_usage"]["input_tokens"],json!({"known_sum":0,"reported_requests":1}));
            assert!(report["usage"]["input_tokens"].is_null());
            assert_eq!(report["activity"]["implementation"]["requests"],2);
            assert_eq!(report["input_estimates"]["tool_tokens"],8);
            assert_eq!(report["latest_input"]["tool_tokens"],4);
            assert_eq!(report["working_context"],json!({"last_action":"archive","archived":2,
                "compaction_saved_tokens":29}));
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn inspected_run_reports_estimates_from_its_own_native_capture() {
    use zeekagent_models::{Message, ModelRequest};
    use zeekagent_storage::{context::Capture, inference::run};

    setup(async |svc| {
        svc.start("Native estimates", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let actor = actor(db, req, &lease)?;
            let request = ModelRequest::chat(vec![
                Message::System("Keep the response brief.".into()),
                Message::user("Read and describe the log."),
            ]);
            let model = run::run_binding(db, &lease)?;
            let attempt = execution::begin_attempt(
                db,
                req,
                &lease,
                &AttemptSpec::model(&actor, "native", "fixture/model"),
            )?;
            let id = attempt.snapshot["id"].as_str().unwrap();
            Capture::new(&request)?.record(db, req, &lease, &actor, id, &model)?;
            let measured =
                json!({"input_tokens":117,"output_tokens":6,"estimated":false,"source":"provider"});
            execution::finish_attempt(db, req, &lease, id, "succeeded", Some(measured), None)?;
            let report = execution::handle(db, &read(&lease.run_id, "getRunMetrics"))?.body;
            let latest = &report["latest_input"];
            assert!(
                latest["system_tokens"].as_u64().is_some_and(|n| n > 0),
                "{latest}"
            );
            assert!(
                latest["conversation_tokens"]
                    .as_u64()
                    .is_some_and(|n| n > 0)
            );
            assert_eq!(latest["tool_tokens"], 0);
            assert_eq!(report["input_estimates"], *latest);
            assert_eq!(report["usage"]["input_tokens"], 117);
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn realtime_rate_uses_received_bytes_and_terminal_rate_uses_provider_counts() {
    setup(async |svc| {
        svc.start("Rate", None, false).await?;
        let lease = svc.lease().await?;
        let owned = lease.clone();
        svc.write(move |db, req| {
            let mut start = Call::new("stream");
            start.epoch = req.epoch.clone();
            start.now = "2026-12-21T10:00:00Z".into();
            let actor = actor(db, &start, &owned)?;
            let attempt = execution::begin_attempt(
                db,
                &start,
                &owned,
                &AttemptSpec::model(&actor, "model", "fixture/model"),
            )?;
            let id = attempt.snapshot["id"].as_str().unwrap();
            let mut sample = read(&owned.run_id, "getRunOutputRate");
            sample.now = start.now.clone();
            assert_eq!(
                execution::handle(db, &sample)?.body["model_activity"]["state"],
                "waiting"
            );
            let text = Delta {
                attempt_id: id.into(),
                event_key: "one".into(),
                block_id: "body".into(),
                kind: "text".into(),
                text: "abcdefghijkl".into(),
            };
            execution::append_delta(db, &start, &owned, &text)?;
            execution::append_delta(db, &start, &owned, &text)?;
            let observed = execution::handle(db, &sample)?.body;
            assert_eq!(observed["tokens_per_second"], 1.0);
            assert_eq!(observed["model_activity"]["state"], "receiving");
            sample.now = "2026-12-21T10:00:04Z".into();
            assert_eq!(
                execution::handle(db, &sample)?.body["tokens_per_second"],
                0.0
            );
            start.now = "2026-12-21T10:00:02Z".into();
            execution::finish_message(db, &start, &owned, id, "completed")?;
            let measured = json!({"estimated":false,"source":"provider","output_tokens":20});
            execution::finish_attempt(db, &start, &owned, id, "succeeded", Some(measured), None)?;
            execution::finish_invocation(db, &start, &owned, &actor, "succeeded", None, None)?;
            Ok(())
        })
        .await?;
        svc.apply(&lease, finish(Outcome::Failed)).await?;
        let summary = svc
            .store
            .read(move |db| execution::handle(db, &read(&lease.run_id, "getRunOutputRate")))
            .await?
            .body;
        assert_eq!(summary["mode"], "average");
        assert_eq!(summary["estimated"], false);
        assert_eq!(summary["tokens_per_second"], 10.0);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn only_attached_artifacts_are_listed_and_the_cursor_is_bound_to_one_run() {
    setup(async |svc|{
        let mut ids=vec![];
        for key in ["one","two","not-sent"]{
            let result=zeekagent_storage::artifacts::upload(svc.store,json!({"purpose":"message","filename":key}),
                key,key.as_bytes().to_vec(),"text/plain".into()).await?;
            ids.push(result.body["id"].as_str().unwrap().to_owned());
        }
        let mut req=svc.command("createSessionFromMessage");
        req.body=json!({"workspace_id":null,"execution_mode":"trusted_local","permission_level":"workspace_readonly",
            "input":{"content_blocks":[{"type":"text","text":"Read both"}],"attachments":&ids[..2]}});
        let task=svc.post(req,"artifact-run").await?.body;
        let other=svc.start("Unrelated",None,false).await?;
        svc.store.read(move|db|{
            let mut request=read(task["run"]["run_id"].as_str().unwrap(),"listRunArtifacts");
            request.query.insert("limit".into(),"1".into());
            let one=execution::handle(db,&request)?.body;
            request.query.insert("cursor".into(),one["next_cursor"].as_str().unwrap().into());
            let two=execution::handle(db,&request)?.body;
            ids.truncate(2);
            ids.sort();
            assert_eq!(one["items"][0]["id"],ids[0]);
            assert_eq!(two["items"][0]["id"],ids[1]);
            assert!(two["next_cursor"].is_null());
            request.path.insert("run_id".into(),other["run"]["run_id"].as_str().unwrap().into());
            assert!(execution::handle(db,&request).is_err());
            Ok(())
        }).await
    }).await
}
