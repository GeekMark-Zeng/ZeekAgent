//! Frozen SSE from tests.integration.test_models.responses_stream and
//! tests.runtime.tool_call_protocols.tool_frames("openai_responses") at 0da4f39.
//! No live credentials or external network. The sender withholds the remaining bytes
//! until the consumer reports the same preview that unblocks the original test stream.

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::thread;
use std::time::Duration;

use serde_json::Value;
use zeekagent_models::{ModelEvent, ModelResponse, ResponsesDecoder};

const TIMEOUT: Duration = Duration::from_secs(5);

fn replay(name: &str, gate: impl Fn(&ModelEvent) -> bool) -> ModelResponse {
    let fixtures: Value =
        serde_json::from_str(include_str!("fixtures/openai_responses.json")).unwrap();
    let wire = fixtures[name].as_str().unwrap();
    let boundary = wire
        .match_indices("\n\n")
        .nth(if name == "text" { 3 } else { 2 })
        .unwrap()
        .0
        + 2;
    let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
    let mut receiver =
        TcpStream::connect_timeout(&listener.local_addr().unwrap(), TIMEOUT).unwrap();
    let (mut sender, peer) = listener.accept().unwrap();
    assert_eq!(peer, receiver.local_addr().unwrap());
    drop(listener);
    for socket in [&receiver, &sender] {
        socket.set_read_timeout(Some(TIMEOUT)).unwrap();
        socket.set_write_timeout(Some(TIMEOUT)).unwrap();
    }
    let mut stream = ResponsesDecoder::default();
    thread::scope(|scope| {
        scope.spawn(move || {
            let (head, tail) = wire.as_bytes().split_at(boundary);
            sender.write_all(head).unwrap();
            let mut ack = [0; 1];
            sender.read_exact(&mut ack).unwrap();
            assert_eq!(ack, [1]);
            sender.write_all(tail).unwrap();
        });
        let mut chunk = [0; 17];
        let mut previews = 0;
        loop {
            let received = receiver.read(&mut chunk).unwrap();
            if received == 0 {
                break;
            }
            for event in stream.push(&chunk[..received]).unwrap() {
                if gate(&event) {
                    receiver.write_all(&[1]).unwrap();
                    previews += 1;
                }
            }
        }
        assert_eq!(previews, 1);
    });
    stream.finish().unwrap()
}

#[test]
fn legacy_text_is_visible_before_provider_close() {
    let result = replay(
        "text",
        |event| matches!(event,ModelEvent::TextDelta(text) if text=="Hello"),
    );
    assert_eq!(result.text, "Hello");
    assert_eq!(result.usage.total_tokens, Some(5));
}

#[test]
fn legacy_partial_tool_output_unlocks_completion_but_only_the_full_call_settles() {
    let result = replay("tool", |event| {
        matches!(event,
            ModelEvent::ToolArgumentsDelta{call_id,delta} if call_id=="call_one" && delta==r#"{"path":"#
        )
    });
    let [call] = result.tool_calls() else {
        panic!("expected exactly one candidate")
    };
    assert_eq!(call.name, "read_file");
    assert_eq!(call.call_id, "call_one");
    assert_eq!(call.arguments["path"], "file.txt");
    assert_eq!(result.usage.total_tokens, Some(9));
}
