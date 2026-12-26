use super::*;
mod commands;
mod egress;
use super::peer::{CONTAINER, EXEC, Fake, TOOL};
use std::{
    path::PathBuf,
    sync::{
        Mutex,
        atomic::{AtomicBool, Ordering},
    },
};
use tokio::io::{AsyncReadExt, AsyncWriteExt, duplex};
fn plan() -> Plan {
    let image = format!("sha256:{CONTAINER}");
    Plan {
        settings: Settings::parse(&json!({"enabled":true,"image":image})).unwrap(),
        identity: Identity {
            owner: EXEC.into(),
            operation: zeekagent_domain::new_id("operation"),
            environment: zeekagent_domain::new_id("zeek-mcp-env"),
            image,
        },
        arguments: vec![TOOL.to_owned(), "sample argument".to_owned()],
        read_only: true,
        cwd: "/workspace".into(),
        targets: vec![],
    }
}

#[test]
fn engine_configuration_never_accepts_a_remote_address_tag_or_privileged_identity() {
    for (key, value) in [
        ("endpoint", json!("tcp://127.0.0.1:2375")),
        ("image", json!("example:latest")),
        ("uid", json!(0)),
        ("gid", json!(0)),
        ("lease_seconds", json!(5)),
        ("enabled", json!("true")),
    ] {
        let mut raw = json!({"enabled":true,"image":format!("sha256:{CONTAINER}")});
        raw[key] = value;
        assert!(Settings::parse(&raw).is_err());
    }
}

#[test]
fn isolated_launch_uses_no_host_mount_direct_network_or_shell() {
    let plan = plan();
    let options = plan.definition();
    assert_eq!(options["Entrypoint"], json!([settings::GUARD]));
    assert!(!options.to_string().contains(TOOL));
    let host = &options["HostConfig"];
    assert_eq!(host["ReadonlyRootfs"], true);
    assert_eq!(host["NetworkMode"], "none");
    assert_eq!(host["CapDrop"], json!(["ALL"]));
    assert_eq!(host["Init"], true);
    assert!(host["Binds"].is_null() && host["Mounts"].is_null());
    assert!(
        host["Tmpfs"]["/workspace"]
            .as_str()
            .unwrap()
            .contains("mode=0750")
    );
    assert_ne!(options["User"], "0:0");
    assert_ne!(
        options["User"],
        format!("{}:{}", plan.settings.uid, plan.settings.gid)
    );
}

struct Scratch(PathBuf);
impl Scratch {
    fn new() -> Self {
        let path = std::env::temp_dir().join(zeekagent_domain::new_id("zeek-guard-test"));
        std::fs::create_dir(&path).unwrap();
        Self(path)
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.0.join("data/marker"));
        let _ = std::fs::remove_dir(self.0.join("data"));
        let _ = std::fs::remove_dir(&self.0);
    }
}

#[test]
fn guard_rejects_a_directory_outside_the_empty_input_tree() {
    let root = Scratch::new();
    let (tx, rx) = std::sync::mpsc::channel();
    tx.send(format!("D {}", hex::encode("../outside"))).unwrap();
    let result = guard::serve(
        &rx,
        std::io::sink(),
        &root.0,
        Duration::from_secs(1),
        guard::Mode::ReadOnly,
        0,
    );
    assert_eq!(result.unwrap_err().kind(), std::io::ErrorKind::InvalidData);
}

#[test]
fn guard_stops_when_the_owner_keeps_stdin_open_but_fails_to_renew() {
    let root = Scratch::new();
    let (tx, rx) = std::sync::mpsc::channel();
    tx.send("READY".to_owned()).unwrap();
    tx.send("PING".to_owned()).unwrap();
    let result = guard::serve(
        &rx,
        std::io::sink(),
        &root.0,
        Duration::from_millis(25),
        guard::Mode::ReadOnly,
        0,
    );
    assert_eq!(result.unwrap_err().kind(), std::io::ErrorKind::TimedOut);
}

