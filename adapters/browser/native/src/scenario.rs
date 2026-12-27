use std::collections::BTreeSet;

use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, utf8_percent_encode};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use zeekagent_security::PathTarget;

use crate::{Error, Result, assets};

const ENTRY_QUOTE: &AsciiSet = &NON_ALPHANUMERIC
    .remove(b'/')
    .remove(b'_')
    .remove(b'.')
    .remove(b'-')
    .remove(b'~');

fn preview() -> String {
    "preview".into()
}
fn hidden(value: &String) -> bool {
    value == "preview"
}
fn engine() -> String {
    "chromium".into()
}
fn timeout() -> u16 {
    120
}
fn arguments() -> Value {
    json!({})
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Call {
    tool: String,
    #[serde(default = "arguments")]
    arguments: Value,
    #[serde(default)]
    requirement: String,
}

fn prefix() -> String {
    "/api".into()
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Service {
    pub handoff_id: String,
    pub entry_path: String,
    #[serde(default = "prefix")]
    pub mount: String,
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Request {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    service: Option<Service>,
    entry_path: String,
    input_paths: Vec<String>,
    #[serde(default)]
    calls: Vec<Call>,
    #[serde(default = "preview", skip_serializing_if = "hidden")]
    entry_mode: String,
    #[serde(default = "engine")]
    engine: String,
    #[serde(default = "timeout")]
    timeout_seconds: u16,
}

/// A capability-checked request. There is deliberately no Deserialize impl on
/// this type: no persisted report can be reintroduced as a new page action.
#[derive(Clone, Serialize)]
pub struct Scenario(Request);

pub(crate) fn simple_name(name: &str, length: usize) -> bool {
    let base = name
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end()
        .to_ascii_uppercase();
    let device = ["CON", "AUX", "PRN", "NUL", "CONOUT$", "CONIN$"].contains(&base.as_str())
        || ["COM", "LPT"].iter().any(|prefix| {
            base.strip_prefix(prefix).is_some_and(|v| {
                v.chars().count() == 1 && "123456789\u{b9}\u{b2}\u{b3}".contains(v)
            })
        });
    !name.is_empty()
        && name.chars().count() <= length
        && !device
        && !name.ends_with([' ', '.'])
        && !name
            .chars()
            .any(|c| c.is_control() || "/\\:<>\"|?*".contains(c))
}

fn valid_path(path: &str) -> bool {
    PathTarget::file(path).is_ok() && path.split('/').all(|name| simple_name(name, 255))
}

impl Scenario {
    pub fn parse(value: Value) -> Result<Self> {
        let mut request: Request = serde_json::from_value(value).map_err(|_| Error::Invalid)?;
        if !matches!(request.engine.as_str(), "chromium" | "webkit")
            || (request.engine == "webkit" && request.entry_mode != "preview")
            || !matches!(request.entry_mode.as_str(), "preview" | "file" | "http")
            || !valid_path(&request.entry_path)
            || !(1..=256).contains(&request.input_paths.len())
            || request
                .input_paths
                .iter()
                .any(|s| s != "." && !valid_path(s))
            || !(1..=600).contains(&request.timeout_seconds)
            || request.calls.len() > 128
        {
            return Err(Error::Invalid);
        }
        let mut paths = BTreeSet::new();
        if let Some(service) = &request.service {
            let mount = &service.mount;
            let url = format!("/{}", request.entry_path);
            if request.entry_mode != "http"
                || service.handoff_id.trim().is_empty()
                || service.handoff_id.chars().count() > 200
                || !valid_path(&service.entry_path)
                || !service.entry_path.ends_with(".py")
                || !mount.starts_with('/')
                || mount.len() > 160
                || mount[1..].split('/').any(|s| {
                    s.is_empty()
                        || !s
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
                })
                || url == *mount
                || url.starts_with(&format!("{mount}/"))
                || service.entry_path == request.entry_path
                || !request.input_paths.iter().any(|p| {
                    p == "."
                        || p == &service.entry_path
                        || service.entry_path.starts_with(&format!("{p}/"))
                })
            {
                return Err(Error::Invalid);
            }
        }
        request
            .input_paths
            .retain(|path| paths.insert(path.clone()));
        let url = format!(
            "https://preview.zeek.invalid/{}",
            utf8_percent_encode(&request.entry_path, ENTRY_QUOTE)
        );
        let mut action_count = 0;
        let mut backups = BTreeSet::new();
        let mut downloads = BTreeSet::new();
        for (index, call) in request.calls.iter_mut().enumerate() {
            let tool = call.tool.as_str();
            if request.engine == "webkit"
                && matches!(
                    tool,
                    "browser_tap"
                        | "browser_download"
                        | "browser_upload"
                        | "browser_corrupt_saved_json"
                        | "browser_verify_saved_json"
                )
            {
                return Err(Error::Invalid);
            }
            let args = call.arguments.as_object_mut().ok_or(Error::Invalid)?;
            if call.requirement.chars().count() > 256
                || args
                    .get("filename")
                    .is_some_and(|v| !v.as_str().is_some_and(|s| simple_name(s, 180)))
            {
                return Err(Error::Invalid);
            }
            if tool == "browser_take_screenshot" {
                args.entry("scale").or_insert(json!("css"));
            }
            if !assets::action(tool)?.is_valid(&call.arguments) {
                return Err(Error::Invalid);
            }
            if tool == "browser_navigate" && call.arguments["url"] != url {
                return Err(Error::Invalid);
            }
            action_count += if tool == "browser_press_keys" {
                call.arguments["keys"]
                    .as_array()
                    .ok_or(Error::Invalid)?
                    .len()
            } else {
                1
            };
            if action_count > 128 {
                return Err(Error::Invalid);
            }
            if tool == "browser_download" {
                downloads.insert(index as u64);
            }
            if matches!(tool, "browser_upload" | "browser_corrupt_saved_json")
                && !call.arguments["download_step"]
                    .as_u64()
                    .is_some_and(|idx| downloads.contains(&idx))
            {
                return Err(Error::Invalid);
            }
            if matches!(
                tool,
                "browser_corrupt_saved_json" | "browser_verify_saved_json"
            ) {
                let key = call.arguments["key"].as_str().ok_or(Error::Invalid)?;
                if !(1..=160).contains(&key.chars().count()) {
                    return Err(Error::Invalid);
                }
                if tool == "browser_corrupt_saved_json" {
                    if backups.len() == 8 || !backups.insert(key.to_owned()) {
                        return Err(Error::Invalid);
                    }
                } else if !backups.contains(key) {
                    return Err(Error::Invalid);
                }
            }
        }
        let value = Self(request);
        if !value.declares(value.entry_path())
            || serde_json::to_vec(&value)
                .map_err(|_| Error::Invalid)?
                .len()
                > 24_000
        {
            return Err(Error::Invalid);
        }
        Ok(value)
    }

    pub fn input_paths(&self) -> &[String] {
        &self.0.input_paths
    }
    pub fn is_webkit(&self) -> bool {
        self.0.engine == "webkit"
    }
    pub fn entry_path(&self) -> &str {
        &self.0.entry_path
    }
    pub fn service(&self) -> Option<&Service> {
        self.0.service.as_ref()
    }
    pub(crate) fn call(&self, index: usize) -> Option<(&str, &Value, &str)> {
        self.0
            .calls
            .get(index)
            .map(|c| (c.tool.as_str(), &c.arguments, c.requirement.as_str()))
    }

    pub(crate) fn timeout(&self) -> std::time::Duration {
        std::time::Duration::from_secs(self.0.timeout_seconds.into())
    }

    pub(crate) fn declares(&self, path: &str) -> bool {
        self.input_paths().iter().any(|target| {
            target == "."
                || target == path
                || path
                    .strip_prefix(target)
                    .is_some_and(|s| s.starts_with('/'))
        })
    }

    pub(crate) fn count(&self) -> usize {
        self.0.calls.len() + 1
    }

    pub(crate) fn step(&self, index: usize) -> Result<(&str, &str)> {
        if index == 0 {
            return Ok(("browser_navigate", "Open fixed page"));
        }
        let call = self.0.calls.get(index - 1).ok_or(Error::Conflict)?;
        Ok((&call.tool, &call.requirement))
    }

    pub(crate) fn observed_tap(&self, index: usize, value: &Value) -> bool {
        let Some(pos) = index.checked_sub(1) else {
            return false;
        };
        let Some(call) = self.0.calls.get(pos) else {
            return false;
        };
        if call.tool != "browser_tap"
            || !value["target"]
                .as_str()
                .is_some_and(|v| !v.trim().is_empty())
            || value["target"] != call.arguments["target"]
            || value["browser_step"].as_u64() != Some(pos as u64)
            || value["is_trusted"] != true
            || value["pointer_type"] != "touch"
            || value["contacts"].as_u64() != Some(1)
            || value["events"] != json!(["pointerdown", "touchstart", "pointerup", "touchend"])
        {
            return false;
        }
        let resized = self.0.calls[..pos]
            .iter()
            .rev()
            .find(|step| step.tool == "browser_resize");
        ["width", "height"].iter().all(|&k| {
            let observed = value[format!("viewport_{k}")].as_u64();
            observed.is_some_and(|v| (1..=8192).contains(&v))
                && resized.is_none_or(|step| step.arguments[k].as_u64() == observed)
        })
    }
}
