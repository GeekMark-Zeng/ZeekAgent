use serde_json::{Value, json};
use std::{
    collections::VecDeque,
    sync::{Arc, Mutex},
};
use zeekagent_mcp::{Channel, Error, Pending, Session};

struct Script {
    inbound: VecDeque<Value>,
    sent: Arc<Mutex<Vec<Value>>>,
}
impl Channel for Script {
    fn send(&mut self, message: Value) -> Pending<'_, ()> {
        self.sent.lock().unwrap().push(message);
        Box::pin(async { Ok(()) })
    }
    fn receive(&mut self) -> Pending<'_, Value> {
        Box::pin(async move { self.inbound.pop_front().ok_or(Error::Transport) })
    }
}
fn response(id: u64, result: Value) -> Value {
    json!({"jsonrpc":"2.0","result":result,"id":id})
}

fn channel(script: Vec<Value>) -> (Box<dyn Channel>, Arc<Mutex<Vec<Value>>>) {
    let mut inbound = VecDeque::from(script);
    inbound.push_front(response(
        1,
        json!({"protocolVersion":"2025-06-18","capabilities":{"tools":{}},
        "serverInfo":{"name":"isolated","version":"1"}}),
    ));
    let sent = Arc::new(Mutex::new(vec![]));
    (
        Box::new(Script {
            sent: sent.clone(),
            inbound,
        }),
        sent,
    )
}

fn entry(name: &str) -> Value {
    json!({"name":name,"description":"Read metadata.",
        "inputSchema":{"type":"object","properties":{"item":{"type":"string"}},"required":["item"]},
        "outputSchema":{"type":"object","properties":{"count":{"type":"integer"}},"required":["count"]}})
}

#[tokio::test]
async fn discovery_uses_all_pages_and_sorts_the_approval_identity() {
    let script = vec![
        response(2, json!({"tools":[entry("z")],"nextCursor":"last"})),
        response(3, json!({"tools":[entry("a")]})),
        response(4, json!({"tools":[entry("z"),entry("a")]})),
    ];
    let (io, sent) = channel(script);
    let mut conn = Session::start(io, 2).await.unwrap();
    assert_eq!(conn.tools()[0]["name"], "a");
    assert_eq!(sent.lock().unwrap()[3]["params"]["cursor"], "last");
    assert!(!conn.refresh().await.unwrap());
}

#[tokio::test]
async fn a_duplicate_or_repeating_catalog_cannot_approve_a_partial_tool_set() {
    for second in [
        json!({"tools":[entry("same")]}),
        json!({"tools":[],"nextCursor":"same"}),
    ] {
        let (io, _) = channel(vec![
            response(2, json!({"tools":[entry("same")],"nextCursor":"same"})),
            response(3, second),
        ]);
        assert!(matches!(Session::start(io, 10).await, Err(Error::Catalog)));
    }
}

#[tokio::test]
async fn server_requests_do_not_implicitly_grant_client_or_model_access() {
    let (io, sent) = channel(vec![
        json!({"jsonrpc":"2.0","method":"sampling/createMessage","id":"untrusted","params":{}}),
        response(2, json!({"tools":[]})),
    ]);
    Session::start(io, 5).await.unwrap();
    let messages = sent.lock().unwrap();
    assert_eq!(messages.len(), 4);
    assert_eq!(messages[3]["error"]["code"], -32601);
    assert_eq!(messages[3]["id"], "untrusted");
}

#[tokio::test]
async fn schema_references_cannot_trigger_external_retrieval() {
    let mut unexpected = entry("tool");
    unexpected["inputSchema"]["properties"]["item"] =
        json!({"$ref":"https://example.invalid/schema"});
    let (io, _) = channel(vec![response(2, json!({"tools":[unexpected]}))]);
    assert!(matches!(Session::start(io, 10).await, Err(Error::Protocol)));
}

#[tokio::test]
async fn stale_or_malformed_arguments_never_send_a_tool_request() {
    let (io, sent) = channel(vec![response(2, json!({"tools":[entry("tool")]}))]);
    let mut conn = Session::start(io, 1).await.unwrap();
    let digest = conn.digest().to_string();
    assert_eq!(
        conn.invoke("other", "tool", json!({"item":"a"})).await,
        Err(Error::Catalog)
    );
    assert_eq!(
        conn.invoke(&digest, "tool", json!({"item":42})).await,
        Err(Error::Rejected)
    );
    assert_eq!(sent.lock().unwrap().len(), 3);
}

#[tokio::test]
async fn a_mismatched_response_or_output_does_not_complete_a_tool_call() {
    for (id, count) in [(99, json!(1)), (3, json!("no"))] {
        let (io, sent) = channel(vec![
            response(2, json!({"tools":[entry("tool")]})),
            response(
                id,
                json!({"content":[],"structuredContent":{"count":count}}),
            ),
        ]);
        let mut conn = Session::start(io, 5).await.unwrap();
        let digest = conn.digest().to_owned();
        assert_eq!(
            conn.invoke(&digest, "tool", json!({"item":"x"})).await,
            Err(Error::Protocol)
        );
        assert_eq!(sent.lock().unwrap().len(), 4);
    }
}

#[tokio::test]
async fn a_change_notification_invalidates_the_next_use_of_an_old_approval() {
    let (io, sent) = channel(vec![
        response(2, json!({"tools":[entry("tool")]})),
        json!({"jsonrpc":"2.0","method":"notifications/tools/list_changed"}),
        response(3, json!({"content":[],"structuredContent":{"count":1}})),
    ]);
    let mut conn = Session::start(io, 5).await.unwrap();
    let digest = conn.digest().to_owned();
    assert_eq!(
        conn.invoke(&digest, "tool", json!({"item":"x"}))
            .await
            .unwrap()["structuredContent"]["count"],
        1
    );
    assert_eq!(
        conn.invoke(&digest, "tool", json!({"item":"x"})).await,
        Err(Error::Catalog)
    );
    assert_eq!(sent.lock().unwrap().len(), 4);
}
