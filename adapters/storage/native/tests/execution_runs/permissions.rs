//! Through the public store, never a hand-written approval row.
use super::*;
use zeekagent_security::{Effect, ProposedAction, Targets};
use zeekagent_storage::{
    effects::{self, Admission, Dispatch},
    execution::InvocationSpec,
};

async fn waiting(svc: &Fixture<'_>, high: bool) -> Result<(String, Value)> {
    copies::register(svc, "review").await?;
    let (job, target) = copies::capture(svc).await?;
    copies::close(svc, job, copies::empty(svc, target).await?).await?;
    let lease = svc.lease().await?;
    svc.checkpoint(&lease, "approval").await?;
    svc.write(move |db, req| {
        let actor = execution::begin_invocation(
            db,
            req,
            &lease,
            &InvocationSpec::main("agent", "fixture/model"),
        )?;
        let id = actor.snapshot["id"].as_str().unwrap().to_string();
        let Admission::Waiting(approval) = attempt(db, req, &lease, &id, "round-1", high, 3)?
        else {
            panic!("Expected explicit consent");
        };
        execution::apply(
            db,
            req,
            &lease,
            Action::WaitApproval {
                approval_ids: vec![approval.clone()],
            },
        )?;
        let mut get = Call::new("getApproval");
        get.path.insert("approval_id".into(), approval);
        Ok((id, effects::handle(db, &get)?.body))
    })
    .await
}

fn attempt(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    actor: &str,
    key: &str,
    risk: bool,
    identity: u8,
) -> Result<Admission> {
    let proposed = ProposedAction {
        workspace_id: lease.workspace_id.clone().unwrap(),
        tool: "controlled_review".into(),
        effect: Effect::Configuration,
        targets: Targets::AllInside,
        high_risk: risk,
        fingerprint: [identity; 32],
    };
    effects::admit(
        db,
        req,
        lease,
        Dispatch {
            public_call: Some(("call-review", "review")),
            key,
            invocation: actor,
            proposal: &proposed,
            arguments: json!({"mode":"review"}),
            target: json!({"workspace_id":lease.workspace_id,"path":"settings"}),
            context: json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id}),
            permission_revision: execution::permission_revision(db, &lease.session_id)?,
            read_only: false,
            reusable: true,
        },
    )
}

async fn decide(svc: &Fixture<'_>, approval: &Value, decision: &str, scope: &str) -> Result<Value> {
    let mut req = svc.command("decideApproval");
    req.path.insert(
        "approval_id".into(),
        approval["id"].as_str().unwrap().into(),
    );
    req.version = approval["version"].as_i64();
    req.body = json!({"expected_version":req.version,"decision":decision,"action_digest":approval["action_digest"],
        "grant_scope":scope});
    svc.write(move |db, _| Ok(effects::handle(db, &req)?.body))
        .await
}

