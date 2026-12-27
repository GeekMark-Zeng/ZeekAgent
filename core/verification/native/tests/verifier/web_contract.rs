use super::*;
use std::collections::BTreeSet;

const BOARD: &str = "Build a browser UI for desktop and narrow screens with keyboard controls and backup recovery after corruption.";

fn protected(text: &str) -> Requirements {
    let mut request = Requirements::for_turn("ask", text, "project", true).unwrap();
    request.protect(Strategy::Standard, true).unwrap();
    request
}

#[test]
fn both_requested_views_need_their_own_keyboard_and_recovery_witnesses() {
    for request in [
        BOARD,
        "Develop an offline page in index.html. Check desktop and phone layouts, keyboard controls and recovery from a damaged JSON backup.",
        "\u{5f00}\u{53d1}\u{7f51}\u{9875}\u{ff0c}\u{684c}\u{9762}\u{548c}\u{624b}\u{673a}\u{7a84}\u{5c4f}\u{90fd}\u{80fd}\u{952e}\u{76d8}\u{64cd}\u{4f5c}\u{3002}\u{7528} JSON \u{5907}\u{4efd}\u{6062}\u{590d}\u{635f}\u{574f}\u{7684}\u{5b58}\u{6863}\u{3002}",
    ] {
        let mut plan = protected(request);
        let before = json!(plan);
        plan.protect(Strategy::Standard, true).unwrap();
        assert_eq!(before, json!(plan));
        for view in [Viewport::Desktop, Viewport::Narrow] {
            for kind in ["keyboard", "backup_restore"] {
                assert!(
                    plan.criteria
                        .iter()
                        .any(|c| c.viewport == view && json!(c.kind) == kind),
                    "{request} {view:?} {kind}"
                );
            }
        }
        assert!(plan.requires_independent);
        assert!(
            plan.coverage
                .iter()
                .any(|c| c.id == "saved_backup_recovery" && c.browser_required)
        );
    }
}

#[test]
fn ordinary_documentation_and_excluded_actions_do_not_invent_a_browser_check() {
    for request in [
        "Write documentation for keyboard shortcuts on the desktop and narrow screens.",
        "Build a CLI to restore damaged backups. Do not build a web UI.",
        "Run unit tests for C:/tools/desktop/keyboard/phone/runner.mjs.",
        "Run the parser tests only, without a browser.",
    ] {
        let plan = protected(request);
        assert!(
            plan.criteria.is_empty() && plan.coverage.is_empty(),
            "{request}: {plan:?}"
        );
    }
}

#[test]
fn explicit_browser_exercise_is_not_source_inspection() {
    assert!(Requirements::requests_execution(
        "Verify this workflow in a real browser."
    ));
    assert!(!Requirements::requests_execution(
        "Review how the browser test works, do not run it."
    ));
}

#[test]
fn keyboard_and_touch_keep_their_explicit_device_assignments() {
    for text in [
        "Build a browser UI. Use keyboard controls on desktop. Use touch controls on mobile.",
        "Build a web page with desktop keyboard controls and mobile touch controls.",
        "Develop a browser UI. Support touch input on phones, keyboard navigation on desktop.",
    ] {
        let checks = protected(text).criteria;
        assert_eq!(checks.len(), 2, "{text}: {checks:?}");
        assert!(
            checks
                .iter()
                .any(|c| c.viewport == Viewport::Desktop && json!(c.kind) == "keyboard")
        );
        assert!(
            checks
                .iter()
                .any(|c| c.viewport == Viewport::Narrow && c.kind == Kind::Touch)
        );
    }
}

#[test]
fn a_malformed_import_is_not_a_request_to_corrupt_and_restore_saved_data() {
    let plan = protected("Build a web page. Reject malformed JSON on import.");
    assert!(!plan.criteria.iter().any(|c| c.kind == Kind::BackupRestore));
    assert!(
        !plan
            .coverage
            .iter()
            .any(|c| c.id == "saved_backup_recovery")
    );
}

#[test]
fn claimed_page_text_in_a_constant_expression_does_not_observe_a_key() {
    let key = protected(BOARD)
        .criteria
        .into_iter()
        .find(|c| json!(c.kind) == "keyboard" && c.viewport == Viewport::Desktop)
        .unwrap();
    for (func, valid) in [
        ("() => 'document.body.innerText'", false),
        ("()=>{ /* document.body */ return 'Saved'; }", false),
        ("()=>{ document.body.innerText; return 'Saved'; }", false),
        ("() => { return document.activeElement.value; }", true),
        (
            "()=>[Number.parseInt(document.querySelector('#count').textContent, 10)]",
            true,
        ),
        ("() => document.querySelector('#result').textContent", true),
    ] {
        let observed = if func.starts_with("() => '") {
            json!("document.body.innerText")
        } else if func.contains("Number.parseInt") {
            json!([7])
        } else {
            json!("Saved")
        };
        let sample = receipt(vec![
            resize(1280),
            ("browser_press_key", json!({"key":"Enter"}), Value::Null),
            (
                "browser_verify_expression",
                json!({"function":func,"expected":observed}),
                observed,
            ),
        ]);
        let proof = BrowserProof::observe(&sample).unwrap();
        assert_eq!(
            proof.meets(&key, &[2].into(), false, false),
            valid,
            "{func}"
        );
    }
}

