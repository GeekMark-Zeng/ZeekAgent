use super::*;
mod modules;
use zeekagent_security::{Effect, ProposedAction, Targets};

#[tokio::test]
async fn withdrawn_execution_permit_hides_already_recorded_command_output() {
    withdrawn_permit(false).await;
}

#[tokio::test]
async fn a_withdrawn_permit_never_resolves_an_ambiguous_publication() {
    withdrawn_permit(true).await;
}

async fn withdrawn_permit(uncertain: bool) {
    crate::review::tests::workspace("workspace_full",false, async |host,owner,actor|{
        let req=call(&host.store,"exerciseCommand");
        let parent=actor.to_owned();
        let lease=owner.clone();
        let record=host.store.write(move|db|{
            let target=execution::capture_target(db,&req,Owner::Run(&lease),CaptureStage::Current)?;
            let proposal=ProposedAction{workspace_id:target.workspace_id.clone(),tool:"run_shell".into(),
                effect:Effect::WorkspaceCommand{read_only:false},targets:Targets::AllInside,high_risk:false,
                fingerprint:[9;32]};
            let dispatch=Dispatch{
                public_call:None,key:"run",invocation:&parent,proposal:&proposal,
                arguments:json!({"program":"python","argv":["check.py"]}),
                target:json!({"workspace_id":target.workspace_id}),
                context:json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id}),
                permission_revision:target.permission_revision,read_only:false,reusable:false};
            let Admission::Granted(permit)=effects::admit(db,&req,&lease,dispatch)? else{return Err(invalid())};
            let op=id(&permit.operation)?;
            permit.grant.consume(&effects::authority(db,&req,&lease,op)?,&proposal).unwrap();
            Ok(Receipt{
                attempt:permit.attempt_id,
                operation:op.into(),
                name:"run_shell".into(),
                result:ResultKind::Recorded(if uncertain {effects::Outcome::Unknown}
                    else {effects::Outcome::Succeeded},json!({
                    "exit_code":0,"termination":"completed","process_id":"process",
                    "stdout":"private","stderr":"private","launch_refs":["private"],
                    "stdout_artifact_id":"private","stderr_artifact_id":"private",
                    "unrecognized":{"contents":"private"},
                    "after_snapshot_id":"after","before_snapshot_id":"before"
                }),Vec::new()),
            })
        }).await?;
        let req=call(&host.store,"finishAfterWithdrawal");
        host.store.write(move |db|{
            let operation=record.operation.clone();
            assert_eq!(db.execute("DELETE FROM zeek_effect_permits WHERE operation_id=?", [&operation])?,1);
            let settled=record.settle(db,&req,&owner)?;
            if uncertain {
                assert!(settled.is_none());
                assert_eq!(effects::get(db,&operation)?["status"],"unknown");
                return Ok(());
            }
            let observation=settled.ok_or_else(invalid)?;
            assert!(observation.failed);
            assert!(!observation.value.to_string().contains("private"));
            assert_eq!(observation.value["exit_code"],0);
            assert_eq!(observation.value["after_snapshot_id"],"after");
            let ledger=effects::get(db,&operation)?;
            assert_eq!(ledger["status"],"failed");
            assert_eq!(ledger["result"],observation.value);
            assert!(!db.prepare_cached("SELECT 1 FROM zeek_events WHERE type='process.output'")?.exists([])?);
            Ok(())
        }).await
    }).await
}

const PID: &str = "process_stoppable";
mod configured;
mod container_commands;
mod container_outputs;
mod external_files;
mod fixture;
mod network;
mod owned;
mod readiness;
mod reconciliation;
mod repository;
mod shells;
mod tool_images;
const EXEC: &str = "browser_stoppable";

async fn running(
    host: &crate::review::tests::Host,
    owner: Arc<Lease>,
    parent: &str,
    name: &'static str,
) -> Result<(Live, String, Value)> {
    let req = call(&host.store, "registerCommand");
    let actor = parent.to_owned();
    let lease = owner.clone();
    let (operation,attempt,launch)=host.store.write(move|db|{
        let target=execution::capture_target(db,&req,Owner::Run(&lease),CaptureStage::Current)?;
        let proposal=ProposedAction{workspace_id:target.workspace_id.clone(),tool:name.into(),
            effect:Effect::WorkspaceCommand{read_only:name!="run_shell"},
            targets:Targets::AllInside,high_risk:false,fingerprint:[2;32]};
        let arguments=if name=="run_shell"{json!({"program":"python","argv":["check.py"]})}
          else {json!({"input_paths":["policy.md"],"entry_path":"policy.md"})};
        let dispatch=Dispatch{
            public_call:None,key:"execution",invocation:&actor,proposal:&proposal,arguments,
             target:json!({"workspace_id":target.workspace_id}),
             context:json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id,
               "manifest_digest":"input"}),permission_revision:target.permission_revision,
             read_only:false,reusable:false};
        let Admission::Granted(permit)=effects::admit(db,&req,&lease,dispatch)? else{return Err(invalid())};
        let op=id(&permit.operation)?;
        let authority=effects::authority(db,&req,&lease,op)?;
        permit.grant.consume(&authority,&proposal).unwrap();
        let launch=json!({"operation_id":op,"workspace_id":target.workspace_id,"run_id":lease.run_id,
            "session_id":lease.session_id,"run_generation":lease.generation,
            "permission_revision":authority.binding.permission_revision,
            "database_generation":authority.binding.database_generation,
            "input_digest":"input","action_fingerprint":proposal.fingerprint,"execution_id":EXEC});
        effects::processes::launch(db,&req,&lease,op,PID,&launch)?;
        Ok((op.to_owned(),permit.attempt_id,launch))
    }).await?;
    Ok((
        Live {
            store: host.store.clone(),
            handle: Handle::current(),
            owner,
            operation,
            process: PID.into(),
            notice: None,
        },
        attempt,
        launch,
    ))
}

