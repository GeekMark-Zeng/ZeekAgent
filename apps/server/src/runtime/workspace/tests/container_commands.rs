//! Service-level command tests use the real Engine client with an in-memory
//! local peer. No Docker engine, user profile or external network is involved.
use super::*;
use zeekagent_containers::{
    Engine as Client,
    peer::{CommandCase, Fake, TOOL},
};

async fn exercise(
    permission: &str,
    targets: Value,
    case: CommandCase,
    check: impl AsyncFnOnce(&Runs, Arc<Lease>, Progress, Fake, &std::path::Path) -> Result<()>,
) {
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("notes").join("data");
    std::fs::create_dir(path.parent().unwrap()).unwrap();
    std::fs::write(&path, b"sample").unwrap();
    fixture::run_mode(
        Some(root.path()),
        permission,
        "isolated",
        async |host, owner, actor| {
            let job = Job {
                owner: owner.clone(),
                invocation: actor.to_string(),
                key: "container-test".into(),
                public_call: Some(("tool-id".into(), "run_shell".into())),
                suite_source: None,
                read_only: false,
            };
            let request = Request {
                name: "run_shell".into(),
                arguments: json!({
                    "program":TOOL,"argv":["sample argument"],"network_targets":targets
                }),
            };
            let fake = Fake::command(case);
            if targets.as_array().is_some_and(|v| !v.is_empty()) {
                fake.routed();
            }
            let engine = Client::with_connector(Arc::new(fake.clone()));
            let cancel = Cancellation::new();
            let progress = isolated::TEST_ENGINE
                .scope(engine, host.dispatch(job, request, &cancel))
                .await?;
            check(host, owner, progress, fake, &path).await
        },
    )
    .await;
}

#[tokio::test]
async fn a_nonzero_exit_keeps_the_guarded_file_change_but_is_not_a_success() {
    exercise(
        "workspace_full",
        json!([]),
        CommandCase::Completed,
        async |host, owner, progress, fake, path| {
            let receipt = match progress {
                Progress::Finished(item) => item,
                Progress::Skip(msg) => panic!("unexpected refusal: {}", msg.value),
                _ => panic!("expected an immediate exit"),
            };
            assert!(fake.launched());
            assert!(fake.control().iter().any(|s| s == "B 73616d706c65"));
            match &receipt.result {
                ResultKind::Recorded(state, data, _) => {
                    assert!(matches!(state, effects::Outcome::Failed), "{data}");
                    assert_eq!(data["exit_code"], 3);
                    assert_eq!(data["published_paths"], json!(["notes/data"]), "{data}");
                    assert_ne!(data["before_snapshot_id"], data["after_snapshot_id"]);
                }
                ResultKind::Error(msg) => panic!("{msg}"),
                _ => panic!("expected a recorded process outcome"),
            }
            let req = call(&host.store, "completeCommand");
            let result = host
                .store
                .write(move |db| receipt.settle(db, &req, &owner))
                .await?
                .unwrap();
            assert!(result.failed);
            assert_eq!(std::fs::read(path).unwrap(), [10, 255, 0]);
            Ok(())
        },
    )
    .await;
}

#[tokio::test]
async fn a_private_target_waits_before_any_command_or_connection() {
    exercise(
        "workspace_full",
        json!([{"host":"internal.invalid","port":443,"allow_private":true}]),
        CommandCase::Completed,
        async |_, _, progress, fake, _| {
            if let Progress::Skip(msg) = &progress {
                panic!("{}", msg.value);
            }
            assert!(matches!(progress, Progress::Pending));
            assert!(!fake.launched());
            Ok(())
        },
    )
    .await;
}

#[tokio::test]
async fn a_read_only_lease_cannot_start_a_writable_container() {
    exercise(
        "workspace_readonly",
        json!([]),
        CommandCase::Completed,
        async |_, _, progress, fake, _| {
            assert!(matches!(progress, Progress::Skip(_)));
            assert!(!fake.contacted());
            Ok(())
        },
    )
    .await;
}

#[tokio::test]
async fn an_unconfirmed_engine_receipt_cannot_publish_or_report_success() {
    exercise(
        "workspace_full",
        json!([]),
        CommandCase::WrongOwner,
        async |host, owner, progress, _, path| {
            let Progress::Finished(receipt) = progress else {
                panic!("missing receipt");
            };
            let req = call(&host.store, "recoverCommand");
            let result = host
                .store
                .write(move |db| receipt.settle(db, &req, &owner))
                .await?;
            assert!(result.is_none());
            assert_eq!(std::fs::read(path).unwrap(), b"sample");
            Ok(())
        },
    )
    .await;
}

