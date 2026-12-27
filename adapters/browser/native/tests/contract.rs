use serde_json::{Value, json};
use zeekagent_browser::{Error, Host, Scenario, asset_digest, sdk_version};

fn capability() -> Value {
    json!({
        "protocol":1,"electron":"42.0.0","chromium":"148.1.2","sdk":sdk_version(),
        "assets":asset_digest(),"host":"ad".repeat(32)
    })
}

fn page(calls: Value) -> Value {
    json!({"entry_path":"ui/start.html","input_paths":["ui"],"calls":calls})
}

#[test]
fn webkit_has_an_explicit_preview_contract_without_a_chromium_fallback() {
    let mut browser = page(json!([{"tool":"browser_snapshot"}]));
    browser["engine"] = json!("webkit");
    let accepted = Scenario::parse(browser.clone()).expect("isolated WebKit preview");
    assert_eq!(json!(accepted)["engine"], "webkit");
    for mode in ["http", "file"] {
        let mut unavailable = browser.clone();
        unavailable["entry_mode"] = json!(mode);
        assert!(Scenario::parse(unavailable).is_err());
    }
    for call in [
        json!({"tool":"browser_tap","arguments":{"target":"#go"}}),
        json!({"tool":"browser_download","arguments":{"target":"#get"}}),
    ] {
        browser["calls"] = json!([call]);
        assert!(Scenario::parse(browser.clone()).is_err());
    }
}

#[test]
fn pairing_never_enables_control_without_the_original_private_key() {
    let key = "0a".repeat(32);
    assert!(Host::new(None).authenticate(&key).is_err());
    let host = Host::new(Some([10; 32]));
    for value in [String::new(), key.to_uppercase(), "aa".repeat(32)] {
        assert!(matches!(host.authenticate(&value), Err(Error::Pairing)));
    }
    let session = host.authenticate(&key).unwrap();
    let epoch = session.register(capability()).unwrap();
    host.shutdown();
    assert_eq!(session.reconnect(&epoch), Err(Error::Denied));
    assert_eq!(session.register(capability()), Err(Error::Pairing));
}

#[test]
fn mismatched_sdk_or_asset_digest_cannot_register_a_host() {
    let host = Host::new(Some([10; 32]));
    let control = host.authenticate(&"0a".repeat(32)).unwrap();
    for (field, value) in [
        ("assets", json!("1".repeat(64))),
        ("protocol", json!(2)),
        ("sdk", json!("0.0.1")),
        ("host", json!("F".repeat(64))),
        ("extra", json!(true)),
    ] {
        let mut attempt = capability();
        attempt[field] = value;
        assert_eq!(control.register(attempt), Err(Error::Capability));
    }
    assert_eq!(host.available(), Err(Error::Unavailable));
}

#[test]
fn renewal_can_recover_a_lost_reply_only_until_the_new_reader_connects() {
    let host = Host::new(Some([10; 32]));
    let control = host.authenticate(&"0a".repeat(32)).unwrap();
    let initial = control.register(capability()).unwrap();
    let old = control.events(&initial).unwrap();
    let active = control.reconnect(&initial).unwrap();
    assert_ne!(initial, active);
    assert_eq!(control.reconnect(&initial).unwrap(), active);
    let reader = control.events(&active).unwrap();
    assert_eq!(control.reconnect(&initial), Err(Error::Denied));
    drop(old);
    assert!(host.available().is_ok());
    drop(reader);
    assert_eq!(host.available(), Err(Error::Unavailable));
    assert!(control.reconnect(&active).is_ok());
}

#[test]
fn exactly_one_event_reader_owns_an_epoch() {
    let host = Host::new(Some([10; 32]));
    let control = host.authenticate(&"0a".repeat(32)).unwrap();
    let epoch = control.register(capability()).unwrap();
    assert_eq!(host.available(), Err(Error::Unavailable));
    let _reader = control.events(&epoch).unwrap();
    assert!(matches!(control.events(&epoch), Err(Error::Conflict)));
    assert!(matches!(
        control.events(&"aa".repeat(24)),
        Err(Error::Denied)
    ));
}

#[test]
fn a_paired_scenario_cannot_navigate_outside_the_exact_declared_entry() {
    let url = "https://preview.zeek.invalid/ui/start.html";
    let mut value = page(json!([{"tool":"browser_navigate","arguments":{"url":url}}]));
    assert!(Scenario::parse(value.clone()).is_ok());
    for address in [
        "https://preview.zeek.invalid/other.html",
        "http://127.0.0.1:1/",
        "file:///C:/test",
    ] {
        value["calls"][0]["arguments"]["url"] = json!(address);
        assert!(matches!(
            Scenario::parse(value.clone()),
            Err(Error::Invalid)
        ));
    }
}

#[test]
fn scenarios_reject_unbound_entries_and_nonliteral_input_paths() {
    for path in [
        "elsewhere",
        "ui/*.html",
        "ui/..",
        "ui\\start.html",
        "ui:start.html",
        "ui/NUL",
        "ui/.git",
    ] {
        let mut value = page(json!([]));
        value["input_paths"] = json!([path]);
        assert!(matches!(Scenario::parse(value), Err(Error::Invalid)));
    }
}

#[test]
fn browser_action_arguments_use_the_packaged_closed_schema() {
    for call in [
        json!({"tool":"browser_evaluate","arguments":{"function":"1","expected":1}}),
        json!({"tool":"browser_click","arguments":{}}),
        json!({"tool":"browser_press_key","arguments":{"key":"Enter"},"extra":"ignore"}),
        json!({"tool":"browser_take_screenshot","arguments":{"filename":"../other.png"}}),
        json!({"tool":"browser_take_screenshot","arguments":{"filename":"CON.png"}}),
        json!({"tool":"browser_private_api","arguments":{}}),
    ] {
        assert!(matches!(
            Scenario::parse(page(json!([call]))),
            Err(Error::Invalid)
        ));
    }
}

#[test]
fn saved_json_recovery_requires_a_real_preceding_download_and_fault_for_that_key() {
    let download = json!({"tool":"browser_download","arguments":{"target":"#save"}});
    let corrupt = json!({"tool":"browser_corrupt_saved_json","arguments":{"download_step":0,"key":"records"}});
    let check = json!({"tool":"browser_verify_saved_json","arguments":{"key":"records","state":"restored"}});
    assert!(Scenario::parse(page(json!([download, corrupt, check]))).is_ok());
    for order in [
        json!([download, check]),
        json!([corrupt]),
        json!([download, corrupt, corrupt]),
    ] {
        assert!(matches!(Scenario::parse(page(order)), Err(Error::Invalid)));
    }
}

#[test]
fn screenshots_default_to_css_pixels_before_the_action_is_bound() {
    let value = page(json!([{"tool":"browser_take_screenshot","arguments":{"type":"png"}}]));
    let normalized = serde_json::to_value(Scenario::parse(value).unwrap()).unwrap();
    assert_eq!(normalized["calls"][0]["arguments"]["scale"], "css");
}