async fn stop(live: &Live) -> Result<()> {
    let mut req = call(&live.store, "stopProcess");
    req.path.insert("process_id".into(), live.process.clone());
    req.version = Some(1);
    req.body = json!({"expected_generation":live.owner.generation,"expected_version":1});
    live.store
        .write(move |db| {
            assert_eq!(effects::processes::stop(db, &req)?.status, 202);
            Ok(())
        })
        .await
}

#[tokio::test]
async fn stop_precedes_browser_publication_but_preserves_an_unknown_terminal_receipt() {
    use zeekagent_browser::{Artifact, BrowserJournal, Entry};
    crate::review::tests::workspace("workspace_full",false,async|host,owner,actor|{
        let (live,_,_)=running(host,owner,actor,"run_browser").await?;
        BrowserJournal::authority(&live).await.unwrap();
        stop(&live).await?;
        let data=b"late browser image".to_vec();
        let digest=zeekagent_verification::bytes_digest(&data);
        let item=Artifact{execution_id:EXEC.into(),filename:"late.txt".into(),media_type:"text/plain".into(),
            digest:digest.strip_prefix("sha256:").unwrap().into(),data};
        assert!(live.publish(item).await.is_err(),"A stopped browser published an artifact");
        assert!(live.persist(Entry::Finished{execution_id:EXEC.into(),passed:true,report:json!({})}).await.is_err());
        live.persist(Entry::Unknown{execution_id:EXEC.into()}).await.unwrap();
        host.store.read(|db|{
            let count:i64=db.query_row("SELECT count(*) FROM zeek_browser_checkpoints WHERE process_id=? AND state='unknown'",
                [PID],|r|r.get(0))?;
            assert_eq!(count,1);
            assert!(!db.prepare_cached("SELECT 1 FROM zeek_artifacts WHERE json_extract(snapshot_json,'$.origin.process_id')=?")?.exists([PID])?);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn stop_before_command_settlement_withholds_late_output_and_retains_launch_identity() {
    crate::review::tests::workspace("workspace_full", false, async |host, owner, actor| {
        let (live, attempt, launch) = running(host, owner.clone(), actor, "run_shell").await?;
        let late = artifacts::PreparedStream::prepare(
            &host.store, &owner, &live.operation, "stdout", b"do not expose", 1024,
        )?;
        stop(&live).await?;
        let req = call(&host.store, "lateCommand");
        host.store
            .write(move |db| {
                let operation = live.operation;
                let receipt = Receipt {
                    name: "run_shell".into(),
                    operation: operation.clone(),
                    attempt,
                    result: ResultKind::Process(Box::new(process::Finished {
                        result: json!({"exit_code":0,"termination":"completed","process_id":PID,
                     "stdout":"do not expose","stderr":"do not expose","new_process_started":true,
                     "stdout_artifact_id":late.id(),"stdout_digest":late.digest()}),
                        receipt: json!({"launch":launch,"exit_code":0,"termination":"completed"}),
                        outputs: vec![late],
                    })),
                };
                let observation = receipt.settle(db, &req, &owner)?.ok_or_else(invalid)?;
                assert!(observation.failed);
                assert_eq!(observation.value["exit_code"], 0);
                assert!(observation.value["stdout"].is_null());
                assert!(!db.prepare_cached(
                    "SELECT 1 FROM zeek_events WHERE type='process.output'
                     UNION ALL SELECT 1 FROM zeek_artifacts WHERE json_extract(snapshot_json,'$.origin.process_id')=?"
                )?.exists([PID])?);
                assert_eq!(effects::get(db, &operation)?["status"], "failed");
                let actual: String = db.query_row(
                    "SELECT receipt_json FROM zeek_launches WHERE process_id=?",
                    [PID],
                    |r| r.get(0),
                )?;
                assert_eq!(serde_json::from_str::<Value>(&actual)?["launch"], launch);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn restart_keeps_an_unsettled_browser_unknown_and_never_accepts_its_stale_checkpoint() {
    use zeekagent_browser::{BrowserJournal, Entry};
    crate::review::tests::workspace("workspace_full",false,async|host,owner,actor|{
        let (live,_,_)=running(host,owner,actor,"run_browser").await?;
        let req=call(&host.store,"recoverWorker");
        let op=live.operation.clone();
        host.store.write(move|db|{
            assert_eq!(effects::recover(db,&req)?,1);
            assert_eq!(effects::get(db,&op)?["status"],"unknown");
            assert!(db.prepare_cached("SELECT 1 FROM zeek_processes WHERE operation_id=? AND status='recovery_required'")?.exists([op])?);
            Ok(())
        }).await?;
        assert!(BrowserJournal::authority(&live).await.is_err());
        assert!(live.persist(Entry::Finished{execution_id:EXEC.into(),passed:true,report:json!({})}).await.is_err());
        Ok(())
    }).await
}
