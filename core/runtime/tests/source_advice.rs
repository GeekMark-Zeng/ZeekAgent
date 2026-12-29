use serde_json::{Value, json};
use zeekagent_context::ActorProjection;
use zeekagent_model_api::{Content, Message, ModelRequest, ToolCall};
use zeekagent_runtime::{Access, AdviceCache, Cursor};
use zeekagent_verification::bytes_digest;

fn example(mut overrides: Value, validation: bool) -> ModelRequest {
    let source = "const x = JSON.parse(process.argv[2]); Number.isInteger(x);";
    let mut read = json!({
        "path":"batch.js","text":source,"operation_id":"read","start_line":1,"next_line":null,
        "digest":bytes_digest(source.as_bytes())
    });
    read.as_object_mut()
        .unwrap()
        .append(overrides.as_object_mut().unwrap());
    let mut request = ModelRequest::chat(vec![
        Message::Assistant {
            text: String::new(),
            calls: vec![ToolCall {
                call_id: "observation".into(),
                name: "read_file".into(),
                arguments: json!({"path":"batch.js"}).as_object().unwrap().clone(),
            }],
        },
        Message::Tool {
            call_id: "observation".into(),
            content: vec![Content::Text(read.to_string())],
            failed: false,
        },
    ]);
    let access = Access {
        workspace: true,
        validation,
        ..Default::default()
    };
    let cursor = Cursor::start("run", 1, "reviewer", true).unwrap();
    request.tools = access.tools(&cursor).offered();
    request
}

fn observed(request: &ModelRequest) -> &str {
    let [_, Message::Tool { content, .. }] = request.messages.as_slice() else {
        panic!("missing receipt")
    };
    let [Content::Text(raw)] = content.as_slice() else {
        panic!("missing text")
    };
    raw
}

fn capacity(remaining_input: u64) -> ActorProjection {
    ActorProjection {
        estimated_input: 910,
        remaining_input,
        stats: Default::default(),
        retained: vec![true],
    }
}

#[test]
fn a_partial_stale_or_unauthorized_observation_never_yields_review_advice() {
    for (changes, permitted) in [
        (json!({"next_line":2}), true),
        (json!({"truncated":true}), true),
        (json!({"path":"different.js"}), true),
        (json!({"digest":bytes_digest(b"new")}), true),
        (json!({}), false),
    ] {
        let mut request = example(changes, permitted);
        let before = observed(&request).to_owned();
        AdviceCache::review(&mut request, &mut capacity(4096));
        assert_eq!(observed(&request), before);
    }
}

#[test]
fn an_optional_review_probe_never_displaces_a_selected_observation() {
    let mut request = example(json!({}), true);
    assert!(AdviceCache::review_candidate(&request));
    let before = observed(&request).to_owned();
    let mut full = capacity(1);
    AdviceCache::review(&mut request, &mut full);
    assert_eq!(observed(&request), before);
    assert_eq!(full.estimated_input, 910);
    let mut space = capacity(1024);
    AdviceCache::review(&mut request, &mut space);
    assert!(space.estimated_input > 910);
    assert_eq!(space.estimated_input + space.remaining_input, 1934);
    assert!(observed(&request).contains("precision_loss"));
}

#[test]
fn a_current_read_capability_is_required_even_when_an_older_read_is_still_selected() {
    let mut request = example(json!({}), true);
    request.tools.retain(|tool| tool.name != "read_file");
    let before = observed(&request).to_owned();
    assert!(!AdviceCache::review_candidate(&request));
    AdviceCache::review(&mut request, &mut capacity(4096));
    assert_eq!(observed(&request), before);
}