fn receipt(actions: Vec<(&str, Value, Value)>) -> ProcessReceipt {
    let (_, mut facts, _) = execution();
    let mut result = facts.processes.pop().unwrap();
    let mut calls = Vec::new();
    let mut steps = vec![json!({"tool":"browser_navigate","status":"success"})];
    let mut count = 0;
    for (tool, args, data) in actions {
        calls.push(json!({"tool":tool,"arguments":args}));
        let mut row = json!({"tool":tool,"status":"success","text":data.to_string()});
        if tool == "browser_download" {
            row["artifacts"] = json!([{"artifact_id":"download", "digest":"d".repeat(64)}]);
        }
        if tool.starts_with("browser_verify_") {
            count += 1;
        }
        steps.push(row);
    }
    result.arguments = json!({"entry_path":"index.html","calls":calls});
    result.command_digest = digest(&result.arguments);
    let report = json!({"backend":"playwright_sdk","engine":"chromium","runtime":"electron","error":"",
        "security_profile":"electron_sandboxed_snapshot_v1","security":{"renderer_sandbox":true,
        "node_integration_disabled":true,"isolated_session":true,"manual_intervention":false},
        "steps":steps,"completed_calls":steps.len(),"assertions":count});
    result.output = ExecutionOutput::Browser {
        report_digest: digest(&report),
        report,
        artifact_digests: [("download".to_owned(), "d".repeat(64))].into(),
    };
    result
}

fn resize(width: u64) -> (&'static str, Value, Value) {
    (
        "browser_resize",
        json!({"width":width,"height":840}),
        json!({"viewport_width":width,"viewport_height":840,
        "document_scroll_width":width,"document_client_width":width,"horizontal_overflow":false}),
    )
}

fn criterion(kind: Kind, viewport: Viewport) -> Criterion {
    Criterion {
        id: format!("criterion:{}", "1".repeat(64)),
        kind,
        viewport,
        requirement: "Confirm the observed behavior.".into(),
        persistent: false,
    }
}

#[test]
fn backup_recovery_cannot_borrow_another_viewport_or_continue_after_a_resize() {
    let hash = "e".repeat(64);
    let saved = |state| {
        (
            "browser_verify_saved_json",
            json!({"key":"records","state":state}),
            json!({"key":"records","state":state,"original_sha256":hash}),
        )
    };
    let reload = ("browser_reload", json!({}), Value::Null);
    let mut actions = vec![
        resize(1280),
        (
            "browser_download",
            json!({"target":"#export"}),
            json!({"download_step":1,"sha256":"d".repeat(64)}),
        ),
        (
            "browser_corrupt_saved_json",
            json!({"key":"records","download_step":1}),
            json!({"key":"records","state":"corrupt","original_sha256":hash}),
        ),
        reload.clone(),
        saved("protected"),
        (
            "browser_upload",
            json!({"target":"#load","download_step":1}),
            json!({"source_download_step":1,"sha256":"d".repeat(64)}),
        ),
        saved("restored"),
        reload,
        saved("restored"),
    ];
    let sample = receipt(actions.clone());
    let proof = BrowserProof::observe(&sample).unwrap();
    let cites = BTreeSet::from([4, 6, 8]);
    let matches = |viewport| {
        proof.meets(
            &criterion(Kind::BackupRestore, viewport),
            &cites,
            false,
            false,
        )
    };
    assert!(matches(Viewport::Desktop));
    assert!(!matches(Viewport::Narrow));
    actions.insert(5, resize(390));
    let moved = receipt(actions);
    let proof = BrowserProof::observe(&moved).unwrap();
    for viewport in [Viewport::Desktop, Viewport::Narrow] {
        assert!(!proof.meets(
            &criterion(Kind::BackupRestore, viewport),
            &[4, 7, 9].into(),
            false,
            false
        ));
    }
}

#[test]
fn a_mouse_action_cannot_replace_the_last_keyboard_action_in_the_requested_view() {
    let request = protected(BOARD);
    let key = request
        .criteria
        .iter()
        .find(|c| c.viewport == Viewport::Desktop && json!(c.kind) == "keyboard")
        .unwrap();
    let press = ("browser_press_key", json!({"key":"Enter"}), Value::Null);
    let click = ("browser_click", json!({"target":"#save"}), Value::Null);
    let check = (
        "browser_verify_text_visible",
        json!({"text":"Saved."}),
        Value::Null,
    );
    let verify = |actions: Vec<_>| {
        let last = actions.len() - 1;
        let sample = receipt(actions);
        BrowserProof::observe(&sample)
            .unwrap()
            .meets(key, &[last].into(), false, false)
    };
    assert!(verify(vec![resize(1280), press.clone(), check.clone()]));
    assert!(!verify(vec![resize(390), press.clone(), check.clone()]));
    assert!(!verify(vec![
        resize(1280),
        press.clone(),
        click,
        check.clone()
    ]));
    assert!(!verify(vec![
        resize(390),
        press.clone(),
        resize(1280),
        check
    ]));
    assert!(!verify(vec![
        resize(1280),
        press,
        (
            "browser_verify_expression",
            json!({"function":"() => true","expected":true}),
            json!(true)
        )
    ]));
}
