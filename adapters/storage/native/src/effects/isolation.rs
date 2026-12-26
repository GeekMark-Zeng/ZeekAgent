//! A Linux command holds a write lease for its working copy. Its typed
//! admission cannot be substituted by a local executable or an MCP grant.
mod network;
mod recovery;
pub use recovery::reclaim;

use super::{Admission, Dispatch, digest};
use crate::{
    Call, Error, Result, configuration,
    execution::{self, Lease},
};
use rusqlite::Connection;
use serde_json::{Value, json};
use std::{collections::BTreeMap, time::Duration};
use zeekagent_containers::{CommandLimits, Identity, Plan, Settings, Target, canonical_host};
use zeekagent_security::{Effect, FileScope, PermissionLevel, ProposedAction, Targets};

fn denied() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The isolated command has no current container authorization.",
    )
}

fn invalid() -> Error {
    Error::new(
        422,
        "invalid_request",
        "Use one Linux program with arguments or an sh or bash command and a relative directory.",
    )
}

fn required<'a>(value: &'a Value, name: &str) -> Result<&'a str> {
    value[name]
        .as_str()
        .filter(|v| !v.is_empty())
        .ok_or_else(denied)
}

fn check_owner(db: &Connection, lease: &Lease, actor: &str) -> Result<()> {
    let config = &lease.configuration;
    let invocation = execution::get_invocation(db, actor)?;
    if lease.workspace_id.is_none()
        || lease.working_copy_id.is_none()
        || !lease.run["execution_limit"].is_null()
        || !config["execution_limit"].is_null()
        || !config["workflow"].is_null()
        || !lease.run["workflow_version_id"].is_null()
        || !config["mandate"].is_null()
        || !config["historical_boundary"].is_null()
        || !config["replay_preview_id"].is_null()
        || config["agent_binding"]["definition"]["type"] != "main"
        || !matches!(
            config["agent_binding"]["definition"]["permission"].as_str(),
            Some("full" | "workspace_full")
        )
        || !configuration::allowed_tools(db, config)?.contains("run_shell")
        || invocation["run_id"] != lease.run_id
        || invocation["generation"] != lease.generation
        || invocation["kind"] != "main_agent"
        || invocation["status"] != "running"
        || !invocation["parent_id"].is_null()
        || !invocation["task_id"].is_null()
        || execution::live_permission(db, lease)? < PermissionLevel::WorkspaceFull
    {
        return Err(denied());
    }
    Ok(())
}

fn timeout(cfg: &Value, args: &Value) -> Result<u64> {
    let max = cfg["limits"]["tool_timeout_seconds"]
        .as_u64()
        .ok_or_else(denied)?
        .min(3600);
    let seconds = args
        .get("timeout_seconds")
        .map_or(Some(max), Value::as_u64)
        .filter(|v| *v > 0 && *v <= max)
        .ok_or_else(invalid)?;
    Ok(seconds)
}

/// Validate the principal and argument shapes before probing the local
/// engine or materializing any files. Admission repeats this inside the writer.
pub fn preflight(db: &Connection, lease: &Lease, actor: &str, args: &Value) -> Result<()> {
    check_owner(db, lease, actor)?;
    command(args)?;
    timeout(&lease.configuration, args)?;
    Ok(())
}

