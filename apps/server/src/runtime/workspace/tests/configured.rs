//! Real closed-input commands with no model slot. Settings are installed in
//! a temporary profile before admission, independently of the project.
use super::*;
use crate::review::{Review, review};
use crate::tasks::TaskHost;
use zeekagent_storage::verification::Next;

const REQUEST: &str = "Create guide.txt containing the requested JSON value.";

fn policy() -> Value {
    json!({"automatic":false,"enabled":true,"max_repairs":0,"checks":[{
        "name":"syntax","stage":"lint","instructions":"Validate the JSON document.",
        "executor":"command","enabled":true,"required":true,"requires_process":true,
        "paths":["*.txt"],"command":{"program":"node","input_paths":["validate.mjs","guide.txt"],
             "argv":["validate.mjs","guide.txt"]}
    }]})
}

async fn trial(
    text: &str,
    strategy: &str,
    settings: Value,
    check: impl AsyncFnOnce(&Runs, Arc<Lease>, &str) -> Result<()>,
) {
    crate::review::tests::workspace_policy_with_files(
        "workspace_full",
        "standard",
        false,
        REQUEST,
        (strategy, Some(settings)),
        &[("validate.mjs","import {readFileSync} from 'node:fs'; JSON.parse(readFileSync(process.argv[2], 'utf8'));")],
        async |fixture, owner, actor| {
            let (engine, _controls) = super::readiness::host(fixture.store.clone())?;
            let action = ToolCall {
                call_id: "file".into(),
                name: "write_file".into(),
                arguments: json!({"path":"guide.txt","content":text})
                    .as_object()
                    .unwrap()
                    .clone(),
            };
            let result = TaskHost::inspect(
                &engine,
                owner.clone(),
                actor,
                &action,
                "file",
                &Cancellation::new(),
            )
            .await?;
            assert!(result["error"].is_null(), "{result}");
            check(&engine, owner, actor).await
        },
    )
    .await
}

async fn inspect(engine: &Runs, owner: Arc<Lease>, actor: &str) -> Result<Next> {
    let cursor = Cursor::start(&owner.run_id, owner.generation, actor, true).unwrap();
    let result = review(
        engine,
        &engine.store,
        owner,
        &cursor,
        &Cancellation::new(),
        None,
    )
    .await?;
    let Review::Decided(result) = result else {
        panic!("project check did not complete")
    };
    Ok(result.next)
}

async fn counts(engine: &Runs, commands: u32) -> Result<()> {
    engine
        .store
        .read(move |db| {
            let counts: (u32, u32, u32) = db.query_row(
                "SELECT (SELECT count(*) FROM zeek_model_requests),
                (SELECT count(*) FROM zeek_processes),
                (SELECT count(*) FROM zeek_verification_evidence WHERE process_id IS NOT NULL)",
                [],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
            )?;
            assert_eq!(counts, (0, commands, commands));
            Ok(())
        })
        .await
}

#[tokio::test]
async fn a_configured_command_reuses_the_actual_invocation_without_a_model() {
    trial(
        r#"{"items":[1]}"#,
        "standard",
        policy(),
        async |engine, owner, actor| {
            assert_eq!(inspect(engine, owner.clone(), actor).await?, Next::Complete);
            assert_eq!(inspect(engine, owner.clone(), actor).await?, Next::Complete);
            counts(engine, 1).await?;
            engine
                .store
                .read(move |db| {
                    let check = verification::checkpoint(db, &owner.run_id)?;
                    let report = &check["reports"]["acceptance"]["report"];
                    assert_eq!(report["status"], "passed");
                    assert_eq!(report["process_ids"].as_array().unwrap().len(), 1);
                    assert!(
                        report["acceptance_items"][0]["requirement"]
                            .as_str()
                            .unwrap()
                            .contains("syntax")
                    );
                    Ok(())
                })
                .await
        },
    )
    .await
}

#[tokio::test]
async fn an_actual_failed_command_cannot_be_replaced_with_a_passing_claim() {
    trial(
        "broken JSON",
        "standard",
        policy(),
        async |engine, owner, actor| {
            assert_eq!(inspect(engine, owner.clone(), actor).await?, Next::Preserve);
            counts(engine, 1).await?;
            engine
                .store
                .read(move |db| {
                    let check = verification::checkpoint(db, &owner.run_id)?;
                    assert_eq!(check["reports"]["acceptance"]["report"]["status"], "failed");
                    Ok(())
                })
                .await
        },
    )
    .await
}

#[tokio::test]
async fn no_match_is_distinct_from_a_successful_check() {
    let mut settings = policy();
    settings["checks"][0]["paths"] = json!(["docs/*.txt", "/src/**"]);
    trial("{}", "standard", settings, async |engine, owner, actor| {
        let cursor = Cursor::start(&owner.run_id, owner.generation, actor, true).unwrap();
        let result = review(
            engine,
            &engine.store,
            owner.clone(),
            &cursor,
            &Cancellation::new(),
            None,
        )
        .await?;
        assert!(matches!(result, Review::NotSelected));
        counts(engine, 0).await?;
        engine
            .store
            .read(move |db| {
                assert!(verification::checkpoint(db, &owner.run_id)?.is_null());
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn two_check_names_for_the_same_command_share_only_one_receipt() {
    let mut rules = policy();
    let mut second = rules["checks"][0].clone();
    second["name"] = json!("other");
    rules["checks"].as_array_mut().unwrap().push(second);
    trial("{}", "standard", rules, async |engine, owner, actor| {
        assert_eq!(inspect(engine, owner.clone(), actor).await?, Next::Complete);
        counts(engine, 1).await?;
        engine
            .store
            .read(move |db| {
                let check = verification::checkpoint(db, &owner.run_id)?;
                let report = &check["reports"]["acceptance"]["report"];
                assert_eq!(report["acceptance_items"].as_array().unwrap().len(), 2);
                assert_eq!(report["process_ids"].as_array().unwrap().len(), 1);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_shell_declaration_cannot_authorize_a_fallback_command() {
    let mut settings = policy();
    settings["checks"][0]["command"] = json!({"shell":"powershell","command":"node --version"});
    trial("{}", "standard", settings, async |engine, owner, actor| {
        assert_eq!(inspect(engine, owner.clone(), actor).await?, Next::Preserve);
        counts(engine, 0).await?;
        engine
            .store
            .read(move |db| {
                let report = verification::checkpoint(db, &owner.run_id)?;
                assert_eq!(
                    report["reports"]["acceptance"]["report"]["status"],
                    "blocked"
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_revoked_check_is_neither_run_nor_treated_as_passed() {
    trial("{}","standard",policy(),async|engine,owner,actor|{
        engine.store.write(|db|{
            db.execute("UPDATE zeek_settings SET body=json_set(body,'$.pipeline.verification.checks',json_array())",[])?;
            Ok(())
        }).await?;
        assert_eq!(inspect(engine,owner,actor).await?,Next::Preserve);
        counts(engine,0).await
    }).await
}

#[tokio::test]
async fn a_passing_command_cannot_replace_an_independent_goal_review() {
    trial("{}", "goal", policy(), async |engine, owner, actor| {
        let error = inspect(engine, owner.clone(), actor).await.unwrap_err();
        assert_eq!(error.code, "dependency_unavailable");
        counts(engine, 1).await?;
        engine
            .store
            .read(move |db| {
                let report = verification::checkpoint(db, &owner.run_id)?;
                assert_ne!(
                    report["reports"]["acceptance"]["report"]["status"],
                    "passed"
                );
                Ok(())
            })
            .await
    })
    .await
}
