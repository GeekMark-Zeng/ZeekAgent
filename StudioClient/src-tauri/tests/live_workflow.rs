mod support;
use serde_json::json;
use support::CoreFixture;

#[tokio::test]
#[ignore = "Starts an isolated installed CoreService"]
async fn workflow_conversion_version_debug_state_and_human_answer() {
    let core = CoreFixture::start().await;
    let empty = json!({"type":"object","properties":{},"additionalProperties":false});
    let decision = json!({"type":"object","properties":{"approved":{"type":"boolean"}},"required":["approved"],"additionalProperties":false});
    let document = json!({"schema_version":"zeek.workflow/1","id":"studio-review","version":"1.0.0","input_schema":empty,"output_schema":decision,"state_schema":{"type":"object","properties":{"count":{"type":"integer"}},"required":["count"],"additionalProperties":false},"initial_state":{"count":0},"entry":"route","nodes":{
        "route":{"type":"branch","input_schema":empty,"bindings":{},"rules":[{"when":{"==":[1,1]},"to":"approve"}],"default_to":"approve"},
        "approve":{"type":"approval","input_schema":empty,"output_schema":decision,"bindings":{},"prompt":"Approve this native integration?","decision_field":"approved","on_reject":"terminate"}
    },"edges":[{"from":"approve","to":"END"}],"output_bindings":{"approved":{"from":"/nodes/approve/output/approved"}},"display":{"name":"Studio review","studio":{"nodes":{"route":{"x":64,"y":90}}}}});
    let validation = core
        .call(
            "validateWorkflow",
            vec![],
            Some(json!({"source":{"format":"json","document":document}})),
            None,
        )
        .await;
    assert_eq!(validation["valid"], true);
    let yaml = core
        .call(
            "convertWorkflow",
            vec![],
            Some(json!({"source":"graph","target":"yaml","document":document})),
            None,
        )
        .await;
    let graph = core
        .call(
            "convertWorkflow",
            vec![],
            Some(json!({"source":"yaml","target":"graph","yaml":yaml["yaml"]})),
            None,
        )
        .await;
    assert_eq!(
        graph["document"]["initial_state"],
        document["initial_state"]
    );
    assert_eq!(graph["document"]["display"], document["display"]);
    let workflow=core.call("createWorkflow",vec![],Some(json!({"name":"Studio review","write_scope":{"scope":"user"},"document":document,"enabled":true})),None).await;
    let workflow_id = workflow["id"].as_str().unwrap().to_owned();
    let version = core
        .call(
            "createWorkflowVersion",
            vec![("workflow_id", workflow_id.clone())],
            Some(json!({"source":{"format":"json","document":document}})),
            workflow["version"].as_u64(),
        )
        .await;
    assert!(
        version["compiled_graph_digest"]
            .as_str()
            .unwrap()
            .starts_with("sha256:")
    );
    let session=core.call("createSession",vec![],Some(json!({"workspace_id":null,"execution_mode":"trusted_local","title":"Workflow verification"})),None).await;
    let accepted=core.call("runWorkflow",vec![("workflow_id",workflow_id)],Some(json!({"version_id":version["id"],"session_id":session["id"],"input":{},"debug":true})),None).await;
    let run_id = accepted["run_id"].as_str().unwrap();
    let mut run = core.settled_run(run_id).await;
    assert_eq!(run["status"], "paused");
    let state = core
        .call("getDebugState", vec![("run_id", run_id.into())], None, None)
        .await;
    assert!(
        state["editable_fields"]
            .as_array()
            .unwrap()
            .contains(&json!("count"))
    );
    let points = core
        .call(
            "getBreakpoints",
            vec![("run_id", run_id.into())],
            None,
            None,
        )
        .await;
    core.call(
        "setBreakpoints",
        vec![("run_id", run_id.into())],
        Some(json!({"breakpoints":[]})),
        points["version"].as_u64(),
    )
    .await;
    core.call("updateDebugState",vec![("run_id",run_id.into())],Some(json!({"expected_version":run["version"],"expected_generation":run["generation"],"checkpoint_ref":state["checkpoint_ref"],"mode":"update","values":{"count":2}})),run["version"].as_u64()).await;
    run = core.settled_run(run_id).await;
    let changed = core
        .call("getDebugState", vec![("run_id", run_id.into())], None, None)
        .await;
    assert_eq!(changed["values"]["state"]["count"], 2);
    let stepping=core.call("stepWorkflow",vec![("run_id",run_id.into())],Some(json!({"expected_version":run["version"],"expected_generation":run["generation"],"checkpoint_ref":changed["checkpoint_ref"]})),run["version"].as_u64()).await;
    run = core
        .settled_after(run_id, stepping["version"].as_u64().unwrap())
        .await;
    assert_eq!(run["status"], "paused");
    let after = core
        .call("getDebugState", vec![("run_id", run_id.into())], None, None)
        .await;
    assert!(
        after["superstep"].as_i64().unwrap() > changed["superstep"].as_i64().unwrap(),
        "before={changed}, after={after}, run={run}"
    );
    let resuming=core.call("resumeRun",vec![("run_id",run_id.into())],Some(json!({"expected_version":run["version"],"expected_generation":run["generation"],"checkpoint_ref":run["checkpoint_ref"],"action":"continue"})),run["version"].as_u64()).await;
    run = core
        .settled_after(run_id, resuming["version"].as_u64().unwrap())
        .await;
    assert_eq!(run["status"], "waiting_input");
    let questions = core
        .call(
            "listRunQuestions",
            vec![("run_id", run_id.into())],
            None,
            None,
        )
        .await;
    let question = questions["items"]
        .as_array()
        .unwrap()
        .iter()
        .find(|item| item["status"] == "pending")
        .unwrap();
    core.call("submitRunInput",vec![("run_id",run_id.into())],Some(json!({"kind":"answer","question_id":question["id"],"expected_generation":run["generation"],"input":{"content_blocks":[{"type":"text","text":"{\"approved\":true}"}],"attachments":[],"mentioned_agents":[]}})),run["version"].as_u64()).await;
    run = tokio::time::timeout(std::time::Duration::from_secs(30), async {
        loop {
            let current = core
                .call("getRun", vec![("run_id", run_id.into())], None, None)
                .await;
            if ["succeeded", "failed", "recovery_required"]
                .contains(&current["status"].as_str().unwrap_or(""))
            {
                break current;
            }
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
        }
    })
    .await
    .expect("Answered workflow completes");
    assert_eq!(run["status"], "succeeded");
}
