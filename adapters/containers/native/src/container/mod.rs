//! Docker-compatible Linux stdio over local Engine sockets. The service
//! never presents the engine socket or a host mount to the tool.
mod command;
mod engine;
#[cfg(any(test, feature = "maintenance"))]
mod maintenance;
pub use command::{CommandExit, CommandLimits, ExitReason, WorkspaceOutput};
#[cfg(any(test, feature = "maintenance"))]
pub use maintenance::ImageSelection;
#[cfg(test)]
mod guard;
#[cfg(any(test, feature = "test-engine"))]
pub mod peer;
mod proxy;
mod settings;
mod supervisor;
#[cfg(test)]
mod tests;

use super::{Error, LIMIT, Pending, Result};
use engine::Stream;
pub use engine::{Connector, Engine, Pipe};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use settings::hex_id;
pub use settings::{Identity, Limits, Plan, Settings, Target};
use std::{sync::Arc, time::Duration};
use zeroize::{Zeroize, Zeroizing};

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct File {
    pub path: String,
    pub digest: String,
    pub byte_length: u64,
    pub executable: bool,
}

#[derive(Clone, Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Inputs {
    pub schema_version: u64,
    pub directories: Vec<String>,
    pub files: Vec<File>,
}

impl Inputs {
    pub fn validate(&self, settings: &Settings, cwd: &str) -> Result<()> {
        let mut paths = std::collections::BTreeSet::new();
        let mut total = 0u64;
        if self.schema_version != 1
            || self.directories.len() > 100_000
            || self.files.len() > 100_000
        {
            return Err(Error::Limit);
        }
        let mut insert = |path: &str| {
            if path.len() > 4096
                || path.contains(['\\', ':', '\0'])
                || path.split('/').any(|item| {
                    matches!(item, "" | "." | "..")
                        || item.eq_ignore_ascii_case(".git")
                        || item.eq_ignore_ascii_case(".zeek")
                })
                || !paths.insert(path.to_lowercase())
            {
                return Err(Error::Authority);
            }
            Ok(())
        };
        let mut found = cwd == "/workspace";
        for dir in &self.directories {
            insert(dir)?;
            found |= cwd.strip_prefix("/workspace/") == Some(dir.as_str());
        }
        if !found {
            return Err(Error::Definition);
        }
        for file in &self.files {
            insert(&file.path)?;
            total = total.checked_add(file.byte_length).ok_or(Error::Limit)?;
            if file.byte_length > 64 * 1024 * 1024
                || total > settings.copy_limit()
                || !file.digest.strip_prefix("sha256:").is_some_and(hex_id)
            {
                return Err(Error::Limit);
            }
        }
        Ok(())
    }
}

/// The host rechecks the same job, session and immutable source at each
/// dispatch and renewal. File references refer to verified snapshot blobs.
pub trait Access: Send + Sync {
    fn check(&self) -> Pending<'_, ()>;
    fn read<'a>(&'a self, file: &'a File) -> Pending<'a, Vec<u8>>;
    fn connect<'a>(&'a self, _target: &'a Target) -> Pending<'a, Box<dyn Pipe>> {
        Box::pin(async { Err(Error::Unsupported) })
    }
}

impl Engine {
    pub async fn probe(&self, plan: &Plan) -> Result<()> {
        plan.validate()?;
        self.image(
            &plan.settings,
            plan.identity.command(),
            !plan.targets.is_empty(),
        )
        .await
    }

    pub async fn command_image(&self, settings: &Settings, routed: bool) -> Result<()> {
        self.image(settings, true, routed).await
    }

    async fn image(&self, settings: &Settings, command: bool, routed: bool) -> Result<()> {
        let image_id = settings.image()?;
        self.require_linux().await?;
        let path = format!("/images/{image_id}/json");
        let image = self.request("GET", &path, None, 200).await?;
        Self::check_image(&image, image_id, command, routed)
    }

    async fn require_linux(&self) -> Result<()> {
        let info = self.request("GET", "/info", None, 200).await?;
        if info["OSType"] != "linux" {
            return Err(Error::Unsupported);
        }
        Ok(())
    }

    fn check_image(image: &Value, image_id: &str, command: bool, routed: bool) -> Result<()> {
        let config = &image["Config"];
        if image["Id"] != image_id
            || image["Os"] != "linux"
            || config["Labels"]["org.zeekagent.mcp.guard"] != "1"
            || command && config["Labels"]["org.zeekagent.command.guard"] != "1"
            || !config["Volumes"].is_null() && config["Volumes"] != json!({})
            || routed && config["Labels"]["org.zeekagent.mcp.proxy"] != "1"
        {
            return Err(Error::Unsupported);
        }
        Ok(())
    }

    pub async fn remove(&self, owner: &Identity) -> Result<()> {
        owner.validate()?;
        let path = format!("/containers/{}/json", owner.environment);
        let actual = self.request("GET", &path, None, 200).await?;
        if actual.is_null() {
            return Ok(());
        }
        let id = owner.verify(&actual)?;
        self.request(
            "DELETE",
            &format!("/containers/{id}?force=true&v=false"),
            None,
            204,
        )
        .await?;
        Ok(())
    }

    pub async fn start(
        &self,
        plan: Plan,
        inputs: Inputs,
        secrets: Zeroizing<Vec<String>>,
        access: Arc<dyn Access>,
    ) -> Result<Transport> {
        if plan.identity.command() {
            return Err(Error::Authority);
        }
        let mut cleanup = Cleanup::default();
        let Started { tool, control, .. } = self
            .spawn(&plan, &inputs, secrets, access.as_ref(), &mut cleanup)
            .await?;
        let monitor = tokio::spawn(supervisor::renew(
            control,
            plan.settings,
            plan.targets,
            access.clone(),
        ));
        Ok(Transport {
            tool,
            access,
            monitor,
            cleanup,
        })
    }

