use super::*;
use zeekagent_storage::execution::{
    AttemptSpec, Delta, InvocationSpec, append_delta, append_deltas, begin_attempt,
    begin_invocation, finish_attempt, finish_invocation, finish_message, publish_message,
};

fn open(db: &Connection, req: &Call, lease: &Lease) -> Result<String> {
    let r = begin_invocation(
        db,
        req,
        lease,
        &InvocationSpec::main("main", "fixture/model"),
    )?;
    let i = r.snapshot["id"].as_str().unwrap();
    let a = begin_attempt(
        db,
        req,
        lease,
        &AttemptSpec::model(i, "model", "fixture/model"),
    )?;
    Ok(a.snapshot["id"].as_str().unwrap().to_owned())
}

fn chunk(id: &str, key: &str, text: &str) -> Delta {
    Delta {
        attempt_id: id.into(),
        event_key: key.into(),
        block_id: "body".into(),
        kind: "text".into(),
        text: text.into(),
    }
}

#[tokio::test]
async fn stream_batch_replay_is_ordered_and_snapshot_bound() {
    setup(async |svc|{
        svc.start("Stream",None,false).await?;
        let lease=svc.lease().await?;
        svc.write(move |db,req|{
            let id=open(db,req,&lease)?;
            let input=[chunk(&id,"e1","One "),chunk(&id,"e2","two")];
            let msg=append_deltas(db,req,&lease,&input)?;
            assert_eq!(msg["content_blocks"][0]["text"],"One two");
            let mut read=Call::new("listMessages");
            read.path.insert("session_id".into(),lease.session_id.clone());
            let old=conversations::handle(db,&read)?.body;
            let replay=append_deltas(db,req,&lease,&input)?;
            assert_eq!(replay,msg);
            let more=append_delta(db,req,&lease,&chunk(&id,"e3"," three"))?;
            assert_eq!(more["content_blocks"][0]["text"],"One two three");
            assert_eq!(more["version"],2);
            let sealed=finish_message(db,req,&lease,&id,"completed")?;
            assert_eq!(sealed["version"],3);
            assert_eq!(finish_message(db,req,&lease,&id,"completed")?,sealed);
            let now=conversations::handle(db,&read)?.body;
            assert_eq!(now["items"][1],sealed);
            read.query.insert("snapshot_cursor".into(),old["snapshot_cursor"].as_str().unwrap().into());
            assert_eq!(conversations::handle(db,&read)?.body["items"],old["items"]);
            let events:String=db.query_row(
                "SELECT json_group_array(json_extract(payload_json,'$.delta_index') ORDER BY sequence)
                 FROM zeek_events WHERE type='message.delta' AND attempt_id=?",[id],|r|r.get(0)
            )?;
            assert_eq!(events,"[0,1,2]");
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn conflicting_delta_is_rolled_back_with_its_entire_batch() {
    setup(async |svc| {
        svc.start("Stream", None, false).await?;
        let lease = svc.lease().await?;
        let worker = lease.clone();
        let id = svc
            .write(move |db, req| {
                let id = open(db, req, &worker)?;
                append_delta(db, req, &worker, &chunk(&id, "e1", "First"))?;
                Ok(id)
            })
            .await?;
        let item = lease.clone();
        let attempt = id.clone();
        assert_eq!(
            svc.write(move |db, req| append_deltas(
                db,
                req,
                &item,
                &[
                    chunk(&attempt, "e2", "bad"),
                    chunk(&attempt, "e1", "conflict")
                ]
            ))
            .await
            .unwrap_err()
            .status,
            409
        );
        let next = svc
            .write(move |db, req| append_delta(db, req, &lease, &chunk(&id, "e2", " second")))
            .await?;
        assert_eq!(next["content_blocks"][0]["text"], "First second");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_sealed_message_and_job_snapshot_share_one_authoritative_reply() {
    setup(async |svc| {
        svc.start("Stream", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = open(db, req, &lease)?;
            let publish = || {
                publish_message(
                    db,
                    req,
                    &lease,
                    &id,
                    "assistant",
                    vec![json!({"type":"text","text":"Reply"})],
                )
            };
            let saved = publish()?;
            let item = finish_attempt(db, req, &lease, &id, "succeeded", None, None)?;
            assert_eq!(publish()?, saved);
            finish_invocation(
                db,
                req,
                &lease,
                item["invocation_id"].as_str().unwrap(),
                "succeeded",
                Some("Reply"),
                None,
            )?;
            let mut get = Call::new("getRunSnapshot");
            get.path.insert("run_id".into(), lease.run_id.clone());
            let snapshot = conversations::handle(db, &get)?.body;
            assert_eq!(snapshot["messages"].as_array().unwrap().len(), 2);
            assert_eq!(snapshot["messages"][1], saved);
            assert_eq!(snapshot["invocations"][0]["status"], "succeeded");
            assert_eq!(snapshot["invocations"][0]["summary"], "Reply");
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn unfinished_stream_must_not_appear_in_a_successful_delivery() {
    setup(async |svc| {
        svc.start("Stream", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = open(db, req, &lease)?;
            append_delta(db, req, &lease, &chunk(&id, "e1", "Incomplete"))?;
            let result = finish_attempt(db, req, &lease, &id, "succeeded", None, None)?;
            finish_invocation(
                db,
                req,
                &lease,
                result["invocation_id"].as_str().unwrap(),
                "succeeded",
                None,
                None,
            )?;
            execution::record_disposition(
                db,
                req,
                &lease,
                "not_required",
                "intent:chat",
                json!({"kind":"question"}),
            )?;
            assert_eq!(
                execution::apply(db, req, &lease, finish(Outcome::Succeeded))
                    .unwrap_err()
                    .status,
                409
            );
            Ok(())
        })
        .await
    })
    .await
}

fn proposal() -> zeekagent_model_api::ToolCall {
    zeekagent_model_api::ToolCall {
        call_id: "call_1".into(),
        name: "read".into(),
        arguments: json!({"path":"guide.md"}).as_object().unwrap().clone(),
    }
}

#[tokio::test]
async fn completed_provider_output_reuses_the_original_public_blocks_and_adds_tools_once() {
    use execution::complete_assistant;
    setup(async |svc| {
        svc.start("Stream", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = open(db, req, &lease)?;
            let mut summary = chunk(&id, "e0", "Public ");
            summary.kind = "reasoning".into();
            summary.block_id = "summary".into();
            let head = append_deltas(db, req, &lease, &[summary, chunk(&id, "e1", "Current")])?;
            let final_output = || {
                complete_assistant(
                    db,
                    req,
                    &lease,
                    &id,
                    "Current answer",
                    "Public summary",
                    &[proposal()],
                )
            };
            let final_message = final_output()?;
            assert_eq!(final_message["id"], head["id"]);
            assert_eq!(final_message["content_blocks"][0]["block_id"], "summary");
            assert_eq!(final_message["content_blocks"][0]["text"], "Public summary");
            assert_eq!(final_message["content_blocks"][1]["block_id"], "body");
            assert_eq!(final_message["content_blocks"][1]["text"], "Current answer");
            assert_eq!(final_message["content_blocks"][2]["tool_call_id"], "call_1");
            assert_eq!(final_message, final_output()?);
            let events: String = db.query_row(
                "SELECT json_group_array(type ORDER BY sequence) FROM zeek_events
                 WHERE attempt_id=? AND (type LIKE '%.delta' OR type='message.completed')",
                [&id],
                |r| r.get(0),
            )?;
            assert_eq!(
                events,
                r#"["reasoning.delta","message.delta","tool_call.delta","message.completed"]"#
            );
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn completed_provider_output_cannot_rewrite_the_streamed_prefix() {
    use execution::complete_assistant;
    setup(async |svc| {
        svc.start("Stream", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = open(db, req, &lease)?;
            append_delta(db, req, &lease, &chunk(&id, "e1", "A"))?;
            assert_eq!(
                complete_assistant(db, req, &lease, &id, "B", "", &[proposal()])
                    .unwrap_err()
                    .status,
                409
            );
            let original = complete_assistant(db, req, &lease, &id, "A", "", &[])?;
            assert_eq!(original["content_blocks"].as_array().unwrap().len(), 1);
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn completed_provider_output_can_be_a_tool_only_response() {
    use execution::complete_assistant;
    setup(async |svc| {
        svc.start("Tool", None, false).await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            let id = open(db, req, &lease)?;
            assert!(
                complete_assistant(db, req, &lease, &id, "", "", &[proposal(), proposal()])
                    .is_err()
            );
            let direct = complete_assistant(db, req, &lease, &id, "", "", &[proposal()])?;
            assert_eq!(direct["content_blocks"][0]["type"], "tool_call");
            assert_eq!(
                direct["content_blocks"][0]["text"],
                r#"{"path":"guide.md"}"#
            );
            assert_eq!(
                direct,
                complete_assistant(db, req, &lease, &id, "", "", &[proposal()])?
            );
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn cold_start_seals_only_the_orphaned_output_and_cannot_replay_it() {
    setup(async |svc| {
        svc.start("Start", None, false).await?;
        let lease = svc.lease().await?;
        svc.checkpoint(&lease, "dispatch").await?;
        let own = lease.clone();
        let (attempt, invocation, message) = svc
            .write(move |db, req| {
                let id = open(db, req, &own)?;
                let m = append_delta(db, req, &own, &chunk(&id, "part", "Pending"))?;
                Ok((
                    id,
                    m["invocation_id"].as_str().unwrap().to_owned(),
                    m["id"].as_str().unwrap().to_owned(),
                ))
            })
            .await?;
        svc.write(execution::recover).await?;
        assert!(svc.write(execution::recover).await?.is_empty());
        let run = svc.get_run(&lease.run_id).await?;
        assert_eq!(run["status"], "recovery_required");
        assert!(run["usage"]["total_tokens"].is_null());
        svc.store
            .read(move |db| {
                assert_eq!(execution::get_attempt(db, &attempt)?["status"], "failed");
                assert_eq!(
                    execution::get_invocation(db, &invocation)?["status"],
                    "failed"
                );
                let mut req = Call::new("getMessage");
                req.path.insert("message_id".into(), message);
                let saved = conversations::handle(db, &req)?.body;
                assert_eq!(saved["status"], "failed");
                assert_eq!(saved["content_blocks"][0]["text"], "Pending");
                assert_eq!(
                    db.query_row(
                        "SELECT count(*) FROM zeek_usage_records WHERE attempt_id=?",
                        [attempt],
                        |r| r.get::<_, i64>(0)
                    )?,
                    1
                );
                Ok(())
            })
            .await
    })
    .await;
}
