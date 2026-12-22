use std::process::Command;

#[test]
fn page_limits_are_checked_before_connecting() {
    for command in ["workspaces", "sessions"] {
        for size in ["0", "201"] {
            let output = Command::new(env!("CARGO_BIN_EXE_zeekagent"))
                .args(["--endpoint", "127.0.0.1:0", command, "--limit", size])
                .output()
                .unwrap();
            assert_eq!(output.status.code(), Some(2));
            assert!(output.stdout.is_empty());
            let error = String::from_utf8(output.stderr).unwrap();
            assert!(
                error.contains("invalid value") && error.contains("--limit"),
                "{error}"
            );
        }
    }
}
