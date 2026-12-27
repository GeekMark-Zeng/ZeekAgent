//! Execute the offline acceptance oracle only inside a read-only workspace sandbox.
#![forbid(unsafe_code)]

#[cfg(not(windows))]
fn main() {
    eprintln!("Isolated grading requires a Windows host.");
    std::process::exit(1);
}

#[cfg(windows)]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    use std::{
        env,
        path::Path,
        time::{Duration, SystemTime},
    };
    use zeekagent_sandbox::{Access, CommandRequest, Sandbox, StopToken, Toolchain};
    use zeekagent_security::{Authority, Binding, Decision, PermissionLevel};

    let args = env::args().skip(1).collect::<Vec<_>>();
    let (folder, arguments, diagnostic) = match args.as_slice() {
        [flag, folder, script] if flag == "--check" => {
            let approved = Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../../.dev/studio-client/tmp")
                .canonicalize()?;
            let target = Path::new(folder).canonicalize()?;
            if target == approved
                || !target.starts_with(&approved)
                || !script.ends_with(".mjs")
                || script.starts_with('-')
                || script.contains(['/', '\\', ':'])
                || !target.join(script).is_file()
                || target.join(script).canonicalize()?.parent() != Some(target.as_path())
            {
                return Err("Choose an .mjs entry at the root of a staged project in the temporary Studio directory.".into());
            }
            (folder, vec![script.clone()], true)
        }
        [folder, case]
            if case.bytes().all(|c| c.is_ascii_lowercase() || c == b'-') && case.len() <= 32 =>
        {
            (
                folder,
                vec![
                    "--input-type=module".into(),
                    "-e".into(),
                    include_str!("../../scoring/oracle.mjs").into(),
                    case.clone(),
                ],
                false,
            )
        }
        _ => return Err("Expected a disposable evaluation workspace and case name.".into()),
    };
    let broker = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../resources/vendor/mxc/win32-x86_64/wxc-exec.exe")
        .canonicalize()?;
    let installation =
        std::path::PathBuf::from(env::var_os("ProgramFiles").ok_or("Missing ProgramFiles")?)
            .join("nodejs");
    let sandbox = Sandbox::probe(
        &broker,
        [Toolchain {
            name: "node".into(),
            executable: installation.join("node.exe"),
            installation: Some(installation),
        }],
    )?;
    let workspace = sandbox.workspace("evaluation", Path::new(&folder), &[])?;
    let timeout = Duration::from_secs(if diagnostic { 300 } else { 20 });
    let command = workspace.prepare(CommandRequest {
        program: "node".into(),
        arguments,
        cwd: ".".into(),
        access: Access::ReadOnly,
        timeout,
        output_limit: if diagnostic { 1024 * 1024 } else { 64 * 1024 },
    })?;
    let auth = Authority {
        binding: Binding {
            workspace_id: "evaluation".into(),
            session_id: "evaluation".into(),
            run_id: "grader".into(),
            operation_id: "check".into(),
            database_generation: 1,
            run_generation: 1,
            permission_revision: 1,
            lease_token: "local".into(),
        },
        expires_at: SystemTime::now() + timeout + Duration::from_secs(10),
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: vec![],
    };
    let Decision::Allow(grant) = auth.decide(command.action()) else {
        return Err("The evaluation command is not covered by read-only isolation.".into());
    };
    let execution = command.run(grant, &StopToken::default(), |_| Ok(()), || Ok(auth))?;
    let completed = execution
        .stdout
        .split(|v| *v == b'\n')
        .any(|line| line == b"ZEEK_EVAL_COMPLETE");
    let receipt = execution.receipt;
    let mut result = serde_json::json!({
        "passed":receipt.success() && (diagnostic || completed),
        "termination":receipt.termination,
        "exit_code":receipt.exit_code
    });
    if diagnostic {
        result["stdout"] = String::from_utf8_lossy(&execution.stdout)
            .into_owned()
            .into();
        result["stderr"] = String::from_utf8_lossy(&execution.stderr)
            .into_owned()
            .into();
    }
    println!("{result}");
    Ok(())
}
