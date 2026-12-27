use super::*;
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Limits {
    pub max_connections: u16,
    pub max_transfer_bytes: u64,
    pub idle_timeout_seconds: f64,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            max_connections: 10,
            max_transfer_bytes: 64 * 1024 * 1024,
            idle_timeout_seconds: 30.0,
        }
    }
}

/// Service settings are selected from the user's approved configuration.
/// Neither a server entry nor a workspace may select an engine address.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Settings {
    pub enabled: bool,
    pub image: Option<String>,
    endpoint: Option<String>,
    pub uid: u32,
    pub gid: u32,
    pub memory_bytes: u64,
    pub cpus: f64,
    pub pids_limit: u32,
    pub tmpfs_bytes: u64,
    pub heartbeat_seconds: f64,
    pub lease_seconds: f64,
    pub network_limits: Limits,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            enabled: false,
            image: None,
            endpoint: None,
            uid: 1000,
            gid: 1000,
            memory_bytes: 512 * 1024 * 1024,
            cpus: 1.0,
            pids_limit: 128,
            tmpfs_bytes: 64 * 1024 * 1024,
            heartbeat_seconds: 2.0,
            lease_seconds: 15.0,
            network_limits: Limits::default(),
        }
    }
}

pub(super) fn hex_id(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
}

impl Settings {
    pub fn parse(value: &Value) -> Result<Self> {
        let parsed: Self = serde_json::from_value(value.clone()).map_err(|_| Error::Definition)?;
        parsed.validate()?;
        Ok(parsed)
    }

