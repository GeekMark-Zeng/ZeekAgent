mod common;
use common::document;
use serde_json::{Value, json};
use zeekagent_workflows::{Error, accepts, compile};

#[test]
fn published_contract_preserves_its_five_node_shapes() {
    let graph = compile(&document()).unwrap();
    assert_eq!(
        graph.node_output("summarize").unwrap()["properties"]["text"]["type"],
        "string"
    );
    assert_eq!(
        compile(graph.document()).unwrap().document_digest(),
        graph.document_digest()
    );
}
#[test]
fn changed_dependencies_change_graph_identity() {
    let graph = compile(&document()).unwrap();
    assert_ne!(
        graph.fingerprint(&json!({"a":"1"})),
        graph.fingerprint(&json!({"a":"2"}))
    );
}
#[test]
fn remote_refs_are_rejected_even_in_unused_definitions() {
    let mut data = document();
    data["$defs"]["Unused"] = json!({"$ref":"file:///settings.json"});
    assert!(matches!(compile(&data), Err(Error::Schema)));
}
#[test]
fn local_reference_cycles_are_bounded() {
    let mut data = document();
    data["$defs"]["Draft"] = json!({"$ref":"#/$defs/Draft"});
    assert!(matches!(compile(&data), Err(Error::Schema)));
}
#[test]
fn optional_node_fields_cannot_be_null() {
    let mut data = document();
    data["nodes"]["draft"]["permission"] = Value::Null;
    assert!(compile(&data).is_err());
}
#[test]
fn code_is_never_an_executable_v1_node() {
    let mut data = document();
    data["nodes"]["draft"]["type"] = json!("code");
    assert!(matches!(compile(&data), Err(Error::UnsupportedCode)));
}
#[test]
fn file_authority_cannot_be_widened_through_an_alias() {
    let mut data = document();
    data["nodes"]["draft"]["write_scope"] = json!({"allow":[
        {"kind":"file","path":"../outside","operations":["write"]}],"deny":[]});
    assert!(matches!(compile(&data), Err(Error::Permission)));
}
#[test]
fn conditions_reject_boolean_numeric_coercion() {
    let mut data = document();
    data["nodes"]["route"]["rules"][0]["when"] = json!({"==":[{"var":"/input/accepted"},1]});
    assert!(matches!(compile(&data), Err(Error::Condition)));
}
#[test]
fn no_binding_can_inspect_a_future_result() {
    let mut data = document();
    data["nodes"]["score"]["bindings"]["text"] = json!({"from":"/nodes/format/output/text"});
    assert!(matches!(compile(&data), Err(Error::Binding)));
}
#[test]
fn removing_a_loop_guard_rejects_the_graph() {
    let mut data = document();
    data["loops"] = json!([]);
    assert!(compile(&data).is_err());
}
#[test]
fn approval_must_require_a_boolean_decision() {
    let mut data = document();
    data["$defs"]["Decision"]["required"] = json!([]);
    assert!(matches!(compile(&data), Err(Error::Binding)));
}
#[test]
fn numeric_limits_do_not_round_large_integers() {
    assert!(!accepts(
        &json!({"type":"integer","maximum":9_007_199_254_740_993u64}),
        &json!({"type":"integer","maximum":9_007_199_254_740_992u64})
    ));
}
#[test]
fn conditional_join_must_not_require_a_path_that_may_be_excluded() {
    let mut doc = document();
    doc["nodes"]["route"]["default_to"] = json!("format");
    doc["nodes"]["format"]["join"] = json!("all");
    doc["loops"] = json!([]);
    assert!(matches!(compile(&doc), Err(Error::Route)));
    doc["nodes"]["format"]["join"] = json!("any");
    assert!(compile(&doc).is_ok());
}
#[test]
fn parallel_writers_must_use_an_explicit_conflict_free_reducer() {
    let mut doc = document();
    doc["nodes"]["parallel"] = doc["nodes"]["score"].clone();
    doc["nodes"]["route"]["join"] = json!("all");
    doc["nodes"]["parallel"]["state_writes"] = json!({"reports":{"left":{"value":"left"}}});
    doc["nodes"]["score"]["state_writes"] = json!({"reports":{"right":{"value":"right"}}});
    doc["edges"].as_array_mut().unwrap().extend([
        json!({"from":"draft","to":"parallel"}),
        json!({"from":"parallel","to":"route"}),
    ]);
    assert!(compile(&doc).is_ok());
    doc["reducers"] = json!({});
    assert!(matches!(compile(&doc), Err(Error::Conflict)));
}
