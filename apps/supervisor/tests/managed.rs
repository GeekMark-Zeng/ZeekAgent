//! Build zeekagent-server in this same profile, then run with --features managed-service-test.
#![cfg(windows)]

mod support;

use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::Path;
use std::time::Duration;

use serde_json::Value;

use support::{Owner, Probe};

fn start() -> (Owner, Probe, SocketAddr) {
    let server = Path::new(env!("CARGO_BIN_EXE_zeekagent-supervisor"))
        .with_file_name("zeekagent-server.exe");
    assert!(
        server.is_file(),
        "Build zeekagent-server in the same profile before running this test."
    );
    let owner = Owner::launch(
        |target| {
            fs::copy(&server, target).unwrap();
        },
        "live-test",
        &"a9".repeat(32),
    );
    let started = owner.message("STUDIO_CHILD_STARTED");
    let ready = owner.message("STUDIO_CORE_READY");
    assert_eq!(started["nonce"], "live-test");
    assert_eq!(started["nonce"], ready["nonce"]);
    assert_eq!(started["pid"], ready["pid"]);
    let probe = Probe::attached(started["pid"].as_u64().unwrap() as u32);
    let endpoint = ready["endpoint"].as_str().unwrap();
    let address = endpoint
        .strip_prefix("http://")
        .unwrap()
        .trim_end_matches('/')
        .parse::<SocketAddr>()
        .unwrap();
    assert!(address.ip().is_loopback());
    (owner, probe, address)
}

fn health(address: SocketAddr) {
    let mut stream = TcpStream::connect_timeout(&address, Duration::from_secs(3)).unwrap();
    stream
        .set_read_timeout(Some(Duration::from_secs(3)))
        .unwrap();
    write!(
        stream,
        "GET /api/v1/health HTTP/1.1\r\nHost: {address}\r\nConnection: close\r\n\r\n"
    )
    .unwrap();
    let mut reply = String::new();
    stream.take(65536).read_to_string(&mut reply).unwrap();
    assert!(reply.starts_with("HTTP/1.1 200 "));
    let response: Value = serde_json::from_str(reply.split_once("\r\n\r\n").unwrap().1).unwrap();
    assert_eq!(response["status"], "ok");
    assert_eq!(response["storage"], "ready");
    assert!(response["service_version"].is_string());
    assert!(response["diagnostics"].is_array());
    assert!(!reply.contains(&"a9".repeat(32)));
}

#[test]
fn ready_means_the_service_can_answer_and_eof_releases_its_listener() {
    let (mut owner, probe, address) = start();
    health(address);
    drop(owner.process.stdin.take());
    assert!(owner.wait().success());
    probe.assert_stopped();
    assert!(TcpStream::connect_timeout(&address, Duration::from_millis(200)).is_err());
    assert!(fs::read_dir(&owner.profile).unwrap().next().is_some());
    owner.assert_private();
}

#[test]
fn a_forced_exit_cannot_leave_the_managed_server_running() {
    let (mut owner, probe, address) = start();
    health(address);
    owner.process.kill().unwrap();
    owner.wait();
    probe.assert_stopped();
    assert!(TcpStream::connect_timeout(&address, Duration::from_millis(200)).is_err());
}

#[test]
fn a_second_owner_cannot_open_the_same_profile_or_stop_the_first_service() {
    let (mut owner, probe, address) = start();
    let mut second = Owner::launch_existing(owner.directory.clone(), "second", &"b9".repeat(32));
    second.message("STUDIO_CHILD_STARTED");
    let error = second.message("STUDIO_CORE_ERROR");
    assert_eq!(error["nonce"], "second");
    assert_eq!(error["reason"], "data_directory_busy");
    assert!(!second.wait().success());
    health(address);
    writeln!(owner.process.stdin.as_mut().unwrap(), "shutdown").unwrap();
    assert!(owner.wait().success());
    probe.assert_stopped();
}