fn command(args: &Value) -> Result<(Vec<String>, String, Vec<Target>)> {
    let object = args.as_object().ok_or_else(invalid)?;
    if object.keys().any(|k| {
        !matches!(
            k.as_str(),
            "program"
                | "argv"
                | "command"
                | "shell"
                | "cwd"
                | "timeout_seconds"
                | "background"
                | "network_targets"
        )
    }) || object.get("background").is_some_and(|v| !v.is_boolean())
    {
        return Err(invalid());
    }
    let mut argv: Vec<String> =
        serde_json::from_value(args.get("argv").cloned().unwrap_or_else(|| json!([])))
            .map_err(|_| invalid())?;
    let shell = args
        .get("shell")
        .map_or(Some("default"), Value::as_str)
        .ok_or_else(invalid)?;
    match (object.get("program"), object.get("command")) {
        (Some(Value::String(binary)), None) if shell == "default" && argv.len() <= 256 => {
            argv.insert(0, binary.clone())
        }
        (None, Some(Value::String(script))) if argv.is_empty() && !script.trim().is_empty() => {
            let program = match shell {
                "default" | "sh" => "/bin/sh",
                "bash" => "/bin/bash",
                _ => return Err(invalid()),
            };
            argv = vec![program.to_owned(), "-c".to_owned(), script.clone()]
        }
        _ => return Err(invalid()),
    }
    if argv[0].trim().is_empty()
        || argv.iter().any(|v| v.contains('\0'))
        || argv.iter().map(String::len).sum::<usize>() > 131_072
    {
        return Err(invalid());
    }
    let relative = object
        .get("cwd")
        .map_or(Some("."), Value::as_str)
        .ok_or_else(invalid)?;
    let mut cwd = "/workspace".to_owned();
    for part in relative.split('/') {
        if part == "." {
            continue;
        }
        if matches!(part, "" | "..")
            || part.contains(['\\', ':', '\0'])
            || part.eq_ignore_ascii_case(".git")
            || part.eq_ignore_ascii_case(".zeek")
        {
            return Err(invalid());
        }
        cwd.push('/');
        cwd.push_str(part);
    }
    let declared: Vec<Target> = serde_json::from_value(
        args.get("network_targets")
            .cloned()
            .unwrap_or_else(|| json!([])),
    )
    .map_err(|_| invalid())?;
    if declared.len() > 64 || cwd.len() > 4096 {
        return Err(invalid());
    }
    let mut targets = Vec::new();
    let mut seen = BTreeMap::new();
    for mut item in declared {
        if item.port == 0 || item.host.len() > 253 {
            return Err(invalid());
        }
        item.host = canonical_host(&item.host).map_err(|_| invalid())?;
        match seen.insert((item.host.clone(), item.port), item.allow_private) {
            None => targets.push(item),
            Some(previous) if previous != item.allow_private => return Err(invalid()),
            Some(_) => (),
        }
    }
    Ok((argv, cwd, targets))
}

pub struct Prepared {
    pub proposal: ProposedAction,
    pub target: Value,
    pub context: Value,
    pub limits: CommandLimits,
    settings: Settings,
    argv: Vec<String>,
    cwd: String,
    network: Vec<Target>,
}

fn owner_id(epoch: &str, session: &str) -> Result<String> {
    Ok(digest(&json!(["command-owner/1", epoch, session]))?[7..].to_owned())
}

fn environment_id(
    epoch: &str,
    run: &str,
    generation: i64,
    actor: &str,
    key: &str,
) -> Result<String> {
    let id = digest(&json!([epoch, run, generation, actor, key]))?;
    Ok(format!("zeek-cmd-env_{}", &id[7..39]))
}

impl Prepared {
    pub fn plan(&self, lease: &Lease, op: &str) -> Result<Plan> {
        Ok(Plan {
            settings: self.settings.clone(),
            identity: Identity {
                owner: owner_id(&lease.epoch, &lease.session_id)?,
                operation: op.into(),
                environment: required(&self.context, "environment_id")?.to_owned(),
                image: self.settings.image().map_err(|_| denied())?.into(),
            },
            read_only: false,
            targets: self.network.clone(),
            cwd: self.cwd.clone(),
            arguments: self.argv.clone(),
        })
    }
}

