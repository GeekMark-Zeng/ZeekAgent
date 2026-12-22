use super::*;
use zeekagent_security::FileEffect;
use zeekagent_storage::delegations::pipeline;

fn proposal(owner: &str, leaf: &str) -> Value {
    json!({"plan":{"design_summary":"One document.","requirements":{"r":"Read the actual rule."},
        "modules":[{"id":"note","owner_key":owner,"objective":"Supply the rule.",
        "files":[leaf],"acceptance_criteria":["Read the actual rule."],"parallel_notes":"Independent."}],
        "scopes":[{"id":"check","level":"module","module_ids":["note"],"requirement_ids":["r"],
          "check":{"name":"inspect","stage":"review","instructions":"Read the actual rule."}}]}})
}
fn owned() -> TaskContract {
    let mut spec = contract(LEAF);
    spec.owner_key = Some("feature".into());
    spec
}
async fn view(trial: &Trial, actor: &str) -> Result<pipeline::View> {
    let target = trial
        .apply(|db, req, lease| {
            execution::capture_target(db, req, Owner::Run(lease), CaptureStage::Current)
        })
        .await?;
    let id = target.snapshot_id.clone();
    let mut entries = vec![];
    let mut data = vec![];
    for name in [SOURCE, LEAF] {
        let path = trial.project.join(name);
        if path.is_file() {
            let bytes = std::fs::read(path).unwrap();
            entries.push(json!({"path":name,"digest":bytes_digest(&bytes),"byte_length":bytes.len(),"executable":false}));
            data.push((name, bytes));
        }
    }
    let manifest = json!({"schema_version":1,"directories":[],"files":entries});
    let hash = digest(&manifest);
    let mut sink = execution::prepare_copy(&trial.store, target, manifest, &hash)?;
    for (name, bytes) in data {
        sink.file(name, &bytes)?;
    }
    let copy = sink.finish()?;
    trial
        .apply(move |db, req, lease| execution::complete_capture(db, req, Owner::Run(lease), &copy))
        .await?;
    let inputs = pipeline::Capture {
        snapshot_id: id,
        policy_digest: digest(&json!({"policy":"default"})),
        capture_digest: trial.capture.clone(),
        environment_digest: digest(&json!({"runner":"fixture"})),
    };
    pipeline::inspect(&trial.store, trial.lease.clone(), actor, inputs).await
}
async fn action(
    trial: &Trial,
    actor: &str,
    name: &str,
    arguments: Value,
    key: &str,
) -> Result<Value> {
    let snapshot = view(trial, actor).await?;
    let parent = actor.to_owned();
    let name = name.to_owned();
    let key = key.to_owned();
    trial
        .apply(move |db, req, lease| {
            pipeline::command(
                db,
                req,
                lease,
                &snapshot,
                &delegations::Command {
                    parent: &parent,
                    name: &name,
                    arguments: &arguments,
                    key: &key,
                },
            )
        })
        .await
}
async fn configure(trial: &Trial, plan: Value) -> Result<Value> {
    action(
        trial,
        &trial.parent,
        "configure_module_pipeline",
        plan,
        "configure",
    )
    .await
}
async fn deliver(trial: &Trial, actor: &str) -> Result<Value> {
    action(
        trial,
        actor,
        "publish_module_delivery",
        json!({"module_id":"note","summary":"Delivered."}),
        "delivery",
    )
    .await
}
async fn accept(trial: &Trial) -> Result<Value> {
    action(
        trial,
        &trial.parent,
        "accept_module_delivery",
        json!({"module_id":"note","version":1}),
        "accept",
    )
    .await
}

#[tokio::test]
async fn reserving_an_owner_blocks_both_a_competing_task_and_the_main_actor() {
    run(async |trial| {
        let first = configure(trial, proposal("feature", LEAF)).await?;
        assert_eq!(first["revision"], 1);
        let parent = trial.parent.clone();
        trial
            .apply(move |db, _, lease| {
                let scope = delegations::guard(db, lease, &parent, "write_file")?;
                assert!(!scope.writable(LEAF, FileEffect::Create, false));
                assert!(scope.writable("peer.txt", FileEffect::Create, false));
                assert!(delegations::guard(db, lease, &parent, "run_shell").is_err());
                Ok(())
            })
            .await?;
        assert!(trial.assign("conflict", contract(LEAF)).await.is_err());
        trial.assign("assigned", owned()).await?;
        Ok(())
    })
    .await
}

