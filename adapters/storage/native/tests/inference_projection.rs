//! Projection tests cross real admission, immutable artifact storage and provider wire conversion.
use serde_json::{Value, json};
use std::sync::Arc;
use zeekagent_context::{State, Window};
use zeekagent_models::{ModelRequest, payload};
use zeekagent_storage::{
    Call, RequestKey, Result, Store, artifacts, conversations,
    execution::{self, InvocationSpec, Lease, Limits},
    inference::{context, run},
    providers,
};

const IMAGE: &[u8] = b"\x89PNG\r\n\x1a\nimage";
#[path = "inference_projection/tool_images.rs"]
mod tool_images;
struct Session {
    store: Store,
    lease: Arc<Lease>,
    invocation: String,
    artifact: Value,
    _dir: tempfile::TempDir,
}
impl Session {
    async fn create(vision: bool, protocol: &str) -> Result<Self> {
        Self::with_attachment(vision, protocol, true).await
    }

    async fn with_attachment(vision: bool, protocol: &str, image: bool) -> Result<Self> {
        let dir = tempfile::tempdir().unwrap();
        let store = Store::open(dir.path().join("profile")).await?;
        let mut provider = Call::new("createProvider");
        provider.epoch = store.epoch().into();
        provider.body = json!({
            "write_scope":{"scope":"user"},"enabled":true,
            "definition":{"name":"fixture","protocol":protocol,"base_url":"http://127.0.0.1:9999/v1",
                "model_profiles":[{"name":"model","vision":vision,"tool_calling":true,
                "structured_output":false,"context_window_tokens":32000,"max_output_tokens":4096}]}
        });
        store
            .write(move |db| providers::handle(db, &provider))
            .await?;
        let artifact = artifacts::upload(
            &store,
            json!({"filename":"image.png"}),
            "upload",
            IMAGE.to_vec(),
            "image/png".into(),
        )
        .await?
        .body;
        let mut start = Call::new("createSessionFromMessage");
        start.body = json!({
            "execution_mode":"trusted_local","permission_level":"workspace_readonly",
            "workspace_id":null, "model_ref":"fixture/model",
            "input":{"content_blocks":[{"type":"text","text":"Describe it."},
                {"type":"image","artifact_id":artifact["id"],"detail":"high"}]}
        });
        if !image {
            start.body["input"]["content_blocks"]
                .as_array_mut()
                .unwrap()
                .truncate(1);
        }
        let key = RequestKey::new("POST", "/sessions", "request", &start)?;
        store
            .mutate(start, key, conversations::prepare, conversations::handle)
            .await?;
        let mut req = Call::new("claim");
        req.epoch = store.epoch().into();
        let (lease, invocation) = store
            .write(move |db| {
                let lease = execution::claim(db, &req, "worker", Limits::new(2))?.unwrap();
                let row = execution::begin_invocation(
                    db,
                    &req,
                    &lease,
                    &InvocationSpec::main("main", "fixture/model"),
                )?;
                Ok((
                    Arc::new(lease),
                    row.snapshot["id"].as_str().unwrap().to_owned(),
                ))
            })
            .await?;
        Ok(Session {
            store,
            lease,
            invocation,
            artifact,
            _dir: dir,
        })
    }

    async fn advance(
        &self,
        previous: Option<context::WorkingView>,
    ) -> Result<context::WorkingView> {
        context::advance(
            &self.store,
            self.lease.clone(),
            &self.invocation,
            State::default(),
            previous,
        )
        .await
    }

    async fn project(&self) -> Result<Value> {
        let history = context::working_view(
            &self.store,
            self.lease.clone(),
            &self.invocation,
            State::default(),
        )
        .await?;
        let lease = self.lease.clone();
        let binding = self
            .store
            .read(move |db| run::run_binding(db, &lease))
            .await?;
        let window = Window::for_model(binding.model().unwrap(), 0, true).unwrap();
        let projected = history.view.project(window).unwrap();
        let body = payload::prepare(&binding, &ModelRequest::chat(projected.messages)).unwrap();
        Ok(body.body().clone())
    }
}