    async fn spawn(
        &self,
        plan: &Plan,
        inputs: &Inputs,
        mut secrets: Zeroizing<Vec<String>>,
        access: &dyn Access,
        cleanup: &mut Cleanup,
    ) -> Result<Started> {
        plan.validate()?;
        inputs.validate(&plan.settings, &plan.cwd)?;
        let routed = !plan.targets.is_empty();
        if routed
            && secrets.iter().any(|item| {
                let name = item
                    .split('=')
                    .next()
                    .unwrap_or_default()
                    .to_ascii_uppercase();
                matches!(
                    name.as_str(),
                    "HTTP_PROXY" | "HTTPS_PROXY" | "ALL_PROXY" | "NO_PROXY"
                )
            })
        {
            return Err(Error::Definition);
        }
        access.check().await?;
        cleanup.pending = Some((self.clone(), plan.identity.clone()));
        let path = format!("/containers/create?name={}", plan.identity.environment);
        let response = self
            .request("POST", &path, Some(&plan.definition()), 201)
            .await?;
        let id = response["Id"]
            .as_str()
            .filter(|s| hex_id(s))
            .ok_or(Error::Protocol)?;
        cleanup.confirmed = true;
        if !response["Warnings"].is_null() && response["Warnings"] != json!([]) {
            return Err(Error::Authority);
        }
        let base = format!("/containers/{id}");
        let actual = self
            .request("GET", &format!("{base}/json"), None, 200)
            .await?;
        plan.verify_container(&actual, id)?;
        access.check().await?;
        let attach = format!("{base}/attach?stdin=1&stdout=1&stderr=1&stream=1&logs=0");
        let mut control = self.attach(&attach, None).await?;
        access.check().await?;
        self.request("POST", &format!("{base}/start"), None, 204)
            .await?;
        if let Some(port) = supervisor::populate(&mut control, inputs, access, routed).await? {
            for name in [
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "ALL_PROXY",
                "http_proxy",
                "https_proxy",
                "all_proxy",
            ] {
                secrets.push(format!("{name}=http://127.0.0.1:{port}"));
            }
            secrets.extend(["NO_PROXY=".into(), "no_proxy=".into()]);
        }
        access.check().await?;
        let mut request = json!({
            "AttachStdin":!plan.identity.command(),"AttachStdout":true,"AttachStderr":true,"Privileged":false,
            "Tty":false,"WorkingDir":plan.cwd,"Cmd":plan.arguments,
            "User":format!("{}:{}",plan.settings.uid,plan.settings.gid),"Env":&*secrets
        });
        let exec = self
            .request("POST", &format!("{base}/exec"), Some(&request), 201)
            .await;
        for value in request["Env"].as_array_mut().unwrap() {
            if let Value::String(value) = value {
                value.zeroize();
            }
        }
        drop(secrets);
        let exec = exec?;
        let exec_id = exec["Id"]
            .as_str()
            .filter(|s| hex_id(s))
            .ok_or(Error::Protocol)?;
        access.check().await?;
        let body = json!({"Detach":false,"Tty":false});
        let tool = self
            .attach(&format!("/exec/{exec_id}/start"), Some(&body))
            .await?;
        Ok(Started {
            tool,
            control,
            container_id: id.to_owned(),
            exec_id: exec_id.to_owned(),
        })
    }
}

struct Started {
    tool: Stream,
    control: Stream,
    container_id: String,
    exec_id: String,
}

#[derive(Default)]
struct Cleanup {
    pending: Option<(Engine, Identity)>,
    confirmed: bool,
}

impl Cleanup {
    async fn finish(&mut self) -> Result<()> {
        if let Some((engine, owner)) = &self.pending {
            engine.remove(owner).await?;
            self.pending = None;
            if !self.confirmed {
                // Absence does not rule out an outstanding create request.
                return Err(Error::Transport);
            }
        }
        Ok(())
    }
}

impl Drop for Cleanup {
    fn drop(&mut self) {
        if let Some((engine, owner)) = self.pending.take()
            && let Ok(handle) = tokio::runtime::Handle::try_current()
        {
            handle.spawn(async move {
                let _ = engine.remove(&owner).await;
            });
        }
    }
}

pub struct Transport {
    tool: Stream,
    access: Arc<dyn Access>,
    monitor: tokio::task::JoinHandle<Result<()>>,
    cleanup: Cleanup,
}

impl Drop for Transport {
    fn drop(&mut self) {
        self.monitor.abort();
    }
}

impl Transport {
    pub fn try_receive(&mut self) -> Result<Option<Value>> {
        if !self.available() {
            return Err(Error::Authority);
        }
        self.tool.try_read()
    }
    pub fn available(&self) -> bool {
        !self.monitor.is_finished()
    }
    pub fn send(&mut self, message: Value) -> Pending<'_, ()> {
        Box::pin(async move {
            self.access.check().await?;
            if self.monitor.is_finished() {
                return Err(Error::Authority);
            }
            self.tool.write(&message).await
        })
    }
    pub fn receive(&mut self) -> Pending<'_, Value> {
        Box::pin(async move {
            if self.monitor.is_finished() {
                return Err(Error::Authority);
            }
            let result = self.tool.read().await?;
            self.access.check().await?;
            Ok(result)
        })
    }
    pub fn abort(&mut self) -> Pending<'_, ()> {
        Box::pin(async move {
            self.monitor.abort();
            self.cleanup.finish().await
        })
    }
}
