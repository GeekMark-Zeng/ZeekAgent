use super::*;

fn call_script() -> Request {
    Request {
        name: "run_shell".into(),
        arguments: json!({"shell":"pwsh","command":"[System.IO.File]::WriteAllText('version.txt', [string]$PSVersionTable.PSVersion.Major)"}),
    }
}

fn job(owner: Arc<Lease>, actor: &str, public: &str) -> Job {
    Job {
        owner,
        invocation: actor.into(),
        key: "shell_check".into(),
        public_call: Some(("call_1".into(), public.into())),
        suite_source: None,
        read_only: false,
    }
}

#[tokio::test]
async fn restored_and_restricted_calls_cannot_acquire_an_optional_local_shell() {
    let project = tempfile::tempdir().unwrap();
    fixture::run(
        Some(project.path()),
        "workspace_full",
        async |host, owner, actor| {
            for (field, value) in [
                ("historical_boundary", json!({"approval_key":"shell_check"})),
                ("replay_preview_id", json!("preview")),
                ("harness", json!({"mode":"sim"})),
                ("execution_mode", json!("isolated")),
            ] {
                let mut restored = owner.as_ref().clone();
                restored.configuration[field] = value;
                let pending = job(Arc::new(restored), actor, "run_shell");
                assert!(matches!(
                    host.dispatch(pending, call_script(), &Cancellation::new())
                        .await?,
                    Progress::Skip(_)
                ));
            }
            for name in ["run", "run_validation"] {
                let pending = job(owner.clone(), actor, name);
                assert!(matches!(
                    host.dispatch(pending, call_script(), &Cancellation::new())
                        .await?,
                    Progress::Skip(_)
                ));
            }
            let mut escalated = call_script();
            escalated.arguments["sandbox_permissions"] = json!("require_escalated");
            escalated.arguments["justification"] = json!("host requested");
            let pending = job(owner.clone(), actor, "run_shell");
            assert!(matches!(
                host.dispatch(pending, escalated, &Cancellation::new())
                    .await?,
                Progress::Skip(_)
            ));
            assert!(!project.path().join("version.txt").exists());
            Ok(())
        },
    )
    .await;
}

#[tokio::test]
#[ignore = "requires the fixed Windows PowerShell 7 installation and process containers"]
async fn explicit_local_pwsh_flows_through_the_current_tool_surface_and_receipt() {
    let project = tempfile::tempdir().unwrap();
    fixture::run_with_harness(
        Some(project.path()),
        "workspace_full",
        "trusted_local",
        Some("standard"),
        async |fixture, owner, actor| {
            let (host, _signal) = super::readiness::host(fixture.store.clone())?;
            let cursor = Cursor::start(&owner.run_id, owner.generation, actor, true).unwrap();
            let frame = Frame {
                issued: None,
                owner: owner.clone(),
                invocation: actor.into(),
                cursor,
            };
            let (access, _) = host.access(&frame).await?;
            assert!(access.workspace && access.command && access.can_write && !access.single);
            assert!(
                access
                    .local_programs
                    .as_ref()
                    .is_some_and(|programs| programs.pwsh)
            );
            let surface = access.tools(&frame.cursor).all_authorized();
            let script = call_script();
            let call = ToolCall {
                call_id: "call_1".into(),
                name: script.name,
                arguments: script.arguments.as_object().unwrap().clone(),
            };
            let request = surface.resolve(&call).expect("enabled registered script");
            let pending = job(owner.clone(), actor, "run_shell");
            let progress = host
                .dispatch(pending, request, &Cancellation::new())
                .await?;
            let result = match progress {
                Progress::Finished(receipt) => receipt,
                Progress::Skip(response) => panic!("skipped: {}", response.value),
                _ => panic!("expected one contained foreground command"),
            };
            let req = super::call(&host.store, "completeShell");
            let outcome = host
                .store
                .write(move |db| result.settle(db, &req, &owner))
                .await?
                .unwrap();
            assert!(!outcome.failed, "{}", outcome.value);
            assert_eq!(
                std::fs::read_to_string(project.path().join("version.txt")).unwrap(),
                "7"
            );
            Ok(())
        },
    )
    .await;
}