#[tokio::test]
async fn high_risk_approval_cannot_become_a_grant() {
    setup(async |svc| {
        let (_, approval) = waiting(svc, true).await?;
        assert_eq!(approval["allowed_grant_scopes"], json!(["none"]));
        assert_eq!(
            decide(svc, &approval, "approve", "session")
                .await
                .unwrap_err()
                .status,
            422
        );
        assert!(svc.take(2).await?.is_none());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_mismatched_approval_digest_never_wakes_the_worker() {
    setup(async |svc| {
        let (_, mut approval) = waiting(svc, false).await?;
        approval["action_digest"] = json!(format!("sha256:{}", "e".repeat(64)));
        assert_eq!(
            decide(svc, &approval, "approve", "none")
                .await
                .unwrap_err()
                .status,
            409
        );
        assert!(svc.take(2).await?.is_none());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn rejection_resumes_without_issuing_execution_authority() {
    setup(async |svc| {
        let (id, approval) = waiting(svc, false).await?;
        assert_eq!(
            decide(svc, &approval, "reject", "none").await?["resume_queued"],
            true
        );
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            assert!(matches!(
                attempt(db, req, &lease, &id, "round-1", false, 3)?,
                Admission::Denied(_)
            ));
            assert_eq!(
                effects::get(db, approval["operation_id"].as_str().unwrap())?["status"],
                "not_started"
            );
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn steering_after_worker_reacquisition_fences_a_prepared_permit() {
    setup(async |svc| {
        let (id, approval) = waiting(svc, true).await?;
        decide(svc, &approval, "approve", "none").await?;
        let lease = svc.lease().await?;
        let change = svc.command_for(
            &lease.run,
            "submitRunInput",
            json!({"kind":"steer","input":{"content_blocks":[{"type":"text","text":"Change the scope."}]}}),
        );
        svc.post(change, "new-scope").await?;
        svc.write(move |db, req| {
            let error = attempt(db, req, &lease, &id, "round-1", true, 3)
                .err()
                .expect("No permit may be issued after steering");
            assert_eq!(error.status, 409);
            assert_eq!(
                effects::get(db, approval["operation_id"].as_str().unwrap())?["status"],
                "not_started"
            );
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn once_is_bound_to_a_single_exact_operation_after_reacquisition() {
    setup(async |svc| {
        let (id, approval) = waiting(svc, true).await?;
        assert_eq!(
            decide(svc, &approval, "approve", "none").await?["resume_queued"],
            true
        );
        assert_eq!(
            decide(svc, &approval, "approve", "none")
                .await
                .unwrap_err()
                .status,
            412
        );
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            assert!(attempt(db, req, &lease, &id, "round-1", true, 4).is_err());
            let Admission::Granted(permit) = attempt(db, req, &lease, &id, "round-1", true, 3)?
            else {
                panic!("Approval lost")
            };
            let op = permit.operation["id"].as_str().unwrap();
            assert_eq!(approval["operation_id"], op);
            assert!(effects::authority(db, req, &lease, op).is_ok());
            assert!(attempt(db, req, &lease, &id, "round-1", true, 3).is_err());
            assert!(matches!(
                attempt(db, req, &lease, &id, "round-2", true, 3)?,
                Admission::Waiting(_)
            ));
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn revoking_an_exact_grant_before_use_invalidates_the_live_permit() {
    setup(async |svc| {
        let (id, approval) = waiting(svc, false).await?;
        let decision = decide(svc, &approval, "approve", "session").await?;
        let lease = svc.lease().await?;
        let mut revoke = svc.command("revokeGrant");
        revoke.path.insert(
            "grant_id".into(),
            decision["grant_id"].as_str().unwrap().into(),
        );
        revoke.version = Some(1);
        svc.write(move |db, req| {
            let Admission::Granted(first) = attempt(db, req, &lease, &id, "round-1", false, 3)?
            else {
                panic!("Approval lost")
            };
            let op = first.operation["id"].as_str().unwrap();
            effects::settle(
                db,
                req,
                effects::Owner::Run(&lease),
                op,
                effects::Outcome::Succeeded,
                json!({}),
            )?;
            execution::finish_attempt(db, req, &lease, &first.attempt_id, "succeeded", None, None)?;
            let Admission::Granted(second) = attempt(db, req, &lease, &id, "round-2", false, 3)?
            else {
                panic!("Grant lost")
            };
            let second_op = second.operation["id"].as_str().unwrap();
            assert!(effects::authority(db, req, &lease, second_op).is_ok());
            assert_eq!(effects::handle(db, &revoke)?.status, 204);
            assert!(effects::authority(db, req, &lease, second_op).is_err());
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn interrupted_tool_reports_unknown_once_after_the_approved_dispatch() {
    setup(async |svc| {
        let (id, approval) = waiting(svc, true).await?;
        decide(svc, &approval, "approve", "none").await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            use zeekagent_storage::events::Subscription;
            let sub = Subscription::new(None, Some(lease.run_id.clone()), true)?;
            let start = sub.start(db, None)?;
            let Admission::Granted(authorized) = attempt(db, req, &lease, &id, "round-1", true, 3)?
            else {
                panic!("Expected an authorized dispatch");
            };
            // A cold startup first recovers effect ownership, then stale workers.
            assert_eq!(effects::recover(db, req)?, 1);
            execution::recover(db, req)?;
            execution::recover(db, req)?;
            let events = sub.read(db, &start)?;
            let reports = events
                .frames
                .iter()
                .filter(|e| e.kind == "tool.execution")
                .map(|e| &e.data)
                .collect::<Vec<_>>();
            assert_eq!(reports.len(), 2);
            assert_eq!(reports[0]["payload"]["status"], "running");
            assert_eq!(reports[1]["payload"]["status"], "unknown");
            for report in reports {
                assert_eq!(report["attempt_id"], authorized.attempt_id);
                assert_eq!(report["payload"]["tool_call_id"], "call-review");
                assert_eq!(report["payload"]["operation_id"], approval["operation_id"]);
            }
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn a_known_denial_at_publication_is_not_an_unknown_effect() {
    setup(async |svc| {
        let (id, approval) = waiting(svc, true).await?;
        decide(svc, &approval, "approve", "none").await?;
        let lease = svc.lease().await?;
        svc.write(move |db, req| {
            use zeekagent_storage::events::Subscription;
            let sub = Subscription::new(None, Some(lease.run_id.clone()), true)?;
            let start = sub.start(db, None)?;
            let Admission::Granted(authorized) = attempt(db, req, &lease, &id, "round-1", true, 3)?
            else {
                panic!("Expected an authorized dispatch");
            };
            // A redirect can have a definitive failure without an attempt diagnostic.
            effects::settle(
                db,
                req,
                effects::Owner::Run(&lease),
                approval["operation_id"].as_str().unwrap(),
                effects::Outcome::Failed,
                json!({"error":"The result was withheld."}),
            )?;
            execution::finish_attempt(
                db,
                req,
                &lease,
                &authorized.attempt_id,
                "failed",
                None,
                None,
            )?;
            let events = sub.read(db, &start)?;
            let status = events
                .frames
                .iter()
                .filter(|e| e.kind == "tool.execution")
                .map(|e| e.data["payload"]["status"].as_str().unwrap())
                .collect::<Vec<_>>();
            assert_eq!(status, ["running", "failed"]);
            Ok(())
        })
        .await
    })
    .await
}

async fn reviewed(svc: &Fixture<'_>, actor: Option<String>, risk: bool) -> Result<(String, Value)> {
    let lease = svc.lease().await?;
    if actor.is_none() {
        svc.checkpoint(&lease, "approval").await?;
    }
    svc.write(move|db,req| {
        let invocation=if let Some(id)=actor {id} else {
            let registered=execution::begin_invocation(db,req,&lease,&InvocationSpec::main("agent","fixture/model"))?;
            registered.snapshot["id"].as_str().unwrap().to_string()
        };
        let requested=zeekagent_tools::Request{name:"run_shell".into(),arguments:json!({
            "program":"node","argv":["source.mjs"]
        })};
        let call=effects::ReviewedCall::load(db,&lease,&invocation,"single",&requested)?;
        let proposed=ProposedAction{
            workspace_id: lease.workspace_id.clone().unwrap(),
            tool:requested.name,
            effect:Effect::WorkspaceCommand{read_only:false},
            targets:Targets::AllInside,
            high_risk:risk,
            fingerprint:[if call.edited(){8}else{6};32],
        };
        let result=effects::admit_reviewed(db,req,&lease,Dispatch {
            public_call:Some(("shell","run_shell")),key:call.key(),invocation:&invocation,
            proposal:&proposed,arguments:call.request().arguments.clone(),
            target:json!({"workspace_id":lease.workspace_id}),
            context:json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id}),
            permission_revision:execution::permission_revision(db,&lease.session_id)?,
            read_only:false,reusable:true,
        },&call)?;
        let value=match result {
            Admission::Waiting(id)=>{
                execution::apply(db,req,&lease,Action::WaitApproval{approval_ids:vec![id.clone()]})?;
                let mut get=Call::new("getApproval");
                get.path.insert("approval_id".into(),id);
                effects::handle(db,&get)?.body
            }
            Admission::Granted(item)=>{
                let mut observation=json!({});
                effects::explain_edit(db,&item.operation,&mut observation)?;
                observation
            }
            Admission::Denied(message)=>panic!("Unexpected denial: {message}"),
        };
        Ok((invocation,value))
    }).await
}

#[tokio::test]
async fn lowering_the_risk_by_editing_does_not_skip_a_fresh_review() {
    setup(async |svc| {
        copies::register(svc,"review-command").await?;
        let (job, target) = copies::capture(svc).await?;
        copies::close(svc, job, copies::empty(svc, target).await?).await?;
        let (actor,first)=reviewed(svc,None,true).await?;
        assert_eq!(first["request_version"],1);
        let edited=json!({"program":"node","argv":["changed.mjs"]});
        let mut req=svc.command("decideApproval");
        req.path.insert("approval_id".into(),first["id"].as_str().unwrap().into());
        req.version=first["version"].as_i64();
        req.body=json!({"decision":"edit","expected_version":1,"action_digest":first["action_digest"],
            "edited_args":edited,"grant_scope":"none"});
        svc.write(move|db,_|effects::handle(db,&req)).await?;
        let (actor,second)=reviewed(svc,Some(actor),false).await?;
        assert_eq!(second["status"],"pending");
        assert_eq!(second["request_version"],2);
        assert_eq!(second["allowed_grant_scopes"],json!(["none"]));
        assert_eq!(second["editable_args"],edited);
        assert_ne!(first["operation_id"],second["operation_id"]);
        let mut req=svc.command("decideApproval");
        req.path.insert("approval_id".into(),second["id"].as_str().unwrap().into());
        req.version=second["version"].as_i64();
        req.body=json!({"decision":"approve","expected_version":second["request_version"],
            "action_digest":second["action_digest"],"grant_scope":"none"});
        svc.write(move|db,_|effects::handle(db,&req)).await?;
        let (_,out)=reviewed(svc,Some(actor),false).await?;
        assert_eq!(out["reviewed_arguments"],edited);
        assert_eq!(out["edited_from_approval_id"],first["id"]);
        Ok(())
    }).await
}
