use super::*;
#[tokio::test]
async fn stopping_an_owned_command_signals_only_the_running_lease() {
    crate::review::tests::workspace("workspace_full", false, async |host, owner, actor| {
        let (live, _, _) = running(host, owner.clone(), actor, "run_shell").await?;
        let stop = Cancellation::new();
        let args = json!({"process_id":PID});
        let initial = effects::process_tool(
            &host.store,
            owner.clone(),
            actor,
            "get_process",
            &args,
            &stop,
        )
        .await?;
        assert_eq!(initial["status"], "running");
        let answer = effects::process_tool(
            &host.store,
            owner.clone(),
            actor,
            "stop_process",
            &args,
            &stop,
        )
        .await?;
        assert_eq!(answer["status"], "stopping");
        assert!(
            host.store
                .read(move |db| effects::processes::stopping(db, &live.owner, &live.operation))
                .await?
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_different_actor_cannot_see_or_stop_an_owned_command() {
    crate::review::tests::workspace("workspace_full", false, async |host, owner, actor| {
        let (live, _, _) = running(host, owner.clone(), actor, "run_shell").await?;
        let second = owner.clone();
        let req = call(&host.store, "sibling");
        let observer = host
            .store
            .write(move |db| {
                Ok(id(&execution::begin_invocation(
                    db,
                    &req,
                    &second,
                    &execution::InvocationSpec::main("other", "fixture/model"),
                )?
                .snapshot)?
                .to_owned())
            })
            .await?;
        let stop = Cancellation::new();
        for tool in ["get_process", "stop_process"] {
            let error = effects::process_tool(
                &host.store,
                owner.clone(),
                &observer,
                tool,
                &json!({"process_id":PID}),
                &stop,
            )
            .await
            .unwrap_err();
            assert_eq!(error.status, 403);
        }
        assert!(
            !host
                .store
                .read(move |db| effects::processes::stopping(db, &live.owner, &live.operation))
                .await?
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn process_output_keeps_both_ends_and_valid_unicode_within_the_preview() {
    crate::review::tests::workspace("workspace_full", false, async |host, owner, actor| {
        let (live, attempt, launch) = running(host, owner.clone(), actor, "run_shell").await?;
        let operation = live.operation;
        let text = format!("start{}end", "\u{1F9ED}".repeat(4096));
        let artifact = artifacts::prepare_output(
            &host.store,
            Owner::Run(&owner),
            &operation,
            "stdout.txt",
            "application/octet-stream",
            text.as_bytes(),
            256 * 1024,
        )?;
        let req = call(&host.store, "output");
        let active = owner.clone();
        host.store
            .write(move |db| {
                let receipt = Receipt {
                    name: "run_shell".into(),
                    operation,
                    attempt,
                    result: ResultKind::Process(Box::new(process::Finished {
                        result: json!({"exit_code":0,"termination":"completed","process_id":PID,
                        "stdout_artifact_id":artifact.id()}),
                        receipt: json!({"launch":launch,"exit_code":0,"termination":"completed"}),
                        outputs: vec![(
                            artifact,
                            json!({"process_id":PID,"stream":"stdout","complete":true}),
                        )],
                    })),
                };
                assert!(
                    !receipt
                        .settle(db, &req, &active)?
                        .ok_or_else(invalid)?
                        .failed
                );
                Ok(())
            })
            .await?;
        let summary = effects::process_tool(
            &host.store,
            owner,
            actor,
            "get_process",
            &json!({"process_id":PID}),
            &Cancellation::new(),
        )
        .await?;
        assert_eq!(summary["status"], "exited");
        assert_eq!(summary["stdout_truncated"], true);
        let text = summary["stdout"].as_str().unwrap();
        assert!(text.starts_with("start") && text.ends_with("end"));
        assert!(text.len() <= 8192 && !text.contains(char::REPLACEMENT_CHARACTER));
        Ok(())
    })
    .await
}
