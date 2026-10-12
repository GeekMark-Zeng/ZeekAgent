#![allow(dead_code)]
pub mod model;
use serde_json::{Value, json};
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
    model: Option<tokio::task::JoinHandle<()>>,
    _directory: tempfile::TempDir,
}
impl Drop for CoreFixture {
    fn drop(&mut self) {
        if let Some(model) = &self.model {
            model.abort();
        }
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
            .env("ZEEK_USER_HOME", directory.path().join("isolated-home"))
            .env("STUDIO_TEST_KEY", "local-test-value")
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
            model: None,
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
    pub async fn start_session(&mut self, workspace_id: Value, message: &str) -> Value {
        if self.model.is_none() {
            let (url, task) =
                model::model_server(std::sync::Arc::new(std::sync::Mutex::new(Vec::new()))).await;
            self.model = Some(task);
            let credential = self.call("createCredential", vec![], Some(json!({"source":"env","kind":"provider_api_key","env_var":"STUDIO_TEST_KEY","write_scope":{"scope":"user"}})), None).await;
            let provider = self.call("createProvider", vec![], Some(json!({"definition":{"name":"Local protocol fixture","protocol":"openai_chat","base_url":url,"credential_ref":credential["id"],"model_profiles":[{"name":"studio-model","context_window_tokens":32768,"max_output_tokens":2048,"vision":false,"tool_calling":true,"structured_output":true,"reasoning":false}]},"write_scope":{"scope":"user"},"enabled":true})), None).await;
            let settings = self.call("getServiceSettings", vec![], None, None).await;
            self.call("patchServiceSettings", vec![], Some(json!({"default_model_ref":format!("{}/studio-model", provider["id"].as_str().unwrap()),"pipeline":{"enabled":false}})), settings["version"].as_u64()).await;
        }
        let started = self.call("createSessionFromMessage", vec![], Some(json!({"workspace_id":workspace_id,"execution_mode":"trusted_local","input":{"content_blocks":[{"type":"text","text":message}]}})), None).await;
        let run = self
            .settled_run(started["run"]["run_id"].as_str().unwrap())
            .await;
        assert_eq!(run["status"], "succeeded", "{run}");
        started["session"].clone()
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
