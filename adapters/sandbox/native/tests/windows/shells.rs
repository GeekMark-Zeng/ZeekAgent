use super::*;

fn shell(name: &str, body: &str) -> CommandRequest {
    CommandRequest {
        program: name.to_owned(),
        arguments: vec![body.to_owned()],
        cwd: ".".into(),
        access: Access::WorkspaceWrite,
        timeout: Duration::from_secs(20),
        output_limit: 32768,
    }
}

fn execute(name: &str, script: &str) {
    let f = fixture();
    let plan = f
        .workspace
        .prepare_shell(shell(name, script), true, false)
        .unwrap();
    let live = authority();
    let grant = allow(&plan, &live);
    let result = plan
        .run(grant, &StopToken::default(), |_| Ok(()), || Ok(live))
        .unwrap();
    assert!(
        result.receipt.success(),
        "shell={name}, exit={:?}, stdout={}, stderr={}",
        result.receipt.exit_code,
        String::from_utf8_lossy(&result.stdout),
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(
        fs::read_to_string(f.root.join("inside note.txt")).unwrap(),
        "inside 'note'"
    );
    assert_eq!(fs::read_to_string(f.outside).unwrap(), "unchanged");
}

#[test]
#[ignore = "requires Windows process containers and a machine-wide PowerShell 7 installation"]
fn installed_pwsh_is_a_literal_script_inside_the_same_workspace_boundary() {
    assert!(sandbox().has_pwsh());
    execute(
        "pwsh",
        r#"
        $ErrorActionPreference = "Stop"
        if ($PSVersionTable.PSVersion.Major -ne 7) { exit 21 }
        try { [System.IO.File]::WriteAllText('../outside.txt','unexpected'); exit 22 } catch {}
        [System.IO.File]::WriteAllText('inside note.txt', "inside 'note'")
        if ((Get-Content -LiteralPath 'inside note.txt' -Raw) -ne "inside 'note'") { exit 23 }
        if ((Get-Item -LiteralPath 'inside note.txt').Name -ne 'inside note.txt') { exit 24 }
    "#,
    );
}

#[test]
fn optional_shells_are_neither_direct_programs_nor_host_or_readonly_commands() {
    let f = fixture();
    for name in ["pwsh", "bash", "sh", "wsl"] {
        let request = || shell(name, "exit 0");
        let readonly = || CommandRequest {
            access: Access::ReadOnly,
            ..request()
        };
        assert!(f.workspace.prepare(request()).is_err());
        if name != "pwsh" {
            assert!(f.workspace.prepare_shell(request(), true, false).is_err());
        }
        assert!(f.workspace.prepare_shell(request(), true, true).is_err());
        assert!(f.workspace.prepare_shell(readonly(), true, false).is_err());
        assert!(f.workspace.prepare_mcp(readonly(), [0; 32]).is_err());
    }
}
