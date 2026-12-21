//! A real managed lease, an approved MCP server, and a later restriction
//! on just the assignment. The session permission itself stays unchanged.
use super::*;
use std::{sync::Arc, time::Duration};
use tokio::sync::watch;
use zeekagent_storage::{hyper, inference};
const TEXT: &str = "Implement the ping check in Compass.";
async fn plan(listener: TcpListener) {
    let (mut stream, request) = incoming(&listener).await;
    let raw = request["messages"].as_array().unwrap().last().unwrap()["content"]
        .as_str()
        .unwrap();
    let context: Value = serde_json::from_str(raw).unwrap();
    assert_eq!(context["message"], TEXT);
    assert_eq!(context["workspaces"][0]["name"], "Compass");
    let answer = json!({"summary":"Ping","proposals":[{"outcome":"Implement ping",
        "workspace_reference":"Compass"}],"dependencies":[],"source_assignments":[
        {"quote":TEXT,"owner_index":0,"participant_indices":[0]}]});
    let body=json!({"id":"reply","choices":[{"finish_reason":"stop","message":{"role":"assistant",
        "content":answer.to_string()}}],"usage":{"prompt_tokens":16,"completion_tokens":42,"total_tokens":58}}).to_string();
    let reply = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    stream.write_all(reply.as_bytes()).await.unwrap();
}
async fn managed(store: &Arc<Store>, root: &Path) -> Result<String> {
    workspace(store, &root.join("Compass")).await?;
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    provider(
        store,
        &format!("http://{}/v1", listener.local_addr().unwrap()),
    )
    .await?;
    let mut setup = rpc(store, "updateHyperAgent");
    setup.version = Some(1);
    setup.body = json!({"database_epoch":store.epoch(),"enabled":true,"dispatch_enabled":true,
        "coordinator_model_ref":"fixture/test"});
    let mut req = rpc(store, "createHyperObjective");
    req.body = json!({"database_epoch":store.epoch(),"text":TEXT,
        "execution_settings":{"permission_level":"workspace_full","model_ref":"fixture/test"}});
    let job = store
        .write(move |db| {
            let limits = json!({"concurrent_runs":5});
            hyper::handle(db, &setup, &limits)?;
            hyper::handle(db, &req, &limits)?;
            execution::claim_job(db, &req, "coordinator", inference::COORDINATION_JOBS)?
                .ok_or_else(zeekagent_storage::Error::missing)
        })
        .await?;
    let responder = tokio::spawn(plan(listener));
    let result = inference::coordinate(store.clone(), job, Cancellation::new()).await?;
    assert_eq!(result["status"], "succeeded", "{result}");
    responder.await.unwrap();
    let (stop, shutdown) = watch::channel(false);
    let mut updates = store.subscribe();
    let dispatch = tokio::spawn(hyper::drive(store.clone(), shutdown));
    let sid = loop {
        let (state, session, meta) = store
            .read(|db| {
                Ok(db.query_row(
                    "SELECT state,session_id,detail_json FROM zeek_hyper_work_items",
                    [],
                    |r| {
                        Ok((
                            r.get::<_, String>(0)?,
                            r.get::<_, Option<String>>(1)?,
                            r.get::<_, String>(2)?,
                        ))
                    },
                )?)
            })
            .await?;
        if let Some(id) = session {
            break id;
        }
        assert_eq!(state, "ready", "{meta}");
        updates.changed().await?;
    };
    stop.send(true).unwrap();
    dispatch.await.unwrap()?;
    finish_capture(store, sid).await
}

#[tokio::test]
async fn running_assignment_downgrade_removes_the_offered_and_prepared_mcp_tool() {
    let temp = tempfile::tempdir().unwrap();
    let store = Arc::new(Store::open(temp.path().join("profile")).await.unwrap());
    configuration::startup(&store).await.unwrap();
    let sid = tokio::time::timeout(Duration::from_secs(8), managed(&store, temp.path()))
        .await
        .unwrap()
        .unwrap();
    let (name, _, respond) = enable_ping(&store, &sid, &[]).await.unwrap();
    respond.await.unwrap();
    let lease = claimed(&store).await.unwrap();
    let mut edit = rpc(&store, "updateHyperTaskExecutionSettings");
    let task = lease.configuration["execution_limit"]["work_item_id"]
        .as_str()
        .unwrap();
    edit.path.insert("task_id".into(), task.into());
    edit.version = Some(1);
    edit.body = json!({"database_epoch":store.epoch(),"control_epoch":1,"objective_control_epoch":1,
        "expected_run_id":lease.run_id,"permission_level":"workspace_readonly"});
    store
        .write(move |db| {
            let offered = || -> Result<bool> {
                let extensions = configuration::mcp_extensions(db, &lease)?;
                let surface = zeekagent_tools::Surface::new(
                    zeekagent_tools::Mode::Standard,
                    Default::default(),
                    Default::default(),
                )
                .with_extensions(&extensions, &[name.clone()].into());
                Ok(surface.offered().iter().any(|tool| tool.name == name))
            };
            assert!(offered()?);
            let initial = configuration::prepare_mcp(db, &lease, &name, &json!({}))?;
            let response = hyper::handle(db, &edit, &json!({"concurrent_runs":5}))?;
            assert_eq!(response.body["permission_effect"], "next_tool");
            assert_eq!(
                db.query_row(
                    "SELECT permission_level FROM zeek_sessions WHERE id=?",
                    [&sid],
                    |r| r.get::<_, String>(0)
                )?,
                "workspace_full"
            );
            assert!(!offered()?);
            assert!(configuration::prepare_mcp(db, &lease, &name, &initial.arguments).is_err());
            Ok(())
        })
        .await
        .unwrap();
    Arc::into_inner(store).unwrap().shutdown().await.unwrap();
}
