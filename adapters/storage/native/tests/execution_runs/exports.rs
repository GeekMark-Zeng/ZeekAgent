use super::*;
use std::io::{Cursor, Read};
use zeekagent_models::client::Cancellation;
use zeekagent_storage::artifacts;

fn action(svc: &Fixture<'_>, row: &Value, op: &str, body: Value) -> Call {
    let mut c = svc.command(op);
    c.path.insert(
        "session_id".into(),
        row["session"]["id"].as_str().unwrap().into(),
    );
    c.body = body;
    c
}

async fn receive(svc: &Fixture<'_>, job: &str) -> Result<(Value, Vec<u8>)> {
    let lease = svc
        .write(|db, req| Ok(execution::claim_job(db, req, "export", &["export"])?.unwrap()))
        .await?;
    assert_eq!(lease.job_id, job);
    conversations::run_job(
        svc.store,
        svc.command("export"),
        lease,
        &Cancellation::new(),
    )
    .await?;
    let key = job.to_owned();
    let data = svc
        .store
        .read(move |db| {
            let text: String = db.query_row(
                "SELECT snapshot_json FROM zeek_jobs WHERE id=?",
                [key],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str::<Value>(&text)?)
        })
        .await?;
    assert_eq!(data["status"], "succeeded", "{data}");
    artifacts::download(
        svc.store,
        data["result"]["artifact_id"].as_str().unwrap().into(),
    )
    .await
}

