//! Keep the existing Windows read-only process container separate from
//! declarations which need an isolated Linux image and a private mount.
use super::*;
mod binding;
mod launch;
#[cfg(test)]
mod tests;
pub(super) use binding::{admit, refresh_binding, selection, verify};
pub(super) use launch::{launch, prepare, proposal, recover};

fn engine() -> zeekagent_mcp::container::Engine {
    #[cfg(test)]
    if let Ok(peer) = tests::ENGINE.try_with(Clone::clone) {
        return peer;
    }
    zeekagent_mcp::container::Engine::local()
}

pub(super) fn required(config: &Value, workspace: Option<&str>) -> bool {
    config["transport"] == "stdio"
        && config["execution_mode"] == "isolated"
        && (!cfg!(windows)
            || workspace.is_none()
            || !matches!(config["command"].as_str(), Some("node" | "python"))
            || config["cwd"]
                .as_str()
                .is_some_and(|cwd| cwd.starts_with('/') || cwd.contains(':'))
            || config["workspace_access"] == "workspace_full"
            || config["env"].as_object().is_some_and(|v| !v.is_empty())
            || config["network_targets"]
                .as_array()
                .is_some_and(|v| !v.is_empty()))
}

pub(super) fn cwd(config: &Value) -> Result<String> {
    let raw = config["cwd"].as_str().unwrap_or("/workspace");
    let relative = match raw {
        "/workspace" => "",
        _ => raw.strip_prefix("/workspace/").unwrap_or(raw),
    };
    if relative.starts_with('/')
        || relative.contains(['\\', ':', '\0'])
        || relative.split('/').any(|part| part == "..")
    {
        return Err(invalid(
            "Choose an isolated MCP directory within /workspace.",
        ));
    }
    let mut cwd = String::from("/workspace");
    for part in relative
        .split('/')
        .filter(|part| !matches!(*part, "" | "."))
    {
        cwd.push('/');
        cwd.push_str(part);
    }
    Ok(cwd)
}

pub(super) fn unavailable() -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        "Isolated MCP requires a configured local Linux container engine and an installed immutable image.",
    )
}