#[tokio::test]
async fn advancing_appends_only_new_visible_history_and_agrees_with_a_cold_projection() {
    let f = Session::with_attachment(false, "openai_chat", false)
        .await
        .unwrap();
    let initial = f.advance(None).await.unwrap();
    let mut req = Call::new("followup");
    req.epoch = f.store.epoch().into();
    let owner = f.lease.clone();
    f.store
        .write(move |db| {
            conversations::append_message(
                db,
                &req,
                conversations::NewMessage {
                    session_id: &owner.session_id,
                    turn_id: Some(&owner.turn_id),
                    invocation_id: None,
                    attempt_id: None,
                    role: "user",
                    agent_name: None,
                    status: "completed",
                    blocks: vec![json!({"type":"text","text":"Updated scope."})],
                    source_ids: vec![],
                },
            )
        })
        .await
        .unwrap();
    let warm = f.advance(initial.into_cache()).await.unwrap();
    let cold = f.advance(None).await.unwrap();
    assert_eq!(warm.reused_groups, 1);
    assert_eq!(warm.input, ["Describe it.", "Updated scope."]);
    assert_eq!(warm.input, cold.input);
    assert_eq!(warm.view.revision().unwrap(), cold.view.revision().unwrap());
    f.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_changed_permission_revision_invalidates_the_cached_view() {
    let f = Session::with_attachment(false, "openai_chat", false)
        .await
        .unwrap();
    let initial = f.advance(None).await.unwrap().into_cache();
    let owner = f.lease.clone();
    f.store
        .write(move |db| {
            db.execute(
                "UPDATE zeek_sessions SET permission_revision=permission_revision+1 WHERE id=?",
                [&owner.session_id],
            )?;
            Ok::<_, zeekagent_storage::Error>(())
        })
        .await
        .unwrap();
    let next = f.advance(initial).await.unwrap();
    assert_eq!(next.reused_groups, 0);
    f.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_corrupt_source_cannot_hide_behind_an_unchanged_cached_version() {
    let f = Session::with_attachment(false, "openai_chat", false)
        .await
        .unwrap();
    let initial = f.advance(None).await.unwrap().into_cache();
    assert!(initial.is_some());
    f.store.write(move|db|{
        db.execute("UPDATE zeek_message_versions SET snapshot_json=json_set(snapshot_json,'$.content_blocks[0].text','other')",[])?;
        Ok::<_,zeekagent_storage::Error>(())
    }).await.unwrap();
    assert!(f.advance(initial).await.is_err());
    f.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn media_views_never_cache_past_an_authority_check() {
    let f = Session::create(true, "openai_chat").await.unwrap();
    assert!(f.advance(None).await.unwrap().into_cache().is_none());
    f.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn user_image_is_sent_with_its_exact_bytes_and_selected_detail() {
    let fixture = Session::create(true, "openai_chat").await.unwrap();
    let request = fixture.project().await.unwrap();
    let part = &request["messages"][0]["content"][1];
    assert_eq!(part["type"], "image_url");
    assert_eq!(
        part["image_url"]["url"],
        "data:image/png;base64,iVBORw0KGgppbWFnZQ=="
    );
    assert_eq!(part["image_url"]["detail"], "high");
    fixture.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn responses_detail_is_next_to_the_image_url() {
    let fixture = Session::create(true, "openai_responses").await.unwrap();
    let body = fixture.project().await.unwrap();
    let image = &body["input"][0]["content"][1];
    assert_eq!(image["type"], "input_image");
    assert_eq!(image["detail"], "high");
    assert_eq!(
        image["image_url"],
        "data:image/png;base64,iVBORw0KGgppbWFnZQ=="
    );
    fixture.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_retained_fork_uses_its_pinned_turn_after_the_parent_is_purged() {
    let fixture = Session::create(true, "openai_chat").await.unwrap();
    let child = fixture.lease.session_id.clone();
    let mut req = Call::new("fork");
    req.epoch = fixture.store.epoch().into();
    fixture.store.write(move|db|{
        db.execute("INSERT INTO zeek_sessions(id,version,created_at,updated_at,title,permission_level,execution_mode)
            VALUES('source',1,?1,?1,'old','workspace_readonly','trusted_local')",[&req.now])?;
        db.execute("UPDATE zeek_sessions SET parent_session_id='source' WHERE id=?",[&child])?;
        db.execute("UPDATE zeek_session_messages SET ordinal=3 WHERE session_id=?",[&child])?;
        for (ordinal,role,text) in [(1,"user","Retained question."),(2,"assistant","Retained answer.")]{
            let source=conversations::append_message(db,&req,conversations::NewMessage{
                session_id:"source",turn_id:None,invocation_id:None,attempt_id:None,role,agent_name:None,
                status:"completed",blocks:vec![json!({"type":"text","text":text})],source_ids:vec![]})?;
            let id=source["id"].as_str().unwrap();
            db.execute("UPDATE zeek_message_versions SET snapshot_json=json_set(snapshot_json,'$.turn_id','retired')
                WHERE message_id=?",[id])?;
            db.execute("INSERT INTO zeek_session_messages(session_id,ordinal,message_id,inherited_from,frozen_version,
                context_epoch) VALUES(?1,?2,?3,'source',1,0)",zeekagent_storage::rusqlite::params![child,ordinal,id])?;
            db.execute("UPDATE zeek_messages SET version=2,content_json='[]' WHERE id=?",[id])?;
        }
        db.execute("DELETE FROM zeek_session_messages WHERE session_id='source'",[])?;
        db.execute("UPDATE zeek_sessions SET deleted_at=?1,purged_at=?1 WHERE id='source'",[req.now])?;
        Ok(())
    }).await.unwrap();
    let projected = fixture.project().await.unwrap();
    assert!(
        projected["messages"][0]
            .to_string()
            .contains("Retained question.")
    );
    assert!(
        projected["messages"][1]
            .to_string()
            .contains("Retained answer.")
    );
    assert!(
        projected["messages"][2]
            .to_string()
            .contains("Describe it.")
    );
    fixture.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_changed_attachment_scope_cannot_be_replayed_from_message_history() {
    let fixture = Session::create(true, "openai_chat").await.unwrap();
    fixture.store.write(|db|{
        db.execute("UPDATE zeek_artifacts SET snapshot_json=json_set(snapshot_json,'$.origin.purpose','import')",[])?;
        Ok(())
    }).await.unwrap();
    assert_eq!(
        fixture.project().await.unwrap_err().code,
        "dependency_conflict"
    );
    fixture.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_legacy_attachment_is_only_projected_by_its_original_turn() {
    let fixture = Session::create(true, "openai_chat").await.unwrap();
    let file = artifacts::upload(
        &fixture.store,
        json!({"filename":"note.txt","session_id":fixture.lease.session_id}),
        "note",
        b"Do not read the file until requested.".to_vec(),
        "text/plain".into(),
    )
    .await
    .unwrap();
    let turn = fixture.lease.turn_id.clone();
    let attached = json!([fixture.artifact["id"], file.body["id"]]).to_string();
    fixture.store.write(move|db|{
        db.execute("UPDATE zeek_turns SET input_json=json_set(input_json,'$.attachments',json(?)) WHERE id=?",
            [attached,turn])?;
        Ok(())
    }).await.unwrap();
    let body = fixture.project().await.unwrap();
    let items = body["messages"][0]["content"].as_array().unwrap();
    assert_eq!(items.len(), 3);
    let metadata: Value = serde_json::from_str(items[2]["text"].as_str().unwrap()).unwrap();
    assert_eq!(metadata["id"], file.body["id"]);
    assert_eq!(metadata["name"], "note.txt");
    assert!(!body.to_string().contains("Do not read"));
    fixture.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn a_user_answer_cannot_split_an_issued_tool_batch() {
    let fixture = Session::create(true, "openai_chat").await.unwrap();
    let lease = fixture.lease.clone();
    let inv = fixture.invocation.clone();
    let mut req = Call::new("context");
    req.epoch = fixture.store.epoch().into();
    fixture.store.write(move|db|{
        let attempt=execution::begin_attempt(db,&req,&lease,
            &execution::AttemptSpec::model(&inv,"turn","fixture/model"))?;
        for (role,block) in [
            ("assistant",json!({"type":"tool_call","tool_call_id":"ask-1","tool_name":"ask_user","text":"{}"})),
            ("user",json!({"type":"text","text":"Yes.","data":{"question_id":"q"}})),
            ("tool",json!({"type":"tool_result","tool_call_id":"ask-1","tool_name":"ask_user","text":"Answered."})),
        ]{
            conversations::append_message(db,&req,conversations::NewMessage{
                session_id:&lease.session_id, turn_id:Some(&lease.turn_id),
                invocation_id:(role!="user").then_some(&inv), attempt_id:attempt.snapshot["id"].as_str(),
                role,agent_name:None,status:"completed",blocks:vec![block],source_ids:vec![]
            })?;
        }
        Ok(())
    }).await.unwrap();
    let request = fixture.project().await.unwrap();
    let messages = request["messages"].as_array().unwrap();
    assert_eq!(
        messages
            .iter()
            .map(|m| m["role"].as_str().unwrap())
            .collect::<Vec<_>>(),
        ["user", "assistant", "tool", "user"]
    );
    assert_eq!(messages[3]["content"], "Yes.");
    fixture.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn an_image_never_silently_becomes_text_for_a_text_only_model() {
    let fixture = Session::create(false, "openai_chat").await.unwrap();
    assert_eq!(
        fixture.project().await.unwrap_err().code,
        "model_capability_unsupported"
    );
    fixture.store.shutdown().await.unwrap();
}

#[tokio::test]
async fn replacement_bytes_at_an_existing_artifact_path_are_rejected() {
    let fixture = Session::create(true, "openai_chat").await.unwrap();
    let name = fixture.artifact["digest"]
        .as_str()
        .unwrap()
        .strip_prefix("sha256:")
        .unwrap();
    std::fs::write(
        fixture.store.directory().join("blobs").join(name),
        b"\x89PNG\r\n\x1a\nwrong",
    )
    .unwrap();
    assert!(fixture.project().await.is_err());
    fixture.store.shutdown().await.unwrap();
}
