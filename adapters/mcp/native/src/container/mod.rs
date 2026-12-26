//! Docker-compatible Linux stdio over local Engine sockets. The service
//! never presents the engine socket or a host mount to the tool.
mod engine;
#[cfg(test)]
mod guard;
mod proxy;
mod settings;
mod supervisor;
#[cfg(test)]
mod tests;

use super::{Channel, Error, LIMIT, Pending, Result};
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
        let info = self.request("GET", "/info", None, 200).await?;
        if info["OSType"] != "linux" {
            return Err(Error::Unsupported);
        }
        let path = format!("/images/{}/json", plan.identity.image);
        let image = self.request("GET", &path, None, 200).await?;
        let config = &image["Config"];
        if image["Id"] != plan.identity.image
            || image["Os"] != "linux"
            || config["Labels"]["org.zeekagent.mcp.guard"] != "1"
            || !config["Volumes"].is_null() && config["Volumes"] != json!({})
            || !plan.targets.is_empty() && config["Labels"]["org.zeekagent.mcp.proxy"] != "1"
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
        mut secrets: Zeroizing<Vec<String>>,
        access: Arc<dyn Access>,
    ) -> Result<Box<dyn Channel>> {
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
        let mut cleanup = Cleanup(Some((self.clone(), plan.identity.clone())));
        let path = format!("/containers/create?name={}", plan.identity.environment);
        let response = self
            .request("POST", &path, Some(&plan.definition()), 201)
            .await?;
        let id = response["Id"]
            .as_str()
            .filter(|s| hex_id(s))
            .ok_or(Error::Protocol)?;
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
        if let Some(port) =
            supervisor::populate(&mut control, &inputs, access.as_ref(), routed).await?
        {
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
            "AttachStdin":true,"AttachStdout":true,"AttachStderr":true,"Privileged":false,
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
        let monitor = tokio::spawn(supervisor::renew(
            control,
            plan.settings,
            plan.targets,
            access.clone(),
        ));
        Ok(Box::new(Transport {
            tool,
            access,
            monitor,
            cleanup: Cleanup(cleanup.0.take()),
        }))
    }
}

struct Cleanup(Option<(Engine, Identity)>);

impl Drop for Cleanup {
    fn drop(&mut self) {
        if let Some((engine, owner)) = self.0.take()
            && let Ok(handle) = tokio::runtime::Handle::try_current()
        {
            handle.spawn(async move {
                let _ = engine.remove(&owner).await;
            });
        }
    }
}

struct Transport {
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

impl Channel for Transport {
    fn background(&self) -> bool {
        true
    }
    fn try_receive(&mut self) -> Result<Option<Value>> {
        if !self.available() {
            return Err(Error::Authority);
        }
        self.tool.try_read()
    }
    fn available(&self) -> bool {
        !self.monitor.is_finished()
    }
    fn discover_first(&self) -> bool {
        true
    }
    fn send(&mut self, message: Value) -> Pending<'_, ()> {
        Box::pin(async move {
            self.access.check().await?;
            if self.monitor.is_finished() {
                return Err(Error::Authority);
            }
            self.tool.write(&message).await
        })
    }
    fn receive(&mut self) -> Pending<'_, Value> {
        Box::pin(async move {
            if self.monitor.is_finished() {
                return Err(Error::Authority);
            }
            let result = self.tool.read().await?;
            self.access.check().await?;
            Ok(result)
        })
    }
    fn abort(&mut self) -> Pending<'_, ()> {
        Box::pin(async move {
            self.monitor.abort();
            if let Some((engine, owner)) = &self.cleanup.0 {
                engine.remove(owner).await?;
                self.cleanup.0 = None;
            }
            Ok(())
        })
    }
}