pub fn prepare(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    key: &str,
    args: &Value,
    manifest: &str,
) -> Result<Prepared> {
    check_owner(db, lease, actor)?;
    let settings = configuration::container_settings(db, lease)?;
    let (argv, cwd, network) = command(args)?;
    let cfg = &lease.configuration;
    let image = settings.image().map_err(|_| denied())?;
    if !manifest
        .strip_prefix("sha256:")
        .is_some_and(|v| v.len() == 64 && v.bytes().all(|b| b.is_ascii_hexdigit()))
    {
        return Err(invalid());
    }
    let option = |field: &str| {
        cfg["working_copies"][field]
            .as_u64()
            .filter(|v| *v > 0)
            .ok_or_else(denied)
    };
    let seconds = timeout(cfg, args)?;
    let limits = CommandLimits {
        timeout: Duration::from_secs(seconds),
        max_output: 16 * 1024 * 1024,
        max_bytes: settings
            .copy_limit()
            .min(256 * 1024 * 1024)
            .min(option("max_total_bytes")?),
        max_file_bytes: option("max_file_bytes")?.min(64 * 1024 * 1024),
        max_files: option("max_files")?.min(100_000) as usize,
    };
    let environment = environment_id(&lease.epoch, &lease.run_id, lease.generation, actor, key)?;
    let context = json!({"mode":"isolated","working_copy_id":lease.working_copy_id,
        "sandbox_digest":cfg["sandbox_digest"],"environment_id":environment,
        "manifest_digest":manifest,"container_copy_limit":limits.max_bytes});
    let target =
        json!({"workspace_id":lease.workspace_id,"image":image,"cwd":cwd,"program":argv[0]});
    let id = digest(&json!([
        "container-command/1",
        context,
        target,
        args,
        argv,
        network,
        seconds
    ]))?;
    let fingerprint = hex::decode(&id[7..])
        .map_err(|_| invalid())?
        .try_into()
        .map_err(|_| invalid())?;
    let proposal = ProposedAction {
        workspace_id: lease.workspace_id.clone().ok_or_else(denied)?,
        tool: "run_shell".into(),
        effect: Effect::ContainerCommand,
        targets: Targets::AllInside,
        high_risk: false,
        fingerprint,
    };
    Ok(Prepared {
        proposal,
        target,
        context,
        settings,
        limits,
        argv,
        cwd,
        network,
    })
}

pub(super) fn authorize(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    dispatch: &Dispatch<'_>,
    scope: &FileScope,
    action: &mut Value,
) -> Result<Option<Admission>> {
    if dispatch.read_only
        || dispatch.reusable
        || *scope != FileScope::default()
        || dispatch.context["mode"] != "isolated"
        || !dispatch.context["candidate_task_id"].is_null()
    {
        return Err(denied());
    }
    let expected = prepare(
        db,
        lease,
        dispatch.invocation,
        dispatch.key,
        &dispatch.arguments,
        required(&dispatch.context, "manifest_digest")?,
    )?;
    if *dispatch.proposal != expected.proposal
        || dispatch.target != expected.target
        || dispatch.context != expected.context
    {
        return Err(denied());
    }
    action["kind"] = "container_command".into();
    action["execution_scope"] = "container".into();
    action["resolved_cwd"] = json!(expected.cwd);
    action["argv"] = json!(expected.argv);
    network::request(db, req, lease, dispatch, &expected.network, action)
}

pub(super) fn current(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &Value,
    key: &str,
) -> Result<()> {
    let action = &op["normalized_action"];
    if action["kind"] != "container_command" {
        return Ok(());
    }
    let expected = prepare(
        db,
        lease,
        required(op, "invocation_id")?,
        key,
        &action["arguments"],
        required(&op["execution_context"], "manifest_digest")?,
    )?;
    if action["tool"] != "run_command"
        || action["adapter"] != "run_shell"
        || action["execution_scope"] != "container"
        || action["read_only_actor"] != false
        || action["request_digest"]
            != format!("sha256:{}", hex::encode(expected.proposal.fingerprint))
        || action["argv"] != json!(expected.argv)
        || action["resolved_cwd"] != expected.cwd
        || expected.target != op["target"]
        || expected.context != op["execution_context"]
    {
        return Err(denied());
    }
    network::verify(db, req, lease, op, &expected.network)
}
