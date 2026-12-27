use serde_json::{Value, json};
use std::collections::BTreeSet;
use zeekagent_model_api::ToolCall;
use zeekagent_tools::{Mode, Surface};

fn call(name: &str, args: Value) -> ToolCall {
    ToolCall {
        call_id: "file".into(),
        name: name.into(),
        arguments: args.as_object().unwrap().clone(),
    }
}
fn copy() -> Value {
    json!({"path":"new/icon.bin","source_path":"assets/old.bin","source_digest":format!("sha256:{}","a".repeat(64))})
}

fn surface(mode: Mode, read: bool) -> Surface {
    let mut tools = BTreeSet::from(["write_file".into()]);
    if read {
        tools.insert("read_file".into());
    }
    Surface::new(mode, tools.clone(), tools)
}

#[test]
fn standard_and_compact_writers_allow_a_complete_scoped_copy() {
    for (mode, name) in [(Mode::Standard, "write_file"), (Mode::Single, "write")] {
        let surface = surface(mode, true);
        let task = surface.resolve(&call(name, copy())).expect("native copy");
        assert_eq!(task.name, "write_file");
        assert_eq!(task.arguments, copy());
        let mut replacement = copy();
        replacement["expected_digest"] = json!(format!("sha256:{}", "b".repeat(64)));
        assert!(surface.resolve(&call(name, replacement)).is_ok());
        assert!(
            surface
                .resolve(&call(name, json!({"path":"x","content":"plain"})))
                .is_ok()
        );
    }
}

#[test]
fn write_only_callers_neither_see_nor_select_copy_arguments() {
    for (mode, name) in [(Mode::Standard, "write_file"), (Mode::Single, "write")] {
        let surface = surface(mode, false);
        let offered = surface.offered();
        assert!(
            offered[0].parameters["properties"]
                .get("source_path")
                .is_none()
        );
        assert!(surface.resolve(&call(name, copy())).is_err());
        assert!(
            surface
                .resolve(&call(name, json!({"path":"x","content":"plain"})))
                .is_ok()
        );
    }
}

#[test]
fn mixed_or_external_sources_are_refused_before_dispatch() {
    let candidates = surface(Mode::Standard, true);
    for (field, value) in [
        ("source_path", json!("../other.md")),
        ("path", json!("C:/other.md")),
        ("source_path", json!("C:/other.md")),
        ("source_path", json!("new/icon.bin")),
        ("source_digest", json!("unknown")),
        ("encoding", json!("base64")),
        ("content", json!("mixed")),
    ] {
        let mut args = copy();
        args[field] = value;
        assert!(
            candidates.resolve(&call("write_file", args)).is_err(),
            "{field}"
        );
    }
    for key in ["source_path", "source_digest"] {
        let mut args = copy();
        args.as_object_mut().unwrap().remove(key);
        assert!(candidates.resolve(&call("write_file", args)).is_err());
    }
}