    pub(super) fn local_endpoint() -> &'static str {
        if cfg!(windows) {
            "npipe:////./pipe/docker_engine"
        } else {
            "unix:///var/run/docker.sock"
        }
    }

    pub(super) fn validate(&self) -> Result<()> {
        if self
            .endpoint
            .as_deref()
            .is_some_and(|v| v != Self::local_endpoint())
            || self
                .image
                .as_deref()
                .is_some_and(|v| !v.strip_prefix("sha256:").is_some_and(hex_id))
            || !(1..=i32::MAX as u32).contains(&self.uid)
            || !(1..=i32::MAX as u32).contains(&self.gid)
            || !(64 * 1024 * 1024..=i64::MAX as u64).contains(&self.memory_bytes)
            || !(1024 * 1024..=self.memory_bytes).contains(&self.tmpfs_bytes)
            || !(1e-9..=64.0).contains(&self.cpus)
            || !(16..=4096).contains(&self.pids_limit)
            || !(1.0..=10.0).contains(&self.heartbeat_seconds)
            || !(5.0..=60.0).contains(&self.lease_seconds)
            || self.lease_seconds < self.heartbeat_seconds * 3.0 + 5.0
            || !(1..=64).contains(&self.network_limits.max_connections)
            || self.network_limits.max_transfer_bytes == 0
            || !(0.001..=3600.0).contains(&self.network_limits.idle_timeout_seconds)
        {
            return Err(Error::Definition);
        }
        Ok(())
    }

    pub fn image(&self) -> Result<&str> {
        self.validate()?;
        self.image
            .as_deref()
            .filter(|_| self.enabled)
            .ok_or(Error::Unsupported)
    }

    pub(super) fn guard_uid(&self) -> u32 {
        if self.uid == 65534 { 65533 } else { 65534 }
    }

    pub fn copy_limit(&self) -> u64 {
        self.memory_bytes / 2
    }

    pub(super) fn heartbeat(&self) -> Duration {
        Duration::from_secs_f64(self.heartbeat_seconds)
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Target {
    pub host: String,
    pub port: u16,
    #[serde(default)]
    pub allow_private: bool,
}

#[derive(Clone)]
pub struct Identity {
    pub owner: String,
    pub operation: String,
    pub environment: String,
    pub image: String,
}

impl Identity {
    pub(super) fn command(&self) -> bool {
        self.environment.starts_with("zeek-cmd-env_")
    }

    pub(super) fn validate(&self) -> Result<()> {
        if !hex_id(&self.owner)
            || !self.image.strip_prefix("sha256:").is_some_and(hex_id)
            || ![
                (
                    &self.environment,
                    if self.command() {
                        "zeek-cmd-env_"
                    } else {
                        "zeek-mcp-env_"
                    },
                ),
                (&self.operation, "operation_"),
            ]
            .iter()
            .all(|(v, prefix)| {
                v.strip_prefix(prefix).is_some_and(|id| {
                    id.len() == 32
                        && id
                            .bytes()
                            .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
                })
            })
        {
            return Err(Error::Authority);
        }
        Ok(())
    }

    pub(super) fn labels(&self) -> Value {
        json!({"zeek.owner":self.owner,"zeek.operation":self.operation,"zeek.environment":self.environment})
    }

    pub(super) fn verify(&self, value: &Value) -> Result<String> {
        self.validate()?;
        let labels = self.labels();
        let id = value["Id"]
            .as_str()
            .filter(|id| hex_id(id))
            .ok_or(Error::Protocol)?;
        if value["Image"] != self.image
            || value["Name"] != format!("/{}", self.environment)
            || labels
                .as_object()
                .unwrap()
                .iter()
                .any(|(key, v)| &value["Config"]["Labels"][key] != v)
        {
            return Err(Error::Authority);
        }
        Ok(id.to_owned())
    }
}

pub(super) const GUARD: &str = "/usr/local/libexec/zeekagent-mcp-guard";

pub struct Plan {
    pub settings: Settings,
    pub identity: Identity,
    pub read_only: bool,
    pub targets: Vec<Target>,
    pub cwd: String,
    pub arguments: Vec<String>,
}

impl Plan {
    pub(super) fn validate(&self) -> Result<()> {
        self.identity.validate()?;
        if self.settings.image()? != self.identity.image
            || self.identity.command() && self.read_only
            || self.arguments.first().is_none_or(|s| s.trim().is_empty())
            || self.arguments.iter().any(|s| s.contains('\0'))
            || !(self.cwd == "/workspace" || self.cwd.starts_with("/workspace/"))
            || self.cwd.contains(['\\', ':', '\0'])
            || self
                .cwd
                .split('/')
                .skip(1)
                .any(|s| matches!(s, "" | "." | ".."))
            || self.targets.len() > 64
        {
            return Err(Error::Definition);
        }
        for (index, target) in self.targets.iter().enumerate() {
            if target.port == 0
                || crate::canonical_host(&target.host)? != target.host
                || self.targets[..index].iter().any(|other| {
                    other.port == target.port
                        && other.host == target.host
                        && other.allow_private != target.allow_private
                })
            {
                return Err(Error::Definition);
            }
        }
        Ok(())
    }

    pub(super) fn definition(&self) -> Value {
        let user = self.settings.guard_uid();
        let group = self.settings.gid;
        let capacity = if self.targets.is_empty() {
            0
        } else {
            self.settings.network_limits.max_connections
        };
        let mode = if self.read_only { "0750" } else { "0770" };
        let workspace = format!(
            "rw,nosuid,nodev,size={},uid={user},gid={group},mode={mode}",
            self.settings.copy_limit()
        );
        let scratch = format!(
            "rw,nosuid,nodev,size={},mode=1777",
            self.settings.tmpfs_bytes
        );
        json!({
            "Image":self.identity.image,"Labels":self.identity.labels(),
            "User":format!("{user}:{group}"),"WorkingDir":"/","Entrypoint":[GUARD],
            "Cmd":[(self.settings.lease_seconds*1000.0).round().to_string(),
                if self.identity.command() { "command".to_owned() } else { self.read_only.to_string() },capacity.to_string()],
            "Tty":false,"OpenStdin":true,"StdinOnce":true,
            "AttachStdin":true,"AttachStdout":true,"AttachStderr":true,"NetworkDisabled":true,
            "Healthcheck":{"Test":["NONE"]},
            "HostConfig":{
                "Init":true,"Privileged":false,"CapDrop":["ALL"],"SecurityOpt":["no-new-privileges:true"],
                "ReadonlyRootfs":true,"NetworkMode":"none","IpcMode":"private","CgroupnsMode":"private",
                "AutoRemove":true,"RestartPolicy":{"Name":"no"},"LogConfig":{"Type":"none","Config":{}},
                "Memory":self.settings.memory_bytes,"MemorySwap":self.settings.memory_bytes,
                "NanoCpus":(self.settings.cpus*1_000_000_000.0) as u64,"PidsLimit":self.settings.pids_limit,
                "Tmpfs":{"/tmp":scratch,"/workspace":workspace}
            }
        })
    }

    pub(super) fn verify_container(&self, actual: &Value, expected: &str) -> Result<()> {
        let config = &actual["Config"];
        let host = &actual["HostConfig"];
        let plan = self.definition();
        if self.identity.verify(actual)? != expected
            || actual["State"]["Running"] != false
            || !self.targets.is_empty() && config["Labels"]["org.zeekagent.mcp.proxy"] != "1"
            || [
                "Image",
                "User",
                "Entrypoint",
                "Cmd",
                "WorkingDir",
                "Tty",
                "OpenStdin",
                "StdinOnce",
            ]
            .iter()
            .any(|key| config[key] != plan[key])
            || [
                "Init",
                "Privileged",
                "ReadonlyRootfs",
                "NetworkMode",
                "IpcMode",
                "CgroupnsMode",
                "AutoRemove",
                "Memory",
                "MemorySwap",
                "NanoCpus",
                "PidsLimit",
                "Tmpfs",
            ]
            .iter()
            .any(|key| host[key] != plan["HostConfig"][key])
            || host["PidMode"]
                .as_str()
                .is_some_and(|pid| !pid.is_empty() && pid != "private")
            || host["CapDrop"] != json!(["ALL"])
            || host["SecurityOpt"] != json!(["no-new-privileges:true"])
            || host["LogConfig"]["Type"] != "none"
            || host["RestartPolicy"]["Name"] != "no"
            || [
                "Binds",
                "VolumesFrom",
                "Devices",
                "DeviceRequests",
                "CapAdd",
                "Mounts",
            ]
            .iter()
            .any(|key| !host[key].is_null() && host[key] != json!([]))
            || actual["Mounts"].as_array().is_none_or(|items| {
                items.iter().any(|mount| {
                    mount["Type"] != "tmpfs"
                        || !matches!(mount["Destination"].as_str(), Some("/workspace" | "/tmp"))
                })
            })
        {
            return Err(Error::Authority);
        }
        Ok(())
    }
}
