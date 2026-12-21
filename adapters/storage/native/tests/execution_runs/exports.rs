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