#[tokio::test]
async fn an_invalidated_receipt_does_not_keep_the_delivery_gate_open() {
    run(async |trial| {
        configure(trial, proposal("main", SOURCE)).await?;
        deliver(trial, &trial.parent).await?;
        let work = next(trial).await?.unwrap();
        observe(trial, &work, SOURCE).await?;
        let result = conclude(trial, work, finding(SOURCE, "A review is required.")).await?;
        assert_eq!(result["status"], "passed");
        accept(trial).await?;
        let blocked = trial
            .apply(|db, _, lease| {
                assert_eq!(db.execute("DELETE FROM zeek_module_evidence", [])?, 1);
                delegations::unsettled(db, &lease.run_id, lease.generation)
            })
            .await?;
        assert!(blocked);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_parent_integrates_only_the_independently_reviewed_bytes_before_releasing_the_task() {
    run(async |trial| {
        configure(trial, proposal("feature", LEAF)).await?;
        trial.assign("owner", owned()).await?;
        let child = trial.claim_child().await?.unwrap();
        trial.write_candidate(&child).await?;
        deliver(trial, child.invocation()).await?;
        trial.deliver(child.clone()).await?;
        let review = next(trial).await?.unwrap();
        let actual = observe(trial, &review, LEAF).await?;
        assert_eq!(
            conclude(trial, review, finding(LEAF, &actual)).await?["status"],
            "passed"
        );
        let merge = pipeline::prepare_merge(
            &trial.store,
            trial.lease.clone(),
            &trial.parent,
            "note",
            1,
            &trial.snapshot,
        )
        .await?
        .unwrap();
        let (operation, attempt) = trial.begin_publish(&merge, CONTENT).await?;
        std::fs::write(trial.project.join(LEAF), CONTENT).unwrap();
        let done = trial
            .apply(move |db, req, lease| {
                let result = effects::file_result(db, &operation)?;
                effects::settle(
                    db,
                    req,
                    Owner::Run(lease),
                    &operation,
                    effects::Outcome::Succeeded,
                    result,
                )?;
                execution::finish_attempt(db, req, lease, &attempt, "succeeded", None, None)?;
                delegations::accept(db, req, lease, merge)
            })
            .await?;
        assert_eq!(done["id"], child.id());
        assert_eq!(done["status"], "accepted");
        assert_eq!(accept(trial).await?["status"], "accepted");
        trial
            .apply(|db, _, lease| {
                assert!(!delegations::unsettled(
                    db,
                    &lease.run_id,
                    lease.generation
                )?);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn generic_acceptance_cannot_publish_a_pending_module_before_the_mandatory_local_check() {
    run(async |trial| {
        configure(trial, proposal("feature", LEAF)).await?;
        trial.assign("assigned", owned()).await?;
        let child = trial.claim_child().await?.unwrap();
        trial.write_candidate(&child).await?;
        deliver(trial, child.invocation()).await?;
        let worker = child.clone();
        let task = trial
            .apply(move |db, req, lease| {
                delegations::settle(
                    db,
                    req,
                    lease,
                    &worker,
                    delegations::Outcome::Succeeded(json!({"summary":"Delivered."})),
                )
            })
            .await?;
        let proposal = delegations::prepare_accept(
            &trial.store,
            trial.lease.clone(),
            &trial.parent,
            child.id(),
            task["revision"].as_u64().unwrap(),
            Some(&trial.snapshot),
        )
        .await;
        assert!(proposal.is_err());
        assert!(!trial.project.join(LEAF).exists());
        Ok(())
    })
    .await
}

async fn next(trial: &Trial) -> Result<Option<pipeline::Review>> {
    let inputs = view(trial, &trial.parent).await?;
    let parent = trial.parent.clone();
    trial
        .apply(move |db, req, lease| pipeline::next(db, req, lease, &inputs, &parent))
        .await
}
async fn observe(trial: &Trial, work: &pipeline::Review, path: &str) -> Result<String> {
    let actor = work.invocation().to_owned();
    let private = delegations::private_tree(&trial.store, trial.lease.clone(), &actor).await?;
    let directory = private.as_ref().map(|v| &v.path).unwrap_or(&trial.project);
    let cleaned = std::fs::read_to_string(directory.join(path)).unwrap();
    if private.is_some() {
        assert!(!directory.join(SOURCE).exists());
    }
    let path = path.to_owned();
    let capture = trial.capture.clone();
    let text = cleaned.clone();
    trial.apply(move|db,req,lease|{
        let scope=delegations::guard(db,lease,&actor,"read_file")?;
        let capture=if let Some(owner)=delegations::candidate_task_id(db,&actor)?{
            let target=execution::capture_target(db,req,Owner::Run(lease),CaptureStage::Current)?;
            execution::input_digest::capture(&target,&Default::default(),Some((&owner,&scope)))
        }else{capture};
        assert!(scope.readable(&path)&&!scope.readable("outside.txt"));
        assert!(!scope.writable(&path,FileEffect::Write,false));
        assert!(delegations::guard(db,lease,&actor,"write_file").is_err());
        let proposal=ProposedAction{workspace_id:lease.workspace_id.clone().unwrap(),tool:"read_file".into(),
            effect:Effect::FileRead,targets:Targets::AllInside,high_risk:false,fingerprint:[3;32]};
        let dispatch=effects::Dispatch{
            public_call:None,
            key:&format!("module/{actor}"),invocation:&actor,proposal:&proposal,arguments:json!({"path":path}),
            target:json!({"workspace_id":lease.workspace_id,"path":path}),
            context:json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id,
               "candidate_task_id":delegations::candidate_task_id(db,&actor)?,"capture_digest":capture}),
            permission_revision:execution::permission_revision(db,&lease.session_id)?,read_only:true,reusable:false,
        };
        let effects::Admission::Granted(permit)=effects::admit(db,req,lease,dispatch)?else{return Err(Error::missing())};
        let id=permit.operation["id"].as_str().unwrap();
        permit.grant.consume(&effects::authority(db,req,lease,id)?,&proposal).unwrap();
        let op=effects::settle(db,req,Owner::Run(lease),id,effects::Outcome::Succeeded,
            json!({"path":path,"digest":bytes_digest(text.as_bytes()),"text":text,
            "start_line":1,"end_line":text.lines().count(),"truncated":false}))?;
        zeekagent_storage::verification::bind_read(db,req,lease,&op)?;
        execution::finish_attempt(db,req,lease,&permit.attempt_id,"succeeded",None,None)?;
        Ok(())
    }).await?;
    Ok(cleaned)
}

async fn conclude(trial: &Trial, review: pipeline::Review, proposal: Value) -> Result<Value> {
    let actor = review.clone();
    let material = trial
        .apply(move |db, req, lease| pipeline::material(db, req, lease, &actor))
        .await?;
    let checked = material.inspect(&trial.store).await?.decide(proposal)?;
    let current = view(trial, &trial.parent).await?;
    trial
        .apply(move |db, req, lease| pipeline::settle(db, req, lease, &current, &review, checked))
        .await
}
fn finding(path: &str, quote: &str) -> Value {
    json!({"finding":"A review must be completed before renewal.","citations":[{"path":path,"quote":quote}]})
}

#[tokio::test]
async fn an_independent_module_reader_reuses_only_its_own_receipts_and_never_issues_global_acceptance()
 {
    run(async|trial|{
        configure(trial,proposal("main",SOURCE)).await?;
        deliver(trial,&trial.parent).await?;
        let work=next(trial).await?.unwrap();
        assert_ne!(work.invocation(),trial.parent);
        assert_eq!(next(trial).await?.unwrap().invocation(),work.invocation());
        observe(trial,&work,SOURCE).await?;
        let result=conclude(trial,work,finding(SOURCE,"A review is required.")).await?;
        assert_eq!(result["status"],"passed","{result}");
        assert_eq!(accept(trial).await?["status"],"accepted");
        assert!(next(trial).await?.is_none());
        trial.apply(|db,_,lease|{
            assert!(!delegations::unsettled(db,&lease.run_id,lease.generation)?);
            let counts:(u64,u64)=db.query_row(
              "SELECT (SELECT count(*) FROM zeek_module_evidence),(SELECT count(*) FROM zeek_verification_evidence)",
              [],|r|Ok((r.get(0)?,r.get(1)?)))?;
            assert_eq!(counts,(1,0));
            assert!(zeekagent_storage::verification::checkpoint(db,&lease.run_id)?.is_null());
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn a_changed_file_between_read_and_report_is_never_marked_as_passing() {
    run(async |trial| {
        configure(trial, proposal("main", SOURCE)).await?;
        deliver(trial, &trial.parent).await?;
        let work = next(trial).await?.unwrap();
        observe(trial, &work, SOURCE).await?;
        std::fs::write(trial.project.join(SOURCE), "This file was replaced.").unwrap();
        let result = conclude(trial, work, finding(SOURCE, "A review is required.")).await?;
        assert_eq!(result["status"], "stale");
        assert!(accept(trial).await.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_review_of_a_private_delivery_can_only_read_the_closed_immutable_candidate() {
    run(async |trial| {
        configure(trial, proposal("feature", LEAF)).await?;
        trial.assign("assigned", owned()).await?;
        let child = trial.claim_child().await?.unwrap();
        trial.write_candidate(&child).await?;
        deliver(trial, child.invocation()).await?;
        let worker = child.clone();
        trial
            .apply(move |db, req, lease| {
                delegations::settle(
                    db,
                    req,
                    lease,
                    &worker,
                    delegations::Outcome::Succeeded(json!({"summary":"Delivered."})),
                )
            })
            .await?;
        let work = next(trial).await?.unwrap();
        let text = observe(trial, &work, LEAF).await?;
        assert_eq!(text.as_bytes(), CONTENT);
        assert!(!trial.project.join(LEAF).exists());
        let result = conclude(trial, work, finding(LEAF, &text)).await?;
        assert_eq!(result["status"], "passed");
        // A private success is not a receipt for materializing the result.
        assert!(accept(trial).await.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn command_scopes_require_a_real_process_even_when_the_model_submits_success() {
    run(async |trial| {
        let mut plan = proposal("main", SOURCE);
        let check = &mut plan["plan"]["scopes"][0]["check"];
        check["executor"] = json!("command");
        check["command"] = json!({"program":"python","argv":["README.md"]});
        configure(trial, plan).await?;
        deliver(trial, &trial.parent).await?;
        let worker = next(trial).await?.unwrap();
        assert_eq!(worker.command().unwrap()["input_paths"], json!([SOURCE]));
        assert_eq!(
            worker.tools().iter().collect::<Vec<_>>(),
            ["run_validation"]
        );
        let result = conclude(
            trial,
            worker,
            json!({"status":"passed","process_id":"invented"}),
        )
        .await?;
        assert_eq!(result["status"], "blocked");
        assert!(accept(trial).await.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn ordinary_implementation_workers_cannot_discover_versioned_publication() {
    run(async |trial| {
        let actor = trial.begin_child().await?;
        assert!(!actor.mandate().tools.contains("publish_module_delivery"));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_delivered_version_uses_only_its_actual_private_candidate_and_cannot_self_approve() {
    run(async |trial| {
        configure(trial, proposal("feature", LEAF)).await?;
        trial.assign("assigned", owned()).await?;
        let child = trial.claim_child().await?.unwrap();
        assert!(child.mandate().tools.contains("publish_module_delivery"));
        trial.write_candidate(&child).await?;
        let published = deliver(trial, child.invocation()).await?;
        assert_eq!(published["snapshot"]["source_task_id"], child.id());
        assert_eq!(
            published["snapshot"]["files"][LEAF]["digest"],
            bytes_digest(CONTENT)
        );
        assert_eq!(deliver(trial, child.invocation()).await?, published);
        assert_eq!(deliver(trial, &trial.parent).await.unwrap_err().status, 403);
        assert!(
            action(
                trial,
                child.invocation(),
                "accept_module_delivery",
                json!({"module_id":"note","version":1}),
                "forge"
            )
            .await
            .is_err()
        );
        assert!(accept(trial).await.is_err());
        assert!(!trial.project.join(LEAF).exists());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn changed_files_mark_the_recorded_version_stale_instead_of_accepting_it() {
    run(async |trial| {
        configure(trial, proposal("main", SOURCE)).await?;
        let version = deliver(trial, &trial.parent).await?;
        assert_eq!(
            version["snapshot"]["files"][SOURCE]["digest"],
            bytes_digest(BODY.as_bytes())
        );
        assert!(accept(trial).await.is_err());
        std::fs::write(trial.project.join(SOURCE), "Unexpected edit.").unwrap();
        let current = action(
            trial,
            &trial.parent,
            "get_module_pipeline",
            json!({}),
            "observe",
        )
        .await?;
        assert_eq!(current["modules"][0]["status"], "stale");
        assert_eq!(current["complete"], false);
        trial
            .apply(|db, _, lease| {
                assert!(delegations::unsettled(db, &lease.run_id, lease.generation)?);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn invisible_module_contracts_cannot_be_installed_through_storage_in_minimal_mode() {
    with_workspace(false, "sim", "workspace_full", async |trial| {
        let denied = configure(trial, proposal("main", SOURCE))
            .await
            .unwrap_err();
        assert_eq!(denied.status, 403);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn changing_a_versioned_plan_cannot_remove_a_required_check() {
    run(async |trial| {
        let before = configure(trial, proposal("main", SOURCE)).await?;
        let mut changed = proposal("main", SOURCE);
        changed["expected_revision"] = before["revision"].clone();
        changed["plan"]["scopes"] = json!([]);
        assert!(
            action(
                trial,
                &trial.parent,
                "configure_module_pipeline",
                changed,
                "modify"
            )
            .await
            .is_err()
        );
        let retained = action(
            trial,
            &trial.parent,
            "get_module_pipeline",
            json!({}),
            "confirm",
        )
        .await?;
        assert_eq!(before, retained);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_live_module_policy_cannot_inject_a_new_command_after_admission() {
    run(async |trial| {
        trial.apply(|db,_,_|{
            let checks=json!([{"name":"after","stage":"lint","executor":"command","required":true,
                "instructions":"Only available to future tasks.","command":{"program":"node","argv":["--test"]}}]);
            db.execute("UPDATE zeek_settings SET body=json_set(body,'$.pipeline.verification.checks',json(?))",
                [checks.to_string()])?;
            Ok(())
        }).await?;
        let result=configure(trial,proposal("main",SOURCE)).await;
        assert!(matches!(result, Err(ref err) if err.status==409),"{result:?}");
        Ok(())
    }).await
}

#[tokio::test]
async fn a_module_command_never_expands_an_explicit_file_list() {
    run(async |trial| {
        std::fs::write(trial.project.join(LEAF),CONTENT).unwrap();
        let mut selected=proposal("main",SOURCE);
        selected["plan"]["modules"][0]["files"]=json!([SOURCE,LEAF]);
        selected["plan"]["scopes"][0]["check"]=json!({
            "name":"fixed","stage":"lint","executor":"command","instructions":"Check only the declared document.",
            "command":{"program":"node","argv":["--check",SOURCE],"input_paths":[SOURCE]}
        });
        configure(trial,selected).await?;
        deliver(trial,&trial.parent).await?;
        let review=next(trial).await?.unwrap();
        assert_eq!(review.command().unwrap()["input_paths"],json!([SOURCE]));
        Ok(())
    }).await
}
