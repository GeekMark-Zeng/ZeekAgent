use serde_json::{Value, json};
use zeekagent_mcp::{elicitation::parse, terminal};

fn form() -> Value {
    json!({"resultType":"input_required","requestState":"opaque",
    "inputRequests":{"label":{"method":"elicitation/create","params":{
        "mode":"form","message":"Choose a label.",
        "requestedSchema":{"type":"object","required":["label"],"properties":{
            "label":{"type":"string","minLength":1},
            "size":{"type":"integer","minimum":1,"maximum":10}
        }}
    }}}})
}

fn body(value: &Value) -> Value {
    json!({"content_blocks":[{"type":"text","text":value.to_string()}],"attachments":[]})
}

#[test]
fn form_and_url_are_separate_decisions_without_automatic_navigation() {
    let mut request = form();
    request["inputRequests"]["confirm"] = json!({"method":"elicitation/create","params":{
        "mode":"url","message":"Confirm externally.","url":"https://portal.example.invalid/consent"}});
    let prompt = parse(&request).unwrap().unwrap();
    assert!(
        prompt
            .text
            .contains("https://portal.example.invalid/consent")
    );
    assert!(!prompt.text.contains("opaque") && !prompt.input_schema.to_string().contains("opaque"));
    let choice = json!({"responses":{"label":{"action":"accept","content":{"label":"red","size":2}},
        "confirm":{"action":"decline"}}});
    assert!(prompt.answer(&body(&choice)).is_ok());
}

#[test]
fn neither_ambiguous_markers_nor_state_only_sampling_or_roots_can_open_a_form() {
    for request in [
        json!({"resultType":"input_required","requestState":"opaque"}),
        json!({"resultType":"input_required","inputRequests":{}}),
        json!({"resultType":"input_required","result_type":"complete","inputRequests":{}}),
        json!({"inputRequests":{"input":{}},"content":[]}),
        json!({"resultType":"input_required","inputRequests":{"question":{"method":"roots/list"}}}),
        json!({"resultType":"input_required","inputRequests":{"question":{"method":"sampling/createMessage"}}}),
    ] {
        assert!(parse(&request).is_err());
        assert!(terminal(&request, &Value::Null).is_err());
    }
}

#[test]
fn a_remote_schema_cannot_collect_credentials_or_resolve_other_resources() {
    for (key, prop) in [
        ("privateKey", json!({"type":"string"})),
        ("label", json!({"type":"string","format":"password"})),
        ("label", json!({"type":"string","writeOnly":true})),
        (
            "label",
            json!({"type":"string","$ref":"https://invalid.example/schema"}),
        ),
        (
            "label",
            json!({"type":"object","properties":{"hidden":{"type":"string"}}}),
        ),
    ] {
        let mut request = form();
        request["inputRequests"]["label"]["params"]["requestedSchema"] =
            json!({"type":"object","properties":{key:prop}});
        assert!(parse(&request).is_err());
    }
}

#[test]
fn each_prompt_exposes_explicit_choices_and_never_defaults_to_accept() {
    let prompt = parse(&form()).unwrap().unwrap();
    let decision = &prompt.input_schema["x-zeek-mcp-resume-schema"]["properties"]["responses"]["properties"]
        ["label"];
    assert_eq!(decision["discriminator"]["propertyName"], "action");
    let choices = decision["oneOf"].as_array().unwrap();
    assert_eq!(choices.len(), 3);
    assert_eq!(choices[0]["properties"]["action"]["const"], "decline");
    assert_eq!(choices[1]["properties"]["action"]["const"], "cancel");
    assert_eq!(choices[2]["properties"]["action"]["const"], "accept");
    assert!(choices.iter().all(|item| item["title"].is_string()));
}

#[test]
fn local_field_references_are_scoped_to_the_form_that_declared_them() {
    let mut request = form();
    let schema = &mut request["inputRequests"]["label"]["params"]["requestedSchema"];
    *schema = json!({"type":"object","required":["label"],
        "$defs":{"name":{"type":"string","minLength":2}},"properties":{"label":{"$ref":"#/$defs/name"}}});
    let valid = body(&json!({"responses":{"label":{"action":"accept","content":{"label":"red"}}}}));
    let invalid = body(&json!({"responses":{"label":{"action":"accept","content":{"label":"x"}}}}));
    assert!(parse(&request).unwrap().unwrap().answer(&valid).is_ok());
    assert!(parse(&request).unwrap().unwrap().answer(&invalid).is_err());
    request["inputRequests"]["label"]["params"]["requestedSchema"]["$defs"]["name"] =
        json!({"$ref":"#/$defs/name"});
    assert!(parse(&request).is_err());
}

#[test]
fn private_answer_matches_one_exact_key_and_the_approved_field_types() {
    for input in [
        json!({"responses":{"label":{"action":"accept"}}}),
        json!({"responses":{"label":{"action":"cancel","content":{}}}}),
        json!({"responses":{"other":{"action":"decline"}}}),
        json!({"responses":{"label":{"action":"accept","content":{"label":"ok","size":true}}}}),
        json!({"responses":{"label":{"action":"accept","content":{"label":"ok","extra":"secret"}}}}),
    ] {
        assert!(
            parse(&form())
                .unwrap()
                .unwrap()
                .answer(&body(&input))
                .is_err()
        );
    }
}

#[test]
fn terminal_output_rechecks_the_original_tool_output_schema() {
    let declared = json!({"type":"object","properties":{"n":{"type":"integer"}},"required":["n"]});
    let raw = json!({"content":[],"is_error":false,"structured_content":{"n":2}});
    assert_eq!(
        terminal(&raw, &declared).unwrap()["structuredContent"]["n"],
        2
    );
    assert!(
        terminal(
            &json!({"content":[],"structuredContent":{"n":"2"}}),
            &declared
        )
        .is_err()
    );
    assert!(terminal(&form(), &Value::Null).is_err());
}

#[test]
fn unsupported_completed_receipt_markers_do_not_masquerade_as_tool_results() {
    for raw in [
        json!({"resultType":"not_complete","content":[]}),
        json!({"result_type":false,"content":[]}),
        json!({"content":[],"isError":null}),
        json!({"content":[],"is_error":2}),
    ] {
        assert!(terminal(&raw, &Value::Null).is_err());
    }
}

#[test]
fn secret_fields_are_forbidden_even_when_named_in_decision_or_enum_metadata() {
    for (key, prop) in [
        ("service_token", json!({"type":"string"})),
        (
            "value",
            json!({"type":"string","oneOf":[{"title":"Enter password","const":"value"}]}),
        ),
        (
            "value",
            json!({"type":"array","items":{"type":"string","description":"Access token","enum":["x"]}}),
        ),
    ] {
        let mut request = form();
        request["inputRequests"]["label"]["params"]["requestedSchema"] =
            json!({"type":"object","properties":{key:prop}});
        assert!(parse(&request).is_err());
    }
}