struct Policy(AtomicBool);
impl Access for Policy {
    fn check(&self) -> Pending<'_, ()> {
        Box::pin(async {
            if self.0.load(Ordering::Acquire) {
                Ok(())
            } else {
                Err(Error::Authority)
            }
        })
    }
    fn read<'a>(&'a self, _file: &'a File) -> Pending<'a, Vec<u8>> {
        Box::pin(async { Ok(b"sample".to_vec()) })
    }
}

#[tokio::test]
async fn requested_egress_requires_the_selected_image_to_supply_the_proxy() {
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let mut plan = plan();
    plan.targets.push(Target {
        host: "example.invalid".into(),
        port: 443,
        allow_private: false,
    });
    assert_eq!(engine.probe(&plan).await, Err(Error::Unsupported));
    fake.0.lock().unwrap().proxy = true;
    assert_eq!(engine.probe(&plan).await, Ok(()));
    assert_eq!(plan.definition()["HostConfig"]["NetworkMode"], "none");
    assert_eq!(plan.definition()["Cmd"][2], "10");
    assert!(fake.0.lock().unwrap().definition.is_none());
}

#[tokio::test]
async fn the_synthetic_engine_requires_the_same_owner_for_start_and_cleanup() {
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    fake.0.lock().unwrap().owner_changed = true;
    let plan = plan();
    let identity = plan.identity.clone();
    let access = Arc::new(Policy(AtomicBool::new(true)));
    let inputs = Inputs {
        schema_version: 1,
        ..Default::default()
    };
    let launch = engine
        .start(plan, inputs, Zeroizing::new(vec![]), access)
        .await;
    assert!(matches!(launch, Err(Error::Authority)));
    assert_eq!(engine.remove(&identity).await, Err(Error::Authority));
    let state = fake.0.lock().unwrap();
    assert!(
        state
            .requests
            .iter()
            .all(|s| !s.ends_with("/start") && !s.contains("?force="))
    );
}

#[tokio::test]
async fn the_synthetic_engine_materializes_only_verified_inputs_and_rechecks_the_session() {
    use sha2::{Digest, Sha256};
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let policy = Arc::new(Policy(AtomicBool::new(true)));
    let plan = plan();
    let inputs = Inputs {
        schema_version: 1,
        directories: vec!["data".into()],
        files: vec![File {
            path: "data/marker".into(),
            byte_length: 6,
            executable: false,
            digest: format!("sha256:{}", hex::encode(Sha256::digest(b"sample"))),
        }],
    };
    engine.probe(&plan).await.unwrap();
    let env = Zeroizing::new(vec!["LABEL=only-for-the-child".into()]);
    let mut tool = engine
        .start(plan, inputs, env, policy.clone())
        .await
        .unwrap();
    tool.send(json!({"id":7})).await.unwrap();
    assert_eq!(tool.receive().await.unwrap()["id"], 7);
    policy.0.store(false, Ordering::Release);
    assert_eq!(tool.send(json!({"id":8})).await, Err(Error::Authority));
    tool.abort().await.unwrap();
    let state = fake.0.lock().unwrap();
    assert_eq!(state.control[2], format!("B {}", hex::encode("sample")));
    assert_eq!(state.tool, vec![json!({"id":7})]);
    assert_eq!(
        state
            .requests
            .iter()
            .filter(|s| s.contains("?force="))
            .count(),
        1
    );
}

#[tokio::test]
async fn idle_stdio_preserves_split_frame_headers_and_payloads_without_a_request() {
    let fake = Fake::default();
    fake.0.lock().unwrap().idle = true;
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let policy = Arc::new(Policy(AtomicBool::new(true)));
    let inputs = Inputs {
        schema_version: 1,
        ..Default::default()
    };
    let env = Zeroizing::new(vec!["LABEL=only-for-the-child".into()]);
    let mut tool = engine.start(plan(), inputs, env, policy).await.unwrap();
    let notice = tokio::time::timeout(Duration::from_secs(1), async {
        loop {
            if let Some(value) = tool.try_receive().unwrap() {
                return value;
            }
            tokio::time::sleep(Duration::from_millis(2)).await;
        }
    })
    .await
    .unwrap();
    assert_eq!(notice["method"], "notifications/tools/list_changed");
    assert!(fake.0.lock().unwrap().tool.is_empty());
    tool.abort().await.unwrap();
}
