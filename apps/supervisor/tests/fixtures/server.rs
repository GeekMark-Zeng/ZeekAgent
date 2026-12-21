//! Native child used only to force shutdown races and inspect the launch boundary.
//! This file is compiled in an isolated temporary directory by the ownership test.

use std::io::{self, BufRead, Write};
use std::process::{Command, Stdio};

fn main() {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    if args == ["--wait"] {
        loop {
            std::thread::park();
        }
    }
    assert_eq!(
        &args[..5],
        ["--host", "127.0.0.1", "--port", "0", "--data-dir"]
    );
    assert_eq!(args[6], "--nonce");
    assert_eq!(args.len(), 8);
    let profile = std::path::Path::new(&args[5]);
    let nonce = &args[7];
    for key in [
        "ZEEK_HOST",
        "ZEEK_PORT",
        "ZEEK_DATA_DIR",
        "ZEEK_ALLOWED_ORIGINS",
    ] {
        assert!(std::env::var_os(key).is_none());
    }
    let mut lines = io::stdin().lock().lines();
    let pair = lines.next().unwrap().unwrap();
    assert_eq!(pair, format!("browser_pair {}", "a9".repeat(32)));
    if nonce == "error" {
        println!(r#"STUDIO_CORE_ERROR {{"nonce":"error","reason":"data_directory_busy"}}"#);
        return;
    }
    let mut child = Command::new(std::env::current_exe().unwrap())
        .arg("--wait")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    std::fs::write(profile.join("descendant.pid"), child.id().to_string()).unwrap();
    let pid = std::process::id();
    println!(
        r#"STUDIO_CORE_READY {{"pid":{pid},"nonce":"{nonce}","endpoint":"http://127.0.0.1:9191"}}"#
    );
    // The owner forwards the validated message only. The second line must never be relayed.
    println!("ignored {pair}");
    io::stdout().flush().unwrap();
    if lines.next().unwrap().unwrap() == "shutdown" {
        std::fs::write(profile.join("stopped"), "graceful").unwrap();
    }
    // The grandchild deliberately outlives the direct server.
    let _ = child.try_wait();
}
