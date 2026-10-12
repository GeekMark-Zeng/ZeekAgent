mod support;
use serde_json::json;
use std::{
    sync::{Arc, Mutex},
    time::Duration,
};
use studio_client::transport::{BridgeEvent, Subscription};
use support::{CoreFixture, request};
use tokio_util::sync::CancellationToken;

#[tokio::test]
#[ignore = "Starts an isolated CoreService and a local model protocol fixture"]
async fn a_completed_conversation_accepts_and_streams_a_second_turn() {
    let mut core = CoreFixture::start().await;
    let session = core
        .start_session(serde_json::Value::Null, "First message")
        .await;
    let id = session["id"].as_str().unwrap();
    let first = core
        .call("listTurns", vec![("session_id", id.into())], None, None)
        .await;
    assert_eq!(first["items"].as_array().unwrap().len(), 1);
    assert_eq!(first["items"][0]["status"], "completed");
    let accepted = core.client.request(&request(
        "createTurn", vec![("session_id", id.into())],
        Some(json!({
            "input": {"content_blocks": [{"type": "text", "text": "Second message"}], "attachments": [], "mentioned_agents": []},
            "mode": session["mode"], "model_ref": session["model_ref"], "busy_action": "reject", "development_action": "new"
        })), None,
    ), &CancellationToken::new()).await.unwrap();
    assert_eq!(accepted.status, 202);
    let run_id = accepted.data["run_id"].as_str().unwrap().to_owned();
    assert_ne!(accepted.data["turn_id"], first["items"][0]["id"]);
    let events = Arc::new(Mutex::new(Vec::new()));
    let observed = events.clone();
    let cancel = CancellationToken::new();
    let stop = cancel.clone();
    tokio::time::timeout(
        Duration::from_secs(45),
        core.client.subscribe(
            Subscription {
                subscription_id: "followup".into(),
                run_id: Some(run_id.clone()),
                session_id: None,
                after: None,
                exclude_deltas: false,
            },
            cancel,
            Arc::new(move |event| {
                if let BridgeEvent::StreamEvent { event, .. } = event {
                    if event["type"] == "run.finished" {
                        stop.cancel();
                    }
                    observed.lock().unwrap().push(event);
                }
                true
            }),
        ),
    )
    .await
    .expect("The follow-up should complete");
    {
        let captured = events.lock().unwrap();
        assert!(
            captured
                .iter()
                .filter(|event| event["type"] == "message.delta")
                .count()
                >= 2
        );
        let finished = captured
            .iter()
            .find(|event| event["type"] == "run.finished")
            .unwrap();
        assert_eq!(finished["payload"]["status"], "succeeded");
        assert_eq!(finished["run_id"], run_id);
    }
    let snapshot = core
        .call("getRunSnapshot", vec![("run_id", run_id)], None, None)
        .await;
    let messages = snapshot["messages"].as_array().unwrap();
    assert_eq!(
        messages
            .iter()
            .filter(|message| message["role"] == "user")
            .count(),
        2
    );
    assert_eq!(
        messages
            .iter()
            .filter(|message| message["role"] == "assistant" && message["status"] == "completed")
            .count(),
        2
    );
}