#[tokio::test]
async fn transcript_does_not_follow_later_messages_or_emit_private_provider_state() {
    setup(async |svc| {
        let row = svc.start("Initial", None, false).await?;
        let cmd = action(svc, &row, "exportSession", json!({"format":"json"}));
        let ack = svc.post(cmd, "export").await?;
        let next = action(
            svc,
            &row,
            "createTurn",
            json!({"input":{"content_blocks":[{"type":"text","text":"Late"}]}}),
        );
        svc.post(next, "later").await?;
        let (meta, raw) = receive(svc, ack.body["job_id"].as_str().unwrap()).await?;
        assert_eq!(meta["media_type"], "application/json");
        let doc: Value = serde_json::from_slice(&raw)?;
        assert_eq!(doc["messages"].as_array().unwrap().len(), 1);
        assert_eq!(doc["messages"][0]["content_blocks"][0]["text"], "Initial");
        assert!(doc.get("operations").is_none() && doc.get("attempts").is_none());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn html_escapes_tags_and_disables_active_content() {
    setup(async |svc| {
        let row = svc.start("<script>unsafe</script>", None, false).await?;
        let app = svc
            .post(
                action(svc, &row, "exportSession", json!({"format":"html"})),
                "html",
            )
            .await?;
        let (_, bytes) = receive(svc, app.body["job_id"].as_str().unwrap()).await?;
        let text = String::from_utf8(bytes).unwrap();
        assert!(!text.contains("<script>"));
        assert!(text.contains("&lt;script&gt;unsafe"));
        assert!(text.contains("default-src 'none'"));
        Ok(())
    })
    .await
}

fn append_reply(
    db: &Connection,
    req: &Call,
    owner: &Lease,
    actor: Option<&str>,
    blocks: Vec<Value>,
) -> Result<Value> {
    conversations::append_message(
        db,
        req,
        conversations::NewMessage {
            session_id: &owner.session_id,
            turn_id: Some(&owner.turn_id),
            invocation_id: actor,
            attempt_id: None,
            role: "assistant",
            agent_name: None,
            status: "completed",
            source_ids: vec![],
            blocks,
        },
    )
}

#[tokio::test]
async fn unlinked_historical_attachments_have_a_safe_placeholder_in_rendered_exports() {
    setup(async |svc| {
        let row = svc.start("History", None, false).await?;
        let owner = svc.lease().await?;
        svc.write(move |db, req| {
            append_reply(db, req, &owner, None, vec![
                json!({"type":"artifact","block_id":"item","data":{"private":"DO_NOT_RENDER"}}),
                json!({"type":"image","block_id":"image","artifact_id":null,"text":"DO_NOT_RENDER"}),
                json!({"type":"text","block_id":"answer","text":"Visible reply"}),
            ])
        }).await?;
        for format in ["markdown", "html"] {
            let request = action(svc, &row, "exportSession", json!({"format":format}));
            let ack = svc.post(request, format).await?;
            let (_, bytes) = receive(svc, ack.body["job_id"].as_str().unwrap()).await?;
            let rendered = String::from_utf8(bytes).unwrap();
            assert!(rendered.contains("Visible reply"));
            assert!(rendered.contains("Artifact omitted: unavailable"));
            assert!(rendered.contains("Image omitted: unavailable"));
            assert!(!rendered.contains("DO_NOT_RENDER"));
        }
        Ok(())
    }).await
}

#[tokio::test]
async fn fork_share_preview_selects_only_proven_main_messages_by_default() {
    setup(async |svc| {
        let mut create = svc.command("createSessionFromMessage");
        create.body = json!({"workspace_id":null,"execution_mode":"trusted_local",
            "permission_level":"workspace_readonly","harness_mode":"standard",
            "input":{"content_blocks":[{"type":"text","text":"Public question"}]}});
        let row = svc.post(create, "start").await?.body;
        let owner = svc.lease().await?;
        let boundary = svc.write(move |db, req| {
            let start = |spec| execution::begin_invocation(db, req, &owner, &spec)
                .map(|item| item.snapshot["id"].as_str().unwrap().to_owned());
            let main = start(execution::InvocationSpec::main("main", "fixture/model"))?;
            let mut sub = execution::InvocationSpec::main("child", "fixture/model");
            sub.kind = "subagent".into();
            sub.parent_id = Some(main.clone());
            let child = start(sub)?;
            let line = |actor: &str, text: &str| {
                append_reply(db, req, &owner, Some(actor), vec![json!({"type":"text","text":text})])
            };
            line(&child, "Child detail")?;
            let cut = line(&main, "Main answer")?;
            line(&main, "After fork boundary")?;
            Ok(cut)
        }).await?;
        let preview = action(svc, &row, "previewFork",
            json!({"message_id":boundary["id"],"expected_message_version":boundary["version"]}));
        let cut = svc.post(preview, "preview").await?.body;
        let fork = action(svc, &row, "createFork",
            json!({"preview_id":cut["preview_id"],"history_prefix_hash":cut["history_prefix_hash"]}));
        svc.post(fork, "fork").await?;
        let work = svc.write(|db, req| Ok(execution::claim_job(db, req, "fork", &["fork"])?.unwrap())).await?;
        let child = json!({"session":{"id":work.session_id}});
        conversations::run_job(svc.store, svc.command("fork"), work, &Cancellation::new()).await?;
        for detailed in [false, true] {
            let preview = action(svc, &child, "previewShare", json!({"visibility":"secret",
                "options":{"format":"markdown","include_subagent_details":detailed}}));
            let result = svc.post(preview, if detailed {"full"} else {"default"}).await?;
            let text = result.body["files"][0]["content"].as_str().unwrap();
            assert!(text.contains("Public question"));
            assert!(text.contains("Main answer"));
            assert!(!text.contains("After fork boundary"));
            assert_eq!(text.contains("Child detail"), detailed);
        }
        Ok(())
    }).await
}

#[tokio::test]
async fn a_subagent_without_a_parent_link_is_not_a_main_invocation() {
    setup(async |svc| {
        let mut create = svc.command("createSessionFromMessage");
        create.body = json!({"workspace_id":null,"execution_mode":"trusted_local",
            "permission_level":"workspace_readonly","harness_mode":"standard",
            "input":{"content_blocks":[{"type":"text","text":"Original question"}]}});
        let row = svc.post(create, "start").await?.body;
        let owner = svc.lease().await?;
        svc.write(move |db, req| {
            let mut spec = execution::InvocationSpec::main("child", "fixture/model");
            spec.kind = "subagent".into();
            let child = execution::begin_invocation(db, req, &owner, &spec)?.snapshot;
            append_reply(
                db,
                req,
                &owner,
                child["id"].as_str(),
                vec![json!({"type":"text","text":"Nested answer"})],
            )
        })
        .await?;
        let cmd = action(svc, &row, "exportSession", json!({"format":"json"}));
        let ack = svc.post(cmd, "export").await?;
        let (_, raw) = receive(svc, ack.body["job_id"].as_str().unwrap()).await?;
        let doc: Value = serde_json::from_slice(&raw)?;
        assert_eq!(doc["messages"].as_array().unwrap().len(), 1);
        assert_eq!(doc["subagent_summaries"].as_array().unwrap().len(), 1);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn unavailable_or_foreign_invocations_cannot_supply_default_export_content() {
    setup(async |svc| {
        svc.start("Other session", None, false).await?;
        let other = svc.lease().await?;
        let row = svc.start("Current session", None, false).await?;
        let owner = svc.lease().await?;
        svc.write(move |db, req| {
            let foreign = execution::begin_invocation(
                db,
                req,
                &other,
                &execution::InvocationSpec::main("foreign", "fixture/model"),
            )?
            .snapshot;
            for id in ["retired_invocation", foreign["id"].as_str().unwrap()] {
                append_reply(
                    db,
                    req,
                    &owner,
                    Some(id),
                    vec![
                        json!({"type":"text","text":"Unverified reply"}),
                        json!({"type":"artifact","artifact_id":"unavailable_attachment"}),
                    ],
                )?;
            }
            Ok(())
        })
        .await?;
        let request = action(
            svc,
            &row,
            "previewShare",
            json!({"visibility":"secret",
            "options":{"format":"markdown","include_artifacts":true}}),
        );
        let result = svc.post(request, "preview").await?;
        let text = result.body["files"][0]["content"].as_str().unwrap();
        assert!(text.contains("Current session"));
        assert!(!text.contains("Unverified reply"));
        assert!(!result.body.to_string().contains("unavailable_attachment"));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn bundled_export_uses_the_attachment_digest_and_an_unbreakable_fence() {
    setup(async|svc|{
        let data=b"Selected bytes";
        let item=artifacts::upload(svc.store,json!({"filename":"../../source.txt"}),"attachment",
            data.to_vec(),"text/plain".into()).await?;
        let mut command=svc.command("createSessionFromMessage");
        command.body=json!({"workspace_id":null,"execution_mode":"trusted_local","permission_level":"workspace_readonly",
            "input":{"content_blocks":[{"type":"text","text":"line\n````\n<script>"}],
                "attachments":[item.body["id"]]}});
        let row=svc.post(command,"bundle").await?.body;
        let req=action(svc,&row,"exportSession",json!({"format":"markdown","include_artifacts":true}));
        let ack=svc.post(req,"download").await?;
        let (_,raw)=receive(svc,ack.body["job_id"].as_str().unwrap()).await?;
        let mut archive=zip::ZipArchive::new(Cursor::new(raw)).unwrap();
        let file=format!("attachments/{}",&item.body["digest"].as_str().unwrap()[7..]);
        let mut bytes=vec![];
        archive.by_name(&file).unwrap().read_to_end(&mut bytes).unwrap();
        assert_eq!(bytes,data);
        let mut document=String::new();
        archive.by_name("conversation.md").unwrap().read_to_string(&mut document).unwrap();
        assert!(document.contains("`````text"));
        assert!(document.contains(&file));
        Ok(())
    }).await
}

async fn credential(svc: &Fixture<'_>, kind: &str) -> Result<String> {
    let mut call = svc.command("createCredential");
    call.body = json!({"source":"env","kind":kind,"label":"Unresolved test token",
        "env_var":"ZEEKAGENT_TEST_SYNTHETIC_GIST_MISSING_34881","write_scope":{"scope":"user"}});
    let key = RequestKey::new("POST", "credential", kind, &call)?;
    let result = providers::dispatch(svc.store, call, Some(key)).await?;
    Ok(result.body["id"].as_str().unwrap().into())
}

#[tokio::test]
async fn a_reviewed_secret_publication_cannot_be_changed_or_submitted_twice() {
    setup(async |svc| {
        let row = svc.start("Private note", None, false).await?;
        let preview = svc
            .post(
                action(
                    svc,
                    &row,
                    "previewShare",
                    json!({"options":{"format":"markdown"},"visibility":"secret"}),
                ),
                "prepare",
            )
            .await?
            .body;
        let wrong = credential(svc, "provider_api_key").await?;
        let right = credential(svc, "github_token").await?;
        let command = |visibility: &str, id: &str| {
            action(
                svc,
                &row,
                "createShare",
                json!({
                    "preview_id":preview["id"],"content_digest":preview["content_digest"],
                    "visibility":visibility,"credential_ref":id
                }),
            )
        };
        assert_eq!(
            svc.post(command("public", &right), "public")
                .await
                .unwrap_err()
                .status,
            409
        );
        assert_eq!(
            svc.post(command("secret", &wrong), "wrongPurpose")
                .await
                .unwrap_err()
                .status,
            403
        );
        let accepted = svc.post(command("secret", &right), "reviewed").await?.body;
        assert_eq!(
            accepted,
            svc.post(command("secret", &right), "reviewedAgain")
                .await?
                .body
        );
        let lease = svc
            .write(|db, req| Ok(execution::claim_job(db, req, "publication", &["share"])?.unwrap()))
            .await?;
        assert_eq!(lease.job_id, accepted["job_id"]);
        assert_eq!(lease.recovery_policy, "reconcile");
        assert_eq!(lease.payload["preview"], preview);
        // No network request is made in this test.
        Ok(())
    })
    .await
}
