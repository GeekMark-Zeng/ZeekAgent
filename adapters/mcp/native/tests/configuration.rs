use serde_json::{Value, json};
use zeekagent_mcp::{Error, parse, render};

fn config(data: Value) -> Result<zeekagent_mcp::Servers, Error> {
    parse(Some(
        &serde_json::to_vec(&json!({"mcpServers":{"sample":data}})).unwrap(),
    ))
}

#[test]
fn legacy_flattened_and_nested_definitions_roundtrip_without_enabling_servers() {
    let data=br#"{"mcpServers":{
      "a":{"url":"https://example.test/mcp","transport":"streamable-http"},
      "b":{"connection":{"command":"host","execution_mode":"trusted_local","env":{"SAMPLE":"\u0024TEST_ONLY"}}}
    }}"#;
    let servers = parse(Some(data)).unwrap();
    assert!(!servers["a"].enabled);
    assert_eq!(servers["a"].connection["auth"]["type"], "none");
    assert_eq!(servers["a"].connection["transport"], "streamable_http");
    assert_eq!(servers["b"].connection["env"]["SAMPLE"], "$TEST_ONLY");
    let after = parse(Some(&render(&servers).unwrap())).unwrap();
    assert_eq!(servers["b"].digest("b"), after["b"].digest("b"));
    assert_eq!(servers["a"].digest("a"), after["a"].digest("a"));
}

#[test]
fn ambiguous_entries_do_not_resolve_to_a_different_server() {
    for value in [
        json!({"command":"host","url":"http://example.test","execution_mode":"trusted_local"}),
        json!({"connection":{"url":"http://example.test"},"url":"http://other.test"}),
        json!({"command":"host"}),
        json!({"url":"https://user:password@example.test"}),
        json!({"command":"host","execution_mode":"trusted_local","network_targets":[{"host":"example.test","port":443}]}),
    ] {
        assert!(matches!(config(value), Err(Error::Definition)));
    }
    assert!(
        parse(Some(
            br#"{"mcpServers":{"a":{"url":"https://a","url":"https://b"}}}"#
        ))
        .is_err()
    );
    assert!(parse(Some(br#"{"mcpServers":{"a":{"id":"same","url":"https://a"},"b":{"id":"same","url":"https://b"}}}"#)).is_err());
}

#[test]
fn only_one_explicit_authentication_source_may_be_configured() {
    for headers in [
        json!({"Authorization":"Bearer secret"}),
        json!({"Authorization":"Bearer $SYNTH","authorization":"Bearer $OTHER"}),
        json!({"X-Api-Key":"plain-text"}),
        json!({"Host":"other.example"}),
        json!({"Mcp-Session-Id":"other"}),
    ] {
        assert!(config(json!({"url":"https://example.test","headers":headers})).is_err());
    }
    assert!(
        config(
            json!({"url":"https://example.test","headers":{"Authorization":"Bearer $SYNTH"},
        "auth":{"type":"bearer","credential_ref":"secret"}})
        )
        .is_err()
    );
    assert!(
        config(json!({"url":"https://example.test","headers":{"Authorization":"Bearer $SYNTH"}}))
            .is_ok()
    );
}

#[test]
fn stdio_environment_uses_explicit_unambiguous_references() {
    for env in [
        json!({"TOKEN":"raw"}),
        json!({"KEY":"$A","key":"$B"}),
        json!({"KEY":"$A:literal"}),
    ] {
        assert!(config(json!({"command":"host","execution_mode":"isolated","env":env})).is_err());
    }
}

#[test]
fn custom_headers_cannot_override_the_discovery_or_tool_identity() {
    for name in ["Mcp-Method", "MCP-NAME", "mcp-param-picked"] {
        let value =
            json!({"url":"https://example.test/mcp","headers":{name:"chosen-outside-approval"}});
        assert!(matches!(config(value), Err(Error::Definition)));
    }
}
