use super::*;
use zeekagent_models::{Content, Message, ToolCall};

fn request(name: &str, args: Value, record: Value) -> ModelRequest {
    ModelRequest::chat(vec![
        Message::user("Inspect the attached artifact."),
        Message::Assistant {
            text: String::new(),
            calls: vec![ToolCall {
                call_id: "check".into(),
                name: name.into(),
                arguments: args.as_object().unwrap().clone(),
            }],
        },
        Message::Tool {
            call_id: "check".into(),
            content: vec![Content::Text(record.to_string())],
            failed: false,
        },
    ])
}

fn artifact(meta: &Value, name: &str) -> ModelRequest {
    request(
        name,
        json!({"artifact_id":meta["id"]}),
        json!({
            "artifact_id":meta["id"],"digest":meta["digest"],"media_type":meta["media_type"],
            "offset":0,"byte_length":meta["byte_length"],"encoding":"image_reference"
        }),
    )
}

#[tokio::test]
async fn an_explicit_image_page_counts_only_its_actual_wire_bytes() {
    let session = Session::create(true, "openai_responses").await.unwrap();
    let id = &session.artifact["id"];
    let mut page = request(
        "read_artifact",
        json!({"artifact_id":id,"offset":2,"max_bytes":3}),
        json!({
            "artifact_id":id,"digest":session.artifact["digest"],"offset":2,
            "byte_length":IMAGE.len(),"next_offset":5,"encoding":"image_reference"
        }),
    );
    page.messages[0] = Message::User(vec![Content::Image {
        media_type: "image/png".into(),
        bytes: vec![0; artifacts::UPLOAD_LIMIT / 4 * 3 - 3],
        detail: Default::default(),
    }]);
    let (projected, _) = run::project_tool_images(
        &session.store,
        &session.lease,
        &session.invocation,
        &page,
        None,
        None,
    )
    .await
    .unwrap();
    let Message::Tool { content, .. } = &projected.messages[2] else {
        panic!()
    };
    assert!(matches!(&content[..],[Content::Text(t)] if t.contains("TkcN")));
    session.store.shutdown().await.unwrap();
}

async fn project(session: &Session, request: &ModelRequest) -> Result<Value> {
    let lease = session.lease.clone();
    let model = session
        .store
        .read(move |db| run::run_binding(db, &lease))
        .await?;
    let (projected, _) = run::project_tool_images(
        &session.store,
        &session.lease,
        &session.invocation,
        request,
        None,
        None,
    )
    .await?;
    Ok(payload::prepare(&model, &projected).unwrap().body().clone())
}

#[tokio::test]
async fn authorized_image_readback_is_complete_and_keeps_the_tool_id() {
    let session = Session::create(true, "openai_responses").await.unwrap();
    for name in ["read_artifact", "read"] {
        let original = artifact(&session.artifact, name);
        let body = project(&session, &original).await.unwrap();
        let item = &body["input"][2];
        assert_eq!(item["type"], "function_call_output");
        assert_eq!(item["call_id"], "check");
        let output = &item["output"];
        assert_eq!(output[1]["type"], "input_image");
        assert_eq!(output[1]["detail"], "high");
        assert_eq!(
            output[1]["image_url"],
            "data:image/png;base64,iVBORw0KGgppbWFnZQ=="
        );
        assert!(matches!(&original.messages[2],Message::Tool{content,..} if content.len()==1));
    }
    session.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn no_vision_or_no_remaining_context_keeps_a_reference_without_reencoding() {
    for (vision, estimate) in [(false, None), (true, Some(31999))] {
        let session = Session::create(vision, "openai_responses").await.unwrap();
        let original = artifact(&session.artifact, "read_artifact");
        let (result, _) = run::project_tool_images(
            &session.store,
            &session.lease,
            &session.invocation,
            &original,
            None,
            estimate,
        )
        .await
        .unwrap();
        assert!(matches!(&result.messages[2],Message::Tool{content,..}
            if matches!(&content[..],[Content::Text(s)] if s.contains("image_reference") && !s.contains("iVBOR"))));
        session.store.shutdown().await.unwrap();
    }
}

#[tokio::test]
async fn another_sessions_reference_and_an_unrequested_image_do_not_resolve() {
    let session = Session::create(true, "openai_responses").await.unwrap();
    let other = artifacts::upload(
        &session.store,
        json!({"filename":"other.png"}),
        "separate",
        IMAGE.to_vec(),
        "image/png".into(),
    )
    .await
    .unwrap();
    for original in [
        artifact(&other.body, "read_artifact"),
        artifact(&session.artifact, "read_file"),
        request(
            "run_browser",
            json!({}),
            json!({"process_id":"fake","operation_id":"fake",
            "artifacts":[session.artifact["id"]]}),
        ),
    ] {
        let wire = project(&session, &original).await.unwrap().to_string();
        assert!(!wire.contains("iVBOR"));
    }
    session.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_changed_digest_cannot_restore_a_different_picture() {
    let session = Session::create(true, "openai_responses").await.unwrap();
    let mut altered = session.artifact.clone();
    altered["digest"] = json!("sha256:changed");
    let wire = project(&session, &artifact(&altered, "read_artifact"))
        .await
        .unwrap();
    assert!(!wire.to_string().contains("iVBOR"));
    session.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn an_image_restricted_after_projection_cannot_enter_a_model_attempt() {
    let session = Session::create(true, "openai_responses").await.unwrap();
    let original = artifact(&session.artifact, "read_artifact");
    let (before, proof) = run::project_tool_images(
        &session.store,
        &session.lease,
        &session.invocation,
        &original,
        None,
        None,
    )
    .await
    .unwrap();
    assert!(matches!(&before.messages[2],Message::Tool{content,..} if content.len()==2));
    session.store.write(|db|{
        db.execute("UPDATE zeek_artifacts SET snapshot_json=json_set(snapshot_json,'$.origin.purpose','import')",[])?;
        Ok(())
    }).await.unwrap();
    let lease = session.lease.clone();
    let actor = session.invocation.clone();
    let mut req = Call::new("admit");
    req.epoch = session.store.epoch().into();
    let refused = session
        .store
        .write(move |db| {
            let call = run::prepare_run(db, &req, lease, &actor, "attempt")?;
            call.with_tool_images(db, proof).map(|_| ())
        })
        .await;
    assert_eq!(refused.unwrap_err().code, "dependency_conflict");
    let wire = project(&session, &original).await.unwrap();
    assert!(!wire.to_string().contains("iVBOR"));
    session.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn no_longer_available_bytes_are_never_taken_from_a_cached_projection() {
    let session = Session::create(true, "openai_responses").await.unwrap();
    let original = artifact(&session.artifact, "read_artifact");
    assert!(
        project(&session, &original)
            .await
            .unwrap()
            .to_string()
            .contains("iVBOR")
    );
    let hash = session.artifact["digest"]
        .as_str()
        .unwrap()
        .strip_prefix("sha256:")
        .unwrap();
    let root = session.store.directory().join("blobs");
    let file = root.join(hash);
    assert!(file.is_file());
    std::fs::write(file, b"changed").unwrap();
    assert!(
        !project(&session, &original)
            .await
            .unwrap()
            .to_string()
            .contains("iVBOR")
    );
    session.store.shutdown().await.unwrap();
}
