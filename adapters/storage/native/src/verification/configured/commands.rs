//! Bind each scheduled check to an exact direct invocation. Neither a command
//! string nor an interpreter expression is a configured isolated check.
use super::*;
use zeekagent_security::PathTarget;

fn relative(path: &str) -> bool {
    path == "." || PathTarget::file(path).is_ok()
}

fn program_args(program: &str, args: &[&str]) -> bool {
    let source = |path: &str, extensions: &[&str]| {
        !path.starts_with('-') && relative(path) && extensions.iter().any(|ext| path.ends_with(ext))
    };
    match program {
        "python" => {
            let args = args.strip_prefix(&["-B"]).unwrap_or(args);
            match args {
                ["-m", "unittest" | "json.tool" | "py_compile", ..] => true,
                [path, ..] => source(path, &[".py"]),
                _ => false,
            }
        }
        "node" => {
            let script = |path: &str| source(path, &[".js", ".mjs", ".cjs"]);
            match args {
                ["--test", paths @ ..] => paths.iter().all(|p| script(p)),
                ["--check", path] => script(path),
                [path, ..] => script(path),
                _ => false,
            }
        }
        _ => false,
    }
}

fn normalized(raw: &Value, max: u64) -> Option<Value> {
    let program = raw["program"].as_str()?;
    if !raw["command"].is_null()
        || raw.get("shell").is_some_and(|v| v != "default")
        || raw.as_object()?.keys().any(|k| {
            !matches!(
                k.as_str(),
                "command"
                    | "program"
                    | "argv"
                    | "cwd"
                    | "shell"
                    | "timeout_seconds"
                    | "input_paths"
            )
        })
    {
        return None;
    }
    let args = raw
        .get("argv")?
        .as_array()?
        .iter()
        .map(Value::as_str)
        .collect::<Option<Vec<_>>>()?;
    if args.len() > 256
        || args.iter().any(|s| s.len() > 32768 || s.contains('\0'))
        || !program_args(program, &args)
    {
        return None;
    }
    let cwd = raw.get("cwd").map_or(Some("."), Value::as_str)?;
    if !relative(cwd) {
        return None;
    }
    let paths = if let Some(paths) = raw.get("input_paths") {
        paths
            .as_array()?
            .iter()
            .map(Value::as_str)
            .collect::<Option<Vec<_>>>()?
    } else {
        vec![]
    };
    let paths = if paths.is_empty() { vec!["."] } else { paths };
    if paths.len() > 256
        || paths
            .iter()
            .any(|path| !relative(path) || path.contains(['*', '?', '[', ']']))
        || paths.iter().collect::<BTreeSet<_>>().len() != paths.len()
    {
        return None;
    }
    let timeout = if raw["timeout_seconds"].is_null() {
        max.min(3600)
    } else {
        raw["timeout_seconds"].as_u64()?
    };
    if timeout == 0 || timeout > max.min(3600) {
        return None;
    }
    Some(
        json!({"program":program,"argv":args,"input_paths":paths,"cwd":cwd,"timeout_seconds":timeout}),
    )
}

pub(super) fn target(
    db: &Connection,
    lease: &Lease,
    rule: &Value,
    current: &Value,
) -> Result<Option<Value>> {
    if rule["executor"] != "command"
        || !rule["template_ref"].is_null()
        || !configuration::allowed_tools(db, &lease.configuration)?.contains("run_validation")
    {
        return Ok(None);
    }
    let timeout = |cfg: &Value| cfg["limits"]["tool_timeout_seconds"].as_u64().unwrap_or(0);
    Ok(normalized(
        &rule["command"],
        timeout(&lease.configuration).min(timeout(current)),
    ))
}

/// Called by effect admission and once more on live permit consumption.
pub(crate) fn validate_dispatch(
    db: &Connection,
    lease: &Lease,
    actor: &str,
    name: &str,
    arguments: &Value,
) -> Result<()> {
    let current = settings::read(db)?;
    let frozen = &lease.configuration;
    let before = declarations(frozen)?;
    let live = declarations(&current)?;
    let approved = before.get(name).copied().ok_or_else(conflict)?;
    if !effective::enabled(frozen)
        || !effective::enabled(&current)
        || live.get(name).copied() != Some(approved)
        || approved["enabled"] == false
        || super::super::evidence::actor(db, lease, actor, true)?.role == Role::Developer
        || target(db, lease, approved, &current)?.as_ref() != Some(arguments)
    {
        return Err(conflict());
    }
    Ok(())
}
