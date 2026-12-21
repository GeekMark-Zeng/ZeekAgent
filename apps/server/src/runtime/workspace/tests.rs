use super::*;
use zeekagent_security::{Effect, ProposedAction, Targets};

#[tokio::test]
async fn withdrawn_execution_permit_hides_already_recorded_command_output() {
    crate::review::tests::workspace("workspace_full",false, async |host,owner,actor|{
        let req=call(&host.store,"exerciseCommand");
        let parent=actor.to_owned();
        let lease=owner.clone();
        let record=host.store.write(move|db|{
            let target=execution::capture_target(db,&req,Owner::Run(&lease),CaptureStage::Current)?;
            let proposal=ProposedAction{workspace_id:target.workspace_id.clone(),tool:"run_shell".into(),
                effect:Effect::WorkspaceCommand{read_only:false},targets:Targets::AllInside,high_risk:false,
                fingerprint:[9;32]};
            let dispatch=Dispatch{key:"run",invocation:&parent,proposal:&proposal,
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
                result:ResultKind::Recorded(effects::Outcome::Succeeded,json!({
                    "exit_code":0,"termination":"completed","process_id":"process",
                    "stdout":"private","stderr":"private","launch_refs":["private"],
                    "stdout_artifact_id":"private","stderr_artifact_id":"private",
                    "unrecognized":{"contents":"private"},
                    "after_snapshot_id":"after","before_snapshot_id":"before"
                })),
            })
        }).await?;
        let req=call(&host.store,"finishAfterWithdrawal");
        host.store.write(move |db|{
            let operation=record.operation.clone();
            assert_eq!(db.execute("DELETE FROM zeek_effect_permits WHERE operation_id=?", [&operation])?,1);
            let observation=record.settle(db,&req,&owner)?.ok_or_else(invalid)?;
            assert!(observation.failed);
            assert!(!observation.value.to_string().contains("private"));
            assert_eq!(observation.value["exit_code"],0);
            assert_eq!(observation.value["after_snapshot_id"],"after");
            let ledger=effects::get(db,&operation)?;
            assert_eq!(ledger["status"],"failed");
            assert_eq!(ledger["result"],observation.value);
            Ok(())
        }).await
    }).await
}
