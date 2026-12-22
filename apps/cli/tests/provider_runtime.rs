//! The capability probe is a local executable command, independent of profiles and running servers.
use serde_json::Value;
use std::process::{Command, Output};

fn inspect(id: &str) -> Output {
    Command::new(env!("CARGO_BIN_EXE_zeekagent"))
        .args([
            "--endpoint",
            "127.0.0.1:1",
            "provider-runtime",
            "--integration",
            id,
        ])
        .output()
        .unwrap()
}

#[test]
fn protocol_capability_maintains_the_actual_integration_identity() {
    let result = inspect("chatopenai");
    assert!(result.status.success());
    let info: Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(info["integration_id"], "chatopenai");
    assert_eq!(info["format"], "zeek.provider-runtime/1");
    assert_eq!(info["adapter"], "native");
    let routes = info["protocols"].as_array().unwrap();
    assert_eq!(routes.len(), 2);
    assert!(
        routes
            .iter()
            .all(|v| v["available"] == true && v["restriction"].is_null())
    );
    assert!(info.get("sdk_runtime_ref").is_none());
}

#[test]
fn an_unavailable_platform_is_never_reported_as_a_verified_provider() {
    for id in ["chatapplefoundationmodels", "spendguardchatmodel"] {
        let result = inspect(id);
        assert!(result.status.success());
        let info: Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(info["protocols"][0]["available"], false);
        assert!(info["protocols"][0]["restriction"].is_string());
    }
}

#[test]
fn an_unknown_integrator_is_not_passed_to_a_package_manager() {
    let result = inspect("unknown-local-fixture");
    assert!(!result.status.success());
    assert!(result.stdout.is_empty());
}

#[test]
fn azure_protocols_stay_available_while_cli_identity_has_a_specific_restriction() {
    for id in ["azurechatopenai", "azureaichatcompletionsmodel"] {
        let result = inspect(id);
        assert!(result.status.success());
        let info: Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(info["integration_id"], id);
        assert_eq!(info["protocols"][0]["available"], true);
        assert_eq!(
            info["restricted_identities"],
            serde_json::json!(["azure_cli"])
        );
        let reason = String::from_utf8(result.stderr).unwrap();
        assert!(reason.contains("Azure CLI sign-in is disabled"));
        assert!(reason.contains("cannot verify"));
    }
}
