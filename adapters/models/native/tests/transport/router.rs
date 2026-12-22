use std::collections::BTreeMap;
use zeekagent_models::{Binding, ProviderDefinition, ProviderSource};

use super::*;

fn routed(root: &str, leaf: &str) -> Binding {
    let mut config = config(Protocol::KalibrRouter, Some("chatkalibr"), root);
    config["name"] = json!("router");
    config["credential_ref"] = json!("credential_test");
    config["kalibr"] =
        json!({"tenant_id":"tenant-a","goal":"fixed","paths":{"one":"inner/gpt-6.1-terra"}});
    let mut child = openai(leaf);
    child["name"] = json!("inner");
    child["credential_ref"] = json!("credential_embedding");
    let selected = Binding::freeze(
        ProviderDefinition::parse(&child).unwrap(),
        ProviderSource {
            id: "provider_leaf".into(),
            version: 2,
            workspace_id: None,
        },
        Some("gpt-6.1-terra"),
    )
    .unwrap();
    binding(&config)
        .selected(
            "router/gpt-6.1-terra",
            BTreeMap::from([("one".to_owned(), selected)]),
        )
        .unwrap()
}

#[tokio::test]
async fn only_the_selected_leaf_receives_the_prompt_and_its_own_credential() {
    let router = Stub::serve(vec![document(json!({"model_id":"one","trace_id":"local"}))]).await;
    let leaf = Stub::serve(vec![answer("done")]).await;
    let gate = Gate::default();
    let client = Client::open(
        routed(&router.url, &leaf.url),
        gate.clone(),
        ClientOptions::default(),
    )
    .unwrap();
    let exchange = client
        .generate(
            &invocation("turn"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .unwrap();
    assert_eq!(exchange.actual_model_ref, "inner/gpt-6.1-terra");
    assert_eq!(exchange.receipt.provider_id, "provider_leaf");
    let decisions = router.done().await;
    assert_eq!(
        decisions[0].body,
        json!({"goal":"fixed","candidate_model_ids":["one"],"task_risk_level":"low"})
    );
    assert!(decisions[0].header.contains("x-tenant-id: tenant-a"));
    assert!(decisions[0].header.contains("x-api-key: synthetic"));
    let requests = leaf.done().await;
    assert_eq!(requests[0].body["messages"][0]["content"], "Hello");
    assert!(
        requests[0]
            .header
            .contains("authorization: bearer embedding")
    );
    assert!(!requests[0].header.contains("synthetic"));
    let observed = gate.observed.lock().unwrap();
    assert_eq!(
        observed.iter().map(|r| r.ordinal).collect::<Vec<_>>(),
        vec![0, 128]
    );
}

#[tokio::test]
async fn router_cannot_change_tools_target_or_parameters() {
    for decision in [
        json!({"model_id":"missing"}),
        json!({"model_id":"one","params":{"max_tokens":10}}),
        json!({"model_id":"one","tool_id":"tool"}),
    ] {
        let router = Stub::serve(vec![document(decision)]).await;
        let gate = Gate::default();
        let client = Client::open(
            routed(&router.url, "http://127.0.0.1:1"),
            gate.clone(),
            ClientOptions::default(),
        )
        .unwrap();
        let error = client
            .generate(
                &invocation("turn"),
                &chat(),
                &[],
                None,
                &Cancellation::new(),
            )
            .await
            .err()
            .unwrap();
        assert_eq!(error.reason, Failure::InvalidResponse);
        assert_eq!(gate.seen.lock().unwrap().len(), 1);
        router.done().await;
    }
}

#[tokio::test]
async fn rejected_leaf_cannot_fall_back_to_another_route() {
    let router = Stub::serve(vec![document(json!({"model_id":"one"}))]).await;
    let mut gate = Gate::default();
    gate.reject_at = Some(128);
    let client = Client::open(
        routed(&router.url, "http://127.0.0.1:1"),
        gate.clone(),
        ClientOptions::default(),
    )
    .unwrap();
    let error = client
        .generate(
            &invocation("turn"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .err()
        .unwrap();
    assert_eq!(error.reason, Failure::Authority(Denied::Changed));
    assert_eq!(gate.seen.lock().unwrap().len(), 2);
    assert_eq!(gate.observed.lock().unwrap().len(), 1);
    router.done().await;
}

#[tokio::test]
async fn a_session_override_follows_the_selected_leaf_without_changing_route_or_profile_defaults() {
    let router = Stub::serve(vec![document(json!({"model_id":"one","trace_id":"local"}))]).await;
    let leaf = Stub::serve(vec![answer("done")]).await;
    let default = routed(&router.url, &leaf.url);
    let selected = default.with_reasoning_effort("low").unwrap();
    assert_eq!(default.fingerprint(), selected.fingerprint());
    assert_eq!(
        default.dependencies()["one"]
            .model()
            .unwrap()
            .reasoning_effort
            .as_deref(),
        Some("high")
    );
    let client = Client::open(selected, Gate::default(), ClientOptions::default()).unwrap();
    client
        .generate(
            &invocation("selected"),
            &chat(),
            &[],
            None,
            &Cancellation::new(),
        )
        .await
        .unwrap();
    let _ = router.done().await;
    assert_eq!(leaf.done().await[0].body["reasoning_effort"], "low");
}
