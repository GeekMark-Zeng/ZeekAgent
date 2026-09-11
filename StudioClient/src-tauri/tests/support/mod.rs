#![allow(dead_code)]
use serde_json::Value;
use std::{
    collections::BTreeMap,
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::Duration,
};
use studio_client::transport::*;
use tokio_util::sync::CancellationToken;

pub struct CoreFixture {
    pub client: CoreClient,
    process: Child,
    _directory: tempfile::TempDir,
}
impl Drop for CoreFixture {
    fn drop(&mut self) {
        let _ = self.process.kill();
        let _ = self.process.wait();
    }
}
impl CoreFixture {
    pub async fn start() -> Self {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
        let python = std::env::var_os("STUDIO_CORE_PYTHON")
            .map(PathBuf::from)
            .unwrap_or_else(|| root.join("CoreService/.venv/Scripts/python.exe"));
        assert!(
            python.is_file(),
            "Set STUDIO_CORE_PYTHON to the installed CoreService interpreter."
        );
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let directory = tempfile::tempdir().unwrap();
        let mut command = Command::new(python);
        command
            .args([
                "-m",
                "zeekagent",
                "--host",
                "127.0.0.1",
                "--port",
                &port.to_string(),
                "--data-dir",
            ])
            .arg(directory.path())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }
        let fixture = Self {
            client: CoreClient::new(&format!("http://127.0.0.1:{port}")).unwrap(),
            process: command.spawn().unwrap(),
            _directory: directory,
        };
        tokio::time::timeout(Duration::from_secs(45), async {
            loop {
                if fixture
                    .client
                    .request(
                        &request("getHealth", vec![], None, None),
                        &CancellationToken::new(),
                    )
                    .await
                    .is_ok()
                {
                    break;
                }
                tokio::time::sleep(Duration::from_millis(250)).await;
            }
        })
        .await
        .expect("CoreService startup");
        fixture
    }
    pub async fn call(
        &self,
        operation: &str,
        path: Vec<(&str, String)>,
        body: Option<Value>,
        version: Option<u64>,
    ) -> Value {
        self.client
            .request(
                &request(operation, path, body, version),
                &CancellationToken::new(),
            )
            .await
            .unwrap_or_else(|error| panic!("{operation}: {error:?}"))
            .data
    }
    pub async fn settled_run(&self, id: &str) -> Value {
        self.settled_after(id, 0).await
    }
    pub async fn settled_after(&self, id: &str, version: u64) -> Value {
        tokio::time::timeout(Duration::from_secs(30), async {
            loop {
                let run = self
                    .call("getRun", vec![("run_id", id.into())], None, None)
                    .await;
                if run["version"].as_u64().unwrap_or(0) > version
                    && [
                        "paused",
                        "waiting_input",
                        "waiting_approval",
                        "succeeded",
                        "failed",
                        "cancelled",
                        "recovery_required",
                    ]
                    .contains(&run["status"].as_str().unwrap_or(""))
                {
                    return run;
                }
                tokio::time::sleep(Duration::from_millis(100)).await;
            }
        })
        .await
        .expect("Run settled")
    }
}
pub fn request(
    operation: &str,
    path: Vec<(&str, String)>,
    body: Option<Value>,
    version: Option<u64>,
) -> ServiceRequest {
    ServiceRequest {
        request_id: uuid::Uuid::new_v4().to_string(),
        operation: operation.into(),
        path: path
            .into_iter()
            .map(|(key, value)| (key.into(), value))
            .collect(),
        query: BTreeMap::new(),
        headers: version
            .map(|version| BTreeMap::from([("If-Match".into(), format!("\"{version}\""))]))
            .unwrap_or_default(),
        body,
    }
}
