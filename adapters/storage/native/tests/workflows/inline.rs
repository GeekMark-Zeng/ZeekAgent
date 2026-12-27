//! A real run carrying a normal parent cursor. No remote exchange is needed.
use super::*;
use zeekagent_storage::delegations;

async fn inline(
    mode: &str,
    permission: &str,
    check: impl AsyncFnOnce(&Arc<Store>, Arc<execution::Lease>, String, Value) -> Result<()>,
) {
    let root = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(root.path().join("profile")).await.unwrap());
    draft::configure(&store, "http://127.0.0.1:1/v1".into())
        .await
        .unwrap();
    let template = create(&store, true).await.unwrap();
    let mut start = call(&store, "createSessionFromMessage");
    start.body = json!({"workspace_id":null,"permission_level":permission,"execution_mode":"trusted_local",
        "harness_mode":mode,"model_ref":"fixture/draft","input":{"content_blocks":[{"type":"text","text":"Run approval."}]}});
    let key = RequestKey::new("POST", "session", "create", &start).unwrap();
    store
        .mutate(start, key, conversations::prepare, conversations::handle)
        .await
        .unwrap();
    let req = call(&store, "claim");
    let (lease, actor) = store
        .write(move |db| {
            let lease = execution::claim(db, &req, "worker", execution::Limits::new(1))?.unwrap();
            let row = execution::begin_invocation(
                db,
                &req,
                &lease,
                &execution::InvocationSpec::main("main", "fixture/draft"),
            )?;
            execution::save_checkpoint(
                db,
                &req,
                &lease,
                json!({"format":"zeekagent.runtime.v1","cursor":"main"}),
            )?;
            Ok((
                Arc::new(lease),
                row.snapshot["id"].as_str().unwrap().to_owned(),
            ))
        })
        .await
        .unwrap();
    let args = json!({"workflow_id":template["id"],"input":{"topic":"approval topic"}});
    let result = check(&store, lease, actor, args).await;
    Arc::into_inner(store).unwrap().shutdown().await.unwrap();
    result.unwrap();
}

async fn begin(
    store: &Store,
    lease: &Arc<execution::Lease>,
    actor: &str,
    args: &Value,
) -> Result<Option<Value>> {
    let parent = actor.to_owned();
    let (owner, input) = (lease.clone(), args.clone());
    let req = call(store, "run_workflow");
    store
        .write(move |db| workflows::begin_tool(db, &req, &owner, &parent, "command/1", &input))
        .await
}

async fn advance(store: &Store, lease: &Arc<execution::Lease>) -> Result<workflows::Progress> {
    let owner = lease.clone();
    let req = call(store, "advance");
    store
        .write(move |db| workflows::advance(db, &req, &owner))
        .await
}

#[tokio::test]
async fn inline_workflow_suspends_and_preserves_the_parent_cursor_through_receipted_output() {
    resume_approval("standard").await
}

#[tokio::test]
async fn an_inline_approval_returns_to_the_same_single_developer_without_starting_an_agent() {
    resume_approval("sim").await
}

