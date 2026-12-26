use serde_json::{Value, json};
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use zeekagent_mcp::{Channel, Error, Pending, Session};

struct ChannelLog {
    received: VecDeque<Value>,
    sent: Arc<Mutex<Vec<Value>>>,
}

impl Channel for ChannelLog {
    fn discover_first(&self) -> bool {
        true
    }
    fn send(&mut self, message: Value) -> Pending<'_, ()> {
        self.sent.lock().unwrap().push(message);
        Box::pin(async { Ok(()) })
    }
    fn receive(&mut self) -> Pending<'_, Value> {
        Box::pin(async move { self.received.pop_front().ok_or(Error::Transport) })
    }
}

fn start(script: Vec<Value>) -> (Box<dyn Channel>, Arc<Mutex<Vec<Value>>>) {
    let sent = Arc::new(Mutex::new(vec![]));
    (
        Box::new(ChannelLog {
            sent: sent.clone(),
            received: script.into(),
        }),
        sent,
    )
}
fn result(id: u64, data: Value) -> Value {
    json!({"jsonrpc":"2.0","id":id,"result":data})
}
fn discovery() -> Value {
    result(
        1,
        json!({"supportedVersions":["2026-07-28"],"capabilities":{"tools":{}},"resultType":"complete"}),
    )
}
fn tools(output: Value) -> Value {
    result(
        2,
        json!({"tools":[{"name":"status","inputSchema":{"type":"object","properties":{}},"outputSchema":output}]}),
    )
}

#[tokio::test]
async fn discovery_chooses_the_per_request_envelope_without_advertising_sampling_or_roots() {
    let (io, log) = start(vec![
        discovery(),
        tools(Value::Null),
        result(3, json!({"content":[]})),
    ]);
    let mut session = Session::start(io, 2).await.unwrap();
    assert_eq!(session.protocol(), "2026-07-28");
    let catalog = session.digest().to_owned();
    session
        .invoke_round(&catalog, "status", json!({}), None)
        .await
        .unwrap();
    let sent = log.lock().unwrap();
    let methods = sent
        .iter()
        .map(|v| v["method"].as_str().unwrap())
        .collect::<Vec<_>>();
    assert_eq!(methods, ["server/discover", "tools/list", "tools/call"]);
    for data in sent.iter() {
        let meta = &data["params"]["_meta"];
        assert_eq!(
            meta["io.modelcontextprotocol/protocolVersion"],
            "2026-07-28"
        );
        assert_eq!(
            meta["io.modelcontextprotocol/clientInfo"]["name"],
            "ZeekAgent"
        );
        assert_eq!(
            meta["io.modelcontextprotocol/clientCapabilities"],
            json!({"elicitation":{"form":{},"url":{}}})
        );
    }
}

#[tokio::test]
async fn an_advertised_handshake_uses_one_initialize_without_modern_metadata() {
    let (io, log) = start(vec![
        result(1, json!({"supportedVersions":["2025-06-18"]})),
        result(
            2,
            json!({"protocolVersion":"2025-06-18","capabilities":{"tools":{}},"serverInfo":{"name":"old","version":"1"}}),
        ),
        result(3, json!({"tools":[]})),
    ]);
    let session = Session::start(io, 2).await.unwrap();
    assert_eq!(session.protocol(), "2025-06-18");
    let sent = log.lock().unwrap();
    assert_eq!(sent[1]["method"], "initialize");
    assert_eq!(sent[2]["method"], "notifications/initialized");
    assert_eq!(sent[3]["params"], json!({}));
    assert_eq!(sent.len(), 4);
}

#[tokio::test]
async fn malformed_rejected_or_incompatible_discovery_cannot_trigger_a_second_send() {
    for first in [
        vec![],
        vec![result(3, json!({"supportedVersions":["2025-11-25"]}))],
        vec![result(1, json!({"supportedVersions":["2030-01-01"]}))],
        vec![result(1, json!({"supportedVersions":[]}))],
        vec![json!({"jsonrpc":"2.0","id":1,"error":{"code":-32003,"message":"Access denied"}})],
        vec![
            json!({"jsonrpc":"2.0","id":1,"error":{"code":-32022,"message":"Unknown version","data":{"supported":["2030-01-01"]}}}),
        ],
    ] {
        let (io, log) = start(first);
        assert!(Session::start(io, 2).await.is_err());
        assert_eq!(log.lock().unwrap().len(), 1);
    }
}

#[tokio::test]
async fn an_unsupported_response_to_a_tool_is_never_a_reason_to_repeat_it() {
    let (io, log) = start(vec![
        discovery(),
        tools(Value::Null),
        json!({"jsonrpc":"2.0","id":3,"error":{"code":-32601,"message":"No such tool"}}),
    ]);
    let mut session = Session::start(io, 2).await.unwrap();
    let digest = session.digest().to_owned();
    assert_eq!(
        session.invoke(&digest, "status", json!({})).await,
        Err(Error::Rejected)
    );
    assert_eq!(log.lock().unwrap().len(), 3);
}

#[tokio::test]
async fn modern_scalar_outputs_still_have_to_match_the_approved_schema() {
    let (io, _) = start(vec![
        discovery(),
        tools(json!({"type":"string","minLength":1})),
        result(
            3,
            json!({"resultType":"complete","structuredContent":"ok","content":[]}),
        ),
        result(
            4,
            json!({"resultType":"complete","structuredContent":false,"content":[]}),
        ),
    ]);
    let mut session = Session::start(io, 2).await.unwrap();
    let digest = session.digest().to_owned();
    let value = session.invoke(&digest, "status", json!({})).await.unwrap();
    assert_eq!(value["structuredContent"], "ok");
    assert_eq!(
        session.invoke(&digest, "status", json!({})).await,
        Err(Error::Protocol)
    );
}

#[tokio::test]
async fn handshake_peers_remain_bound_to_an_object_output_schema() {
    let mut list = tools(json!({"type":"string"}));
    list["id"] = json!(3);
    let (io, _) = start(vec![
        json!({"jsonrpc":"2.0","id":1,"error":{"code":-32601,"message":"Method not found"}}),
        result(
            2,
            json!({"protocolVersion":"2025-11-25","capabilities":{"tools":{}},"serverInfo":{"name":"old","version":"1"}}),
        ),
        list,
    ]);
    assert!(matches!(Session::start(io, 2).await, Err(Error::Protocol)));
}