#[derive(Clone, Copy)]
enum PendingEdit {
    Unchanged,
    Remember,
    Input,
    ReplacedGrant,
}

async fn after_approval(edit: PendingEdit) {
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("notes");
    std::fs::create_dir(&path).unwrap();
    let leaf = path.join("data");
    std::fs::write(&leaf, b"sample").unwrap();
    fixture::run_mode(Some(root.path()),"workspace_full","isolated",async |host,owner,actor|{
        let fake=Fake::command(CommandCase::Completed);
        fake.routed();
        let engine=Client::with_connector(Arc::new(fake.clone()));
        let submit=async |owner| {
            let job=Job{owner,invocation:actor.into(),key:"approved-command".into(),
                public_call:Some(("tool-id".into(),"run_shell".into())),suite_source:None,read_only:false};
            let request=Request{name:"run_shell".into(),arguments:json!({
                "program":TOOL,"argv":["sample argument"],
                "network_targets":[{"host":"approved.invalid","port":443,"allow_private":false}]
            })};
            isolated::TEST_ENGINE.scope(engine.clone(),host.dispatch(job,request,&Cancellation::new())).await
        };
        assert!(matches!(submit(owner).await?,Progress::Pending));
        assert!(!fake.launched());
        let mut req=call(&host.store,"decideApproval");
        let mut revoke=call(&host.store,"revokeGrant");
        let active=host.store.write(move|db|{
            let raw:String=db.query_row("SELECT snapshot_json FROM zeek_approvals WHERE status='pending'",[],|r|r.get(0))?;
            let approval:Value=serde_json::from_str(&raw)?;
            assert_eq!(approval["target"]["host"],"approved.invalid");
            req.path.insert("approval_id".into(),id(&approval)?.into());
            req.version=Some(1);
            let remember=matches!(edit,PendingEdit::Remember|PendingEdit::ReplacedGrant);
            req.body=json!({"decision":"approve","action_digest":approval["action_digest"],"expected_version":1,
                "grant_scope":if remember{"session"}else{"none"}});
            let chosen=effects::handle(db,&req)?;
            if matches!(edit,PendingEdit::ReplacedGrant){
                let grant=chosen.body["grant_id"].as_str().unwrap();
                let other=zeekagent_storage::new_id("grant");
                db.execute("INSERT INTO zeek_grants(id,version,scope,scope_id,fingerprint,snapshot_json)
                    SELECT ?1,version,scope,scope_id,fingerprint,json_set(snapshot_json,'$.id',?1)
                    FROM zeek_grants WHERE id=?2",[&other,grant])?;
                revoke.version=Some(1);
                revoke.path.insert("grant_id".into(),grant.into());
                revoke.body=json!({"expected_version":1});
                effects::handle(db,&revoke)?;
            }
            Ok(Arc::new(execution::claim(db,&req,"after",Limits::new(1))?.ok_or_else(invalid)?))
        }).await?;
        if matches!(edit,PendingEdit::Input) {
            std::fs::write(&leaf,b"changed during review").unwrap();
        }
        let next=submit(active).await?;
        if matches!(edit,PendingEdit::Unchanged|PendingEdit::Remember) {
            if let Progress::Skip(ref msg) = next {panic!("refused: {}",msg.value);}
            if let Progress::Finished(Receipt{result:ResultKind::Error(ref msg),..})=next{panic!("{msg}");}
            assert!(fake.launched(), "guard commands: {:?}",fake.control());
            let Progress::Finished(receipt) = next else { panic!("expected a finished command") };
            let ResultKind::Recorded(_, data, _) = receipt.result else { panic!("expected a process receipt") };
            assert_eq!(data["published_paths"], json!(["notes/data"]), "{data}");
            assert_eq!(std::fs::read(&leaf).unwrap(),[10,255,0]);
        }else{
            assert!(!fake.launched());
            assert!(matches!(next,Progress::Skip(_)|Progress::Finished(Receipt{result:ResultKind::Error(_),..})));
        }
        Ok(())
    }).await;
}

#[tokio::test]
async fn network_approval_resumes_its_original_command() {
    after_approval(PendingEdit::Unchanged).await
}
#[tokio::test]
async fn network_approval_honors_the_exact_remembered_grant() {
    after_approval(PendingEdit::Remember).await
}
#[tokio::test]
async fn network_approval_cannot_follow_replaced_inputs() {
    after_approval(PendingEdit::Input).await
}
#[tokio::test]
async fn network_approval_cannot_switch_to_an_unrelated_grant() {
    after_approval(PendingEdit::ReplacedGrant).await
}

async fn orphan(host: &Runs, owner: &Arc<Lease>, progress: Progress) -> Result<(Value, Value)> {
    let Progress::Finished(receipt) = progress else {
        panic!("missing operation")
    };
    let note = artifacts::prepare_output(
        &host.store,
        Owner::Run(owner),
        &receipt.operation,
        "note.txt",
        "text/plain",
        b"The caller cannot confirm a container's removal.",
        256,
    )?;
    let req = call(&host.store, "interruptContainer");
    let owner = owner.clone();
    host.store
        .write(move |db| {
            let proof = artifacts::attach(
                db,
                &req,
                Owner::Run(&owner),
                &note,
                json!({"purpose":"evidence"}),
            )?;
            assert_eq!(effects::recover(db, &req)?, 1);
            execution::recover(db, &req)?;
            let op = effects::get(db, &receipt.operation)?;
            assert_eq!(op["status"], "unknown");
            Ok((op, proof))
        })
        .await
}

async fn abort_orphan(host: &Runs, op: &Value, proof: &Value) -> Result<()> {
    let mut req = call(&host.store, "resolveOperation");
    req.version = op["version"].as_i64();
    req.path.insert("operation_id".into(), id(op)?.into());
    req.body = json!({"action_digest":op["action_digest"],"expected_version":req.version,
        "outcome":"abort","evidence_artifact_ids":[proof["id"]],"result":null});
    let root = host.store.directory().to_owned();
    let req = host
        .store
        .read(move |db| {
            effects::prepare_resolution(db, &mut req, &root)?;
            Ok(req)
        })
        .await?;
    host.store
        .write(move |db| effects::handle(db, &req).map(|_| ()))
        .await
}

#[tokio::test]
async fn a_note_does_not_prove_that_an_interrupted_container_was_removed() {
    exercise(
        "workspace_full",
        json!([]),
        CommandCase::WrongOwner,
        async |host, owner, progress, _, _| {
            let (op, note) = orphan(host, &owner, progress).await?;
            let err = abort_orphan(host, &op, &note).await.unwrap_err();
            assert_eq!(err.status, 409);
            assert!(err.message.contains("container"));
            Ok(())
        },
    )
    .await;
}

#[tokio::test]
async fn startup_reclaims_only_the_matching_environment_without_repeating_an_effect() {
    exercise(
        "workspace_full",
        json!([]),
        CommandCase::WrongOwner,
        async |host, owner, progress, fake, _| {
            let (op, note) = orphan(host, &owner, progress).await?;
            let engine = Client::with_connector(Arc::new(fake.clone()));
            let prior = fake.removal_count();
            assert_eq!(effects::isolation::reclaim(&host.store, &engine).await?, 0);
            assert_eq!(fake.removal_count(), prior + 1);
            assert_eq!(effects::isolation::reclaim(&host.store, &engine).await?, 0);
            assert_eq!(fake.removal_count(), prior + 1);
            let key = id(&op)?.to_owned();
            let current = host.store.read(move |db| effects::get(db, &key)).await?;
            assert_eq!(current, op);
            abort_orphan(host, &op, &note).await
        },
    )
    .await;
}

#[tokio::test]
async fn a_reused_environment_name_stays_unresolved() {
    exercise(
        "workspace_full",
        json!([]),
        CommandCase::WrongOwner,
        async |host, owner, progress, fake, _| {
            let (op, note) = orphan(host, &owner, progress).await?;
            let engine = Client::with_connector(Arc::new(fake.clone()));
            fake.change_owner();
            let prior = fake.removal_count();
            assert_eq!(effects::isolation::reclaim(&host.store, &engine).await?, 1);
            assert_eq!(fake.removal_count(), prior);
            assert!(abort_orphan(host, &op, &note).await.is_err());
            Ok(())
        },
    )
    .await;
}