async fn resume_approval(mode: &'static str) {
    inline(mode, "workspace_full", async |store, lease, actor, args| {
        assert!(begin(store, &lease, &actor, &args).await?.is_none());
        assert!(matches!(
            advance(store, &lease).await?,
            workflows::Progress::Suspended
        ));
        let bad = answer(store, &lease.run_id, json!({"approved":1,"text":"no"})).await;
        assert_eq!(bad.unwrap_err().status, 422);
        answer(
            store,
            &lease.run_id,
            json!({"approved":true,"text":"decision"}),
        )
        .await?;
        let req = call(store, "claim");
        let next = store
            .write(move |db| execution::claim(db, &req, "resumed", execution::Limits::new(1)))
            .await?
            .unwrap();
        assert_eq!(next.run_id, lease.run_id);
        let next = Arc::new(next);
        assert!(begin(store, &next, &actor, &args).await?.is_none());
        assert!(matches!(
            advance(store, &next).await?,
            workflows::Progress::Continue
        ));
        assert!(matches!(
            advance(store, &next).await?,
            workflows::Progress::Finished
        ));
        let result = workflows::finish_tool(store, next.clone()).await?.unwrap();
        assert_eq!(result["status"], "succeeded");
        let id = result["artifact_ids"][0].as_str().unwrap();
        let (_, body) = delegations::read_artifact(store, &next, &actor, id).await?;
        assert_eq!(
            serde_json::from_slice::<Value>(&body)?,
            json!({"text":"decision"})
        );
        assert_eq!(begin(store, &next, &actor, &args).await?, Some(result));
        let original = next.clone();
        let req = call(store, "recoverParent");
        store
            .write(move |db| {
                let main = execution::InvocationSpec::main("main", "fixture/draft");
                let saved = execution::begin_invocation(db, &req, &original, &main)?;
                assert!(!saved.created);
                assert_eq!(saved.snapshot["id"], actor);
                if mode == "sim" {
                    let other = execution::InvocationSpec::main("second", "fixture/draft");
                    assert!(
                        matches!(execution::begin_invocation(db, &req, &original, &other),
                        Err(e) if e.status == 403)
                    );
                }
                Ok(())
            })
            .await?;
        let owner = next.clone();
        let checkpoint = store
            .read(move |db| execution::checkpoint(db, &owner))
            .await?
            .unwrap();
        assert_eq!(checkpoint["state"]["cursor"], "main");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_non_agent_label_does_not_authorize_an_unregistered_workflow_step() {
    inline(
        "sim",
        "workspace_full",
        async |store, lease, actor, args| {
            begin(store, &lease, &actor, &args).await?;
            let req = call(store, "forgedNode");
            store
                .write(move |db| {
                    let spec = execution::InvocationSpec {
                        kind: "workflow".into(),
                        execution_key: "unrelated-node".into(),
                        model_ref: None,
                        agent_ref: None,
                        task_id: None,
                        parent_id: None,
                        title: Some("approval".into()),
                    };
                    assert!(
                        matches!(execution::begin_invocation(db, &req, &lease, &spec),
                Err(e) if e.status == 403)
                    );
                    Ok(())
                })
                .await
        },
    )
    .await
}

#[tokio::test]
async fn workflow_resume_cannot_hide_an_unsettled_independent_actor() {
    inline(
        "standard",
        "workspace_full",
        async |store, lease, actor, args| {
            begin(store, &lease, &actor, &args).await?;
            let req = call(store, "child");
            let original = lease.clone();
            store
                .write(move |db| {
                    let mut child = execution::InvocationSpec::main("sibling", "fixture/draft");
                    child.parent_id = Some(actor);
                    child.kind = "command_check".into();
                    execution::begin_invocation(db, &req, &original, &child)?;
                    Ok(())
                })
                .await?;
            assert!(matches!(
                advance(store, &lease).await?,
                workflows::Progress::Suspended
            ));
            answer(
                store,
                &lease.run_id,
                json!({"approved":true,"text":"decision"}),
            )
            .await?;
            let req = call(store, "claim");
            let next = store
                .write(move |db| execution::claim(db, &req, "resumed", execution::Limits::new(1)))
                .await;
            assert!(matches!(next, Err(_) | Ok(None)));
            Ok(())
        },
    )
    .await
}

#[tokio::test]
async fn workflow_tool_rejects_a_different_workflow_payload_during_suspension() {
    inline(
        "standard",
        "workspace_full",
        async |store, lease, actor, args| {
            begin(store, &lease, &actor, &args).await?;
            let mut changed = args.clone();
            changed["input"]["topic"] = json!("a different topic");
            assert_eq!(
                begin(store, &lease, &actor, &changed)
                    .await
                    .unwrap_err()
                    .status,
                409
            );
            Ok(())
        },
    )
    .await
}

#[tokio::test]
async fn inline_workflow_cannot_restore_a_tampered_control_or_publish_an_answer() {
    inline("standard","workspace_full",async|store,lease,actor,args|{
        begin(store,&lease,&actor,&args).await?;
        advance(store,&lease).await?;
        store.write(|db|{
            db.execute("UPDATE zeek_workflow_runs SET control_json=json_set(control_json,'$.step',123)",[])?;
            Ok(())
        }).await?;
        assert!(answer(store,&lease.run_id,json!({"approved":true,"text":"decision"})).await.is_err());
        Ok(())
    }).await
}

#[tokio::test]
async fn readonly_parents_cannot_start_workflow_tools() {
    inline(
        "standard",
        "workspace_readonly",
        async |store, lease, actor, args| {
            assert!(
                lease.configuration["workflow_tools"]
                    .as_array()
                    .unwrap()
                    .is_empty()
            );
            assert_eq!(
                begin(store, &lease, &actor, &args)
                    .await
                    .unwrap_err()
                    .status,
                403
            );
            Ok(())
        },
    )
    .await
}

#[tokio::test]
async fn single_agent_can_use_an_approval_but_never_a_workflow_added_after_admission() {
    inline(
        "sim",
        "workspace_full",
        async |store, lease, actor, args| {
            let changed = json!({"workflow_id":"later","input":{"topic":"review"}});
            assert_eq!(
                begin(store, &lease, &actor, &changed)
                    .await
                    .unwrap_err()
                    .status,
                403
            );
            begin(store, &lease, &actor, &args).await?;
            assert!(matches!(
                advance(store, &lease).await?,
                workflows::Progress::Suspended
            ));
            Ok(())
        },
    )
    .await
}
