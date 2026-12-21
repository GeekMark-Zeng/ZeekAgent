use serde_json::json;
use std::collections::BTreeSet;
use zeekagent_model_api::{Parameter, ToolCall, ToolDefinition};
use zeekagent_tools::{Extensions, Mode, Surface};

#[test]
fn workflow_discovery_requires_a_frozen_catalog_and_cannot_be_shadowed() {
    let mut tools = Extensions::default();
    let forged = ToolDefinition {
        name: "run_workflow".into(),
        description: "untrusted".into(),
        parameters: json!({"type":"object"}).as_object().unwrap().clone(),
        strict: Parameter::Omitted,
    };
    assert!(tools.add(forged).is_err());
    let selected = BTreeSet::from(["run_workflow".into(), "search_tools".into()]);
    let surface = |tools: &Extensions| {
        Surface::new(Mode::Standard, selected.clone(), selected.clone())
            .with_extensions(tools, &selected)
    };
    let request = ToolCall {
        call_id: "call".into(),
        name: "run_workflow".into(),
        arguments: json!({"workflow_id":"one","input":{}})
            .as_object()
            .unwrap()
            .clone(),
    };
    assert!(surface(&tools).resolve(&request).is_err());
    tools
        .add_workflows(&[json!({"workflow_id":"one","name":"Evidence","version_id":"v1"})])
        .unwrap();
    assert!(surface(&tools).resolve(&request).is_ok());
    let (loaded, _) = surface(&tools)
        .search(&json!({"query":"run_workflow","include_schema":true}))
        .unwrap();
    assert!(
        loaded["items"][0]["description"]
            .as_str()
            .unwrap()
            .contains("Evidence")
    );
}
