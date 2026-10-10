use serde_json::json;
use studio_client::diagnostics::{self, DiagnosticLog};

#[test]
fn diagnostic_rotation_preserves_recent_events_and_redacts_credentials() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("studio.log");
    let mut log = DiagnosticLog::new(path.clone(), 200).unwrap();
    log.write(
        "first",
        json!({"authorization": "Bearer secret-value"}),
        false,
    )
    .unwrap();
    log.write(
        "second",
        json!({"detail": "Bearer secret-value api_key=hidden https://user:pass@example.org"}),
        false,
    )
    .unwrap();
    log.write("third", json!({"request_id": "request-3"}), true)
        .unwrap();
    let current = std::fs::read_to_string(&path).unwrap();
    assert!(current.contains("request-3"));
    let rotated = std::fs::read_to_string(path.with_extension("1.log")).unwrap();
    assert!(rotated.contains("second"));
    assert!(!rotated.contains("secret-value"));
    assert!(!rotated.contains("hidden"));
    assert!(!rotated.contains("user:pass"));
    assert!(rotated.contains("[redacted]"));
    assert!(path.with_extension("2.log").exists());
}

#[test]
fn panic_hook_saves_a_forced_backtrace_without_an_environment_flag() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("panic.log");
    let result = std::process::Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "panic_probe", "--ignored"])
        .env("ZEEK_DIAGNOSTIC_TEST_PATH", &path)
        .env_remove("RUST_BACKTRACE")
        .output()
        .unwrap();
    assert!(!result.status.success());
    let content = std::fs::read_to_string(path).unwrap();
    assert!(content.contains("rust_panic"));
    assert!(content.contains("diagnostic probe"));
    assert!(content.contains("panic_probe"));
}

#[test]
#[ignore = "Only invoked in an isolated subprocess by the panic-hook test"]
fn panic_probe() {
    let path = std::env::var_os("ZEEK_DIAGNOSTIC_TEST_PATH").expect("Isolated test path");
    diagnostics::initialize(std::path::Path::new(&path)).unwrap();
    diagnostics::install_panic_hook();
    panic!("diagnostic probe");
}
