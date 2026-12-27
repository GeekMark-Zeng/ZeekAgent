include!("verification/fixture.rs");
#[path = "delegations/modules.rs"]
mod modules;
use zeekagent_delegation::TaskContract;
use zeekagent_storage::{
    artifacts,
    delegations::{self, Child},
};

const LEAF: &str = "result.txt";
const CONTENT: &[u8] = b"candidate content";

async fn run(check: impl AsyncFnOnce(&Trial) -> Result<()>) {
    with_workspace(false, "standard", "workspace_full", check).await
}

#[tokio::test]
async fn pending_delegation_pins_the_admitted_provider_across_scope_migration() {
    run(async |trial| {
        let task = trial.assign("pending", contract(LEAF)).await?;
        let mut req = command(&trial.store, "previewProviderScopeMigration");
        req.path.insert(
            "provider_id".into(),
            trial.lease.configuration["model_source_id"]
                .as_str()
                .unwrap()
                .into(),
        );
        req.body =
            json!({"write_scope":{"scope":"workspace","workspace_id":trial.lease.workspace_id}});
        req.version = trial.lease.configuration["model_revision"].as_i64();
        let plan = trial
            .store
            .read(move |db| providers::handle(db, &req))
            .await?;
        let label = format!("task:{}", task["id"].as_str().unwrap());
        assert!(
            plan.body["blockers"]
                .as_array()
                .unwrap()
                .contains(&json!(label))
        );
        Ok(())
    })
    .await
}

fn contract(path: &str) -> TaskContract {
    serde_json::from_value(json!({
        "title":"Record","purpose":"implementation","task":"Create the result.",
        "writable_paths":[path],"read_paths":[{"kind":"file","path":path}],
        "acceptance_criteria":["A result exists."]
    }))
    .unwrap()
}

impl Trial {
    async fn assign(&self, key: &str, task: TaskContract) -> Result<Value> {
        let parent = self.parent.clone();
        let key = key.to_owned();
        self.apply(move |db, req, lease| delegations::start(db, req, lease, &parent, &key, task))
            .await
    }

    async fn claim_child(&self) -> Result<Option<Arc<Child>>> {
        let parent = self.parent.clone();
        let snapshot = self.snapshot.clone();
        self.apply(move |db, req, lease| {
            delegations::claim(db, req, lease, &parent, Some(&snapshot)).map(|v| v.map(Arc::new))
        })
        .await
    }

    async fn begin_child(&self) -> Result<Arc<Child>> {
        self.assign("original", contract(LEAF)).await?;
        self.claim_child().await?.ok_or_else(Error::missing)
    }

    async fn write_candidate(&self, child: &Child) -> Result<String> {
        Ok(self.perform_candidate(child, false).await?.0)
    }

    async fn perform_candidate(
        &self,
        child: &Child,
        private_output: bool,
    ) -> Result<(String, Option<String>)> {
        let tree = delegations::private_tree(&self.store, self.lease.clone(), child.invocation())
            .await?
            .unwrap();
        assert!(!tree.path.join(SOURCE).exists() && tree.path != self.project);
        let actor = child.invocation().to_owned();
        let capture = self.capture.clone();
        let (operation,attempt)=self.apply(move|db,req,lease|{
            let id=delegations::candidate_task_id(db,&actor)?.ok_or_else(Error::missing)?;
            let proposal=ProposedAction{workspace_id:lease.workspace_id.clone().unwrap(),
                tool:"write_file".into(),effect:Effect::FileWrite,targets:Targets::AllInside,high_risk:false,
                fingerprint:[4;32]};
            let plan=effects::Dispatch{
                public_call:None,
               key:"child/create",invocation:&actor,proposal:&proposal,arguments:json!({"path":LEAF}),
               target:json!({"path":LEAF,"workspace_id":lease.workspace_id}),
               context:json!({"candidate_task_id":id,"capture_digest":capture,
                   "working_copy_id":lease.working_copy_id,"mode":lease.configuration["execution_mode"]}),
               permission_revision:execution::permission_revision(db,&lease.session_id)?,read_only:false,reusable:false,
            };
            let effects::Admission::Granted(permit)=effects::admit(db,req,lease,plan)? else{return Err(Error::missing())};
            let key=permit.operation["id"].as_str().unwrap();
            permit.grant.consume(&effects::authority(db,req,lease,key)?,&proposal).unwrap();
            Ok((key.to_owned(),permit.attempt_id))
        }).await?;
        let output = artifacts::prepare_output(
            &self.store,
            Owner::Run(&self.lease),
            &operation,
            LEAF,
            "application/octet-stream",
            CONTENT,
            4096,
        )?;
        let private = if private_output {
            let data = artifacts::prepare_output(
                &self.store,
                Owner::Run(&self.lease),
                &operation,
                "result.log",
                "text/plain",
                b"implementation notes",
                4096,
            )?;
            Some(
                self.apply(move |db, req, lease| {
                    let result = artifacts::attach(
                        db,
                        req,
                        Owner::Run(lease),
                        &data,
                        json!({"stream":"stdout"}),
                    )?;
                    Ok(result["id"].as_str().unwrap().to_owned())
                })
                .await?,
            )
        } else {
            None
        };
        let id = operation.clone();
        self.apply(move |db, req, lease| {
            effects::save_file_intent(
                db,
                req,
                lease,
                effects::FileIntent {
                    operation_id: id,
                    path: LEAF.into(),
                    fingerprint: [4; 32],
                    before: None,
                    after: Some(output),
                    created_parents: vec![],
                    staging_path: None,
                },
            )
        })
        .await?;
        std::fs::write(tree.path.join(LEAF), CONTENT).unwrap();
        drop(tree);
        let id = operation.clone();
        let receipt = private.clone();
        self.apply(move |db, req, lease| {
            let mut value = effects::file_result(db, &id)?;
            if let Some(attached) = receipt {
                value["stdout_artifact_id"] = json!(attached);
            }
            effects::settle(
                db,
                req,
                Owner::Run(lease),
                &id,
                effects::Outcome::Succeeded,
                value,
            )?;
            execution::finish_attempt(db, req, lease, &attempt, "succeeded", None, None)?;
            Ok(())
        })
        .await?;
        Ok((operation, private))
    }
}

#[tokio::test]
async fn a_child_operation_output_cannot_be_laundered_as_an_unrelated_sibling_input() {
    run(async |trial| {
        let actor = trial.begin_child().await?;
        let evidence = trial.perform_candidate(&actor, true).await?.1.unwrap();
        let mut assignment = contract("independent.txt");
        assignment.input_artifact_ids.push(evidence);
        let failed = trial.assign("other", assignment).await.unwrap_err();
        assert_eq!(failed.status, 403);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_worker_keeps_its_fence_to_settle_but_loses_discovery_rights_on_cancellation() {
    run(async|trial|{
        let owner=trial.lease.clone();
        assert!(trial.apply(|db,_,lease|execution::live_permission(db,lease)).await.is_ok());
        trial.apply(|db,req,lease|{
            let mut cancel=Call::new("cancelRun");
            cancel.epoch=req.epoch.clone();
            cancel.path.insert("run_id".into(),lease.run_id.clone());
            cancel.version=lease.run["version"].as_i64();
            cancel.body=json!({"expected_version":cancel.version,"expected_generation":lease.generation});
            execution::handle(db,&cancel)?;
            Ok(())
        }).await?;
        trial.store.read(move|db|{
            let current:(String,String)=db.query_row("SELECT status,worker_owner FROM zeek_runs WHERE id=?",
                [&owner.run_id],|r|Ok((r.get(0)?,r.get(1)?)))?;
            assert_eq!(current,("cancelling".to_owned(),owner.token.clone()));
            assert!(execution::live_permission(db,&owner).is_err());
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn artifact_reader_rechecks_private_ownership_after_resolving_the_operation() {
    run(async |trial| {
        let actor = trial.begin_child().await?;
        let id = trial.perform_candidate(&actor, true).await?.1.unwrap();
        let (_, bytes) =
            delegations::read_artifact(&trial.store, &trial.lease, actor.invocation(), &id).await?;
        assert_eq!(bytes, b"implementation notes");
        assert_eq!(
            delegations::read_artifact(&trial.store, &trial.lease, &trial.parent, &id)
                .await
                .unwrap_err()
                .status,
            403
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_child_candidate_does_not_appear_as_a_published_main_change() {
    run(async |trial| {
        let child = trial.begin_child().await?;
        trial.write_candidate(&child).await?;
        assert!(!trial.project.join(LEAF).exists());
        let (count, events) = trial
            .apply(|db, _, lease| {
                let count = execution::recorded_changes(db, &lease.run_id)?["total"]
                    .as_u64()
                    .unwrap();
                let total = db.query_row(
                    "SELECT count(*) FROM zeek_events WHERE type='files.changed' AND run_id=?",
                    [&lease.run_id],
                    |r| r.get::<_, u64>(0),
                )?;
                Ok((count, total))
            })
            .await?;
        assert_eq!((count, events), (0, 0));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn legacy_turn_and_steering_sources_rebind_without_recounting_materialized_messages() {
    run(async |trial| {
        let mut steer = command(&trial.store, "submitRunInput");
        steer
            .path
            .insert("run_id".into(), trial.lease.run_id.clone());
        steer.body = json!({"kind":"steer","expected_generation":trial.lease.generation,
            "input":{"content_blocks":[{"type":"text","text":"Do not write the output."}]}});
        trial
            .apply(move |db, req, lease| {
                steer.version = Some(db.query_row(
                    "SELECT version FROM zeek_runs WHERE id=?",
                    [&lease.run_id],
                    |r| r.get(0),
                )?);
                execution::handle(db, &steer)?;
                let boundary = execution::boundary(db, req, lease, true)?;
                let lease = &boundary.lease;
                let input = boundary.applied[0]["id"].as_str().unwrap();
                let scope = lease.configuration["development_id"].as_str().unwrap();
                let prior = json!({"scope_id":scope,"revision":3,"sequence":2,"processed":0,
              "inputs":[{"kind":"turn","id":lease.turn_id,"run_id":lease.run_id},
                        {"kind":"input","id":input,"run_id":lease.run_id}]});
                db.execute(
                    "INSERT INTO zeek_task_constraints(scope_id,session_id,snapshot_json)
                VALUES(?,?,?)",
                    [scope, &lease.session_id, &prior.to_string()],
                )?;
                let state = delegations::track_inputs(db, req, lease)?;
                let sources = delegations::pending_sources(db, lease, &state)?;
                assert_eq!(sources[&lease.turn_id], QUESTION);
                assert_eq!(sources[input], "Do not write the output.");
                assert_eq!(state.sequence, 2);
                assert_eq!(state.revision, 3);
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn live_goal_command_is_limited_to_the_selected_execution_and_policy_revision() {
    use zeekagent_storage::{verification, workflows};
    run(async |trial| {
        let lease = &trial.lease;
        let policy = lease.configuration["verification_policy"].clone();
        let version = policy["revision"].as_i64().unwrap();
        assert_eq!(policy["strategy"], "standard");
        let submit = async |key: &str| {
            let mut call = command(&trial.store, "executeCommand");
            call.body = json!({"name":"goal","session_id":lease.session_id,
                "args":{"action":"on","run_id":lease.run_id,
                "expected_policy_revision":version,"expected_generation":lease.generation,
                "development_id":lease.configuration["development_id"]}});
            let key = RequestKey::new("POST", "executeCommand", key, &call)?;
            workflows::dispatch(&trial.store, call, Some(key)).await
        };
        let first = submit("policy").await?;
        assert_eq!(first.body["data"]["policy"]["strategy"], "goal");
        assert_eq!(first.body["data"]["policy"]["revision"], version + 1);
        assert_eq!(first, submit("policy").await?);
        assert_eq!(submit("stale").await.unwrap_err().status, 412);
        trial
            .apply(move |db, req, lease| {
                assert_eq!(
                    verification::live_policy(db, lease)?,
                    first.body["data"]["policy"]
                );
                assert_eq!(lease.configuration["verification_policy"], policy);
                assert_eq!(
                    verification::current_policy(
                        db,
                        &lease.run_id,
                        lease.generation + 1,
                        &lease.configuration
                    )?,
                    policy
                );
                assert!(
                    execution::record_disposition(
                        db,
                        req,
                        lease,
                        "not_required",
                        "main",
                        json!({})
                    )
                    .is_err()
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn opaque_extension_tools_cannot_bypass_child_file_ownership() {
    run(async |trial| {
        trial.assign("active", contract(LEAF)).await?;
        let caller = trial.parent.clone();
        let active = trial
            .apply(move |db, _, lease| {
                delegations::guard(
                    db,
                    lease,
                    &caller,
                    "mcp_tool_abcdabcdabcdabcdabcdabcdabcdabcd",
                )
            })
            .await;
        assert!(active.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn task_scope_keeps_pending_inputs_read_only_until_bound_to_the_original_message() {
    run(async |trial| {
        let caller = trial.parent.clone();
        trial
            .apply(move |db, req, lease| {
                let state = delegations::track_inputs(db, req, lease)?;
                assert_eq!(state.sequence, 1);
                assert_eq!(state, delegations::track_inputs(db, req, lease)?);
                let pending = delegations::pending_sources(db, lease, &state)?;
                assert_eq!(pending.values().next().unwrap(), QUESTION);
                let limits = delegations::guard(db, lease, &caller, "write_file")?;
                assert!(!limits.writable(LEAF, zeekagent_security::FileEffect::Create, false));
                let rule = |e: &str| {
                    serde_json::from_value(json!({"action":"restrict","evidence":e,
                "write_scope":{"allow":[],"deny":[]},"release_ids":[],"question":""}))
                    .unwrap()
                };
                assert!(
                    delegations::decide_constraint(
                        db,
                        req,
                        lease,
                        state.revision,
                        rule("A different task")
                    )
                    .is_err()
                );
                let current =
                    delegations::decide_constraint(db, req, lease, state.revision, rule(QUESTION))?;
                assert!(!current.pending());
                assert!(delegations::guard(db, lease, &caller, "run_shell").is_err());
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn an_unpublished_candidate_cannot_be_waived_by_the_parent() {
    run(async |trial| {
        let _plan = trial.preview_publication().await?;
        let result = trial
            .apply(move |db, req, lease| {
                execution::record_disposition(db, req, lease, "not_required", "main", json!({}))
            })
            .await;
        assert!(result.is_err());
        Ok(())
    })
    .await
}

impl Trial {
    async fn instruction(&self, name: &str, key: &str, args: Value) -> Result<Value> {
        let caller = self.parent.clone();
        let (name, key) = (name.to_owned(), key.to_owned());
        self.apply(move |db, req, lease| {
            let c = delegations::Command {
                parent: &caller,
                name: &name,
                key: &key,
                arguments: &args,
            };
            match c.name {
                "get_agent_tasks" | "wait_agent_tasks" => delegations::events(db, req, lease, &c),
                _ => delegations::command(db, req, lease, &c),
            }
        })
        .await
    }
    async fn public_action(
        &self,
        op: &str,
        actor: &Child,
        revision: i64,
        mut body: Value,
    ) -> Result<Value> {
        let mut req = command(&self.store, op);
        body["expected_revision"] = json!(revision);
        body["expected_generation"] = json!(self.lease.generation);
        req.version = Some(revision);
        req.path.insert("task_id".into(), actor.id().into());
        req.body = body;
        self.store
            .write(move |db| Ok(delegations::handle(db, &req)?.body))
            .await
    }
}

#[tokio::test]
async fn controls_never_grant_a_duplicate_windows_leaf() {
    run(async |trial| {
        trial.assign("one", contract("Docs/file.txt")).await?;
        assert!(
            trial
                .assign("two", contract("docs/FILE.txt"))
                .await
                .is_err()
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn controls_keep_prior_receipts_but_do_not_assign_more_work_after_steering() {
    run(async |trial| {
        let args = json!(contract("first.txt"));
        let issued = trial
            .instruction("start_agent_task", "existing", args.clone())
            .await?;
        let mut change = command(&trial.store, "submitRunInput");
        change
            .path
            .insert("run_id".into(), trial.lease.run_id.clone());
        change.body = json!({"kind":"steer","expected_generation":trial.lease.generation,
            "input":{"content_blocks":[{"type":"text","text":"No new tasks."}]}});
        trial
            .apply(move |db, req, lease| {
                change.version = execution::validate_lease(db, req, lease)?["version"].as_i64();
                execution::handle(db, &change)?;
                Ok(())
            })
            .await?;
        assert_eq!(
            trial
                .instruction("start_agent_task", "existing", args)
                .await?,
            issued
        );
        let other = trial
            .instruction("start_agent_task", "new", json!(contract("second.txt")))
            .await;
        assert_eq!(other.unwrap_err().status, 409);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn controls_message_receipt_is_committed_with_the_child_state() {
    run(async |trial| {
        let child = trial.begin_child().await?;
        let original = trial
            .public_action(
                "sendAgentTaskMessage",
                &child,
                2,
                json!({"content":"Check the output.","client_message_id":"cli-1"}),
            )
            .await?;
        let actor = child.clone();
        let pending = trial
            .apply(move |db, _, lease| delegations::child_messages(db, lease, &actor))
            .await?;
        assert_eq!(pending["items"][0]["id"], original["id"]);
        assert_eq!(pending["items"][0]["delivered"], false);
        let cursor = pending["cursor"].as_u64().unwrap();
        let actor = child.clone();
        trial
            .apply(move |db, req, lease| {
                delegations::child_checkpoint(db, req, lease, &actor, json!({"saved":true}), cursor)
            })
            .await?;
        let history = trial
            .public_action("listAgentTaskMessages", &child, 2, json!({}))
            .await?;
        assert_eq!(history["items"][0]["delivered"], true);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn controls_wait_cursor_only_returns_changed_tasks() {
    run(async |trial| {
        let a = trial.assign("one", contract("alpha")).await?;
        let b = trial.assign("two", contract("beta")).await?;
        let first = trial
            .instruction("get_agent_tasks", "read", json!({"limit":1}))
            .await?;
        assert!(first["has_more"] == true && first["items"][0]["id"] == a["id"]);
        let second = trial
            .instruction(
                "wait_agent_tasks",
                "wait",
                json!({"after_cursor":first["cursor"]}),
            )
            .await?;
        assert_eq!(second["items"][0]["id"], b["id"]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn controls_cancellation_fences_admission_before_settlement() {
    run(async |trial| {
        let child = trial.begin_child().await?;
        assert!(
            trial
                .public_action("cancelAgentTask", &child, 1, json!({}))
                .await
                .is_err()
        );
        let row = trial
            .public_action("cancelAgentTask", &child, 2, json!({}))
            .await?;
        assert_eq!(row["status"], "cancelling");
        assert!(
            delegations::private_tree(&trial.store, trial.lease.clone(), child.invocation())
                .await
                .is_err()
        );
        let outcome = trial.deliver(child).await?;
        assert_eq!(outcome["status"], "cancelled");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn controls_resume_invalidates_only_the_old_worker_fence() {
    run(async|trial|{
        let child=trial.begin_child().await?;
        let old=trial.deliver(child.clone()).await?;
        let body=json!({"task_id":child.id(),"action":"resume","message":"Correct the previous output.",
            "expected_revision":old["revision"]});
        let initial=trial.instruction("reply_agent_task","reply",body.clone()).await?;
        let next=trial.claim_child().await?.unwrap();
        let replay=trial.instruction("reply_agent_task","reply",body.clone()).await?;
        assert_eq!(replay,initial);
        assert!(trial.instruction("reply_agent_task","next",body).await.is_err());
        assert_ne!(next.invocation(),child.invocation());
        assert!(trial.deliver(child).await.is_err());
        Ok(())
    }).await
}

#[tokio::test]
async fn controls_takeover_releases_only_the_settled_leaf() {
    run(async |trial| {
        let child = trial.begin_child().await?;
        trial.assign("other", contract("other.txt")).await?;
        let row = trial.deliver(child).await?;
        let work = delegations::prepare_delivery(
            &trial.store,
            trial.lease.clone(),
            &trial.parent,
            row["id"].as_str().unwrap(),
            row["revision"].as_u64().unwrap(),
            Some(&trial.snapshot),
            true,
        )
        .await?;
        let actor = trial.parent.clone();
        trial
            .apply(move |db, req, lease| {
                let task = delegations::accept(db, req, lease, work)?;
                assert_eq!(task["result"]["main_takeover"], true);
                let scope = delegations::guard(db, lease, &actor, "write_file")?;
                assert!(scope.writable(LEAF, zeekagent_security::FileEffect::Create, false));
                assert!(!scope.writable(
                    "other.txt",
                    zeekagent_security::FileEffect::Create,
                    false
                ));
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn controls_never_approve_silent_success_with_undelivered_inputs() {
    run(async|trial|{
        let child=trial.begin_child().await?;
        trial.instruction("send_agent_task_message","new",
            json!({"task_id":child.id(),"expected_revision":2,"content":"Changed requirement."})).await?;
        let result=trial.deliver(child).await?;
        assert_eq!(result["status"],"blocked");
        Ok(())
    }).await
}

impl Trial {
    async fn deliver(&self, child: Arc<Child>) -> Result<Value> {
        self.apply(move |db, req, lease| {
            delegations::settle(
                db,
                req,
                lease,
                &child,
                delegations::Outcome::Succeeded(json!({"summary":"Created one candidate file."})),
            )
        })
        .await
    }
    async fn preview_publication(&self) -> Result<delegations::Publication> {
        let child = self.begin_child().await?;
        self.write_candidate(&child).await?;
        let row = self.deliver(child).await?;
        delegations::prepare_accept(
            &self.store,
            self.lease.clone(),
            &self.parent,
            row["id"].as_str().unwrap(),
            row["revision"].as_u64().unwrap(),
            Some(&self.snapshot),
        )
        .await
    }
    async fn begin_publish(
        &self,
        plan: &delegations::Publication,
        content: &'static [u8],
    ) -> Result<(String, String)> {
        let actor = self.parent.clone();
        let (key, tool) = plan.calls().next().unwrap();
        assert_eq!(tool.name, "write_file");
        let key = key.to_owned();
        let permit = self
            .apply(move |db, req, lease| request_write(db, req, lease, &actor, &key, LEAF))
            .await?;
        let operation = permit.operation["id"].as_str().unwrap().to_string();
        let output = artifacts::prepare_output(
            &self.store,
            Owner::Run(&self.lease),
            &operation,
            LEAF,
            "application/octet-stream",
            content,
            4096,
        )?;
        let id = operation.clone();
        self.apply(move |db, req, lease| {
            effects::save_file_intent(
                db,
                req,
                lease,
                effects::FileIntent {
                    operation_id: id,
                    path: LEAF.into(),
                    fingerprint: [5; 32],
                    before: None,
                    after: Some(output),
                    created_parents: vec![],
                    staging_path: None,
                },
            )
        })
        .await?;
        Ok((operation, permit.attempt_id))
    }
}

#[tokio::test]
async fn publication_rejects_changed_bytes_even_for_the_same_authorized_target() {
    run(async |trial| {
        let plan = trial.preview_publication().await?;
        assert!(
            trial
                .begin_publish(&plan, b"unexpected payload")
                .await
                .is_err()
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn accepting_requires_a_receipt_for_every_file() {
    run(async |trial| {
        let plan = trial.preview_publication().await?;
        let result = trial
            .apply(move |db, req, lease| delegations::accept(db, req, lease, plan))
            .await;
        assert!(result.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn parent_cannot_bypass_the_publication_key() {
    run(async |trial| {
        let _plan = trial.preview_publication().await?;
        let actor = trial.parent.clone();
        let result = trial
            .apply(move |db, req, lease| request_write(db, req, lease, &actor, "main/bypass", LEAF))
            .await;
        assert!(result.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn accepted_bytes_become_one_published_change() {
    run(async |trial| {
        let plan = trial.preview_publication().await?;
        let (op, attempt) = trial.begin_publish(&plan, CONTENT).await?;
        std::fs::write(trial.project.join(LEAF), CONTENT).unwrap();
        let count = trial
            .apply(move |db, req, lease| {
                let result = effects::file_result(db, &op)?;
                effects::settle(
                    db,
                    req,
                    Owner::Run(lease),
                    &op,
                    effects::Outcome::Succeeded,
                    result,
                )?;
                execution::finish_attempt(db, req, lease, &attempt, "succeeded", None, None)?;
                let settled = delegations::accept(db, req, lease, plan)?;
                assert_eq!(settled["status"], "accepted");
                let changes = execution::recorded_changes(db, &lease.run_id)?;
                assert_eq!(changes["files"][0]["after_hash"], bytes_digest(CONTENT));
                Ok(changes["total"].as_u64())
            })
            .await?;
        assert_eq!(count, Some(1));
        Ok(())
    })
    .await
}

fn request_write(
    db: &rusqlite::Connection,
    req: &Call,
    lease: &Lease,
    actor: &str,
    key: &str,
    path: &str,
) -> Result<effects::Admitted> {
    let proposal = ProposedAction {
        workspace_id: lease.workspace_id.clone().unwrap(),
        tool: "write_file".into(),
        effect: Effect::FileWrite,
        targets: Targets::AllInside,
        high_risk: false,
        fingerprint: [5; 32],
    };
    let plan = effects::Dispatch {
        public_call: None,
        key,
        invocation: actor,
        proposal: &proposal,
        arguments: json!({"path":path}),
        target: json!({"path":path,"workspace_id":lease.workspace_id}),
        context: json!({"working_copy_id":lease.working_copy_id,"mode":lease.configuration["execution_mode"]}),
        permission_revision: execution::permission_revision(db, &lease.session_id)?,
        read_only: false,
        reusable: false,
    };
    let effects::Admission::Granted(permit) = effects::admit(db, req, lease, plan)? else {
        return Err(Error::missing());
    };
    Ok(*permit)
}

#[tokio::test]
async fn child_admission_rejects_a_live_workspace_as_the_candidate() {
    run(async |trial| {
        let child = trial.begin_child().await?;
        let active = trial
            .apply(move |db, req, lease| {
                request_write(db, req, lease, child.invocation(), "child/live", LEAF)
            })
            .await;
        assert!(active.is_err());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_private_candidate_snapshot_cannot_be_promoted_to_formal_evidence() {
    run(async |trial| {
        let child = trial.begin_child().await?;
        let (candidate, capture) = capture(&trial.store, Some(trial.lease.clone())).await?;
        let parent = trial.parent.clone();
        let rejected = trial
            .apply(move |db, req, lease| {
                db.execute(
                    "INSERT INTO zeek_candidate_inputs(snapshot_id,task_id) VALUES(?,?)",
                    [&candidate, child.id()],
                )?;
                let policy = zeekagent_storage::verification::requirements(db, req, lease, false)?;
                Ok(zeekagent_storage::verification::prepare(
                    db,
                    req,
                    lease,
                    &zeekagent_storage::verification::ReviewRequest {
                        invocation_id: parent,
                        snapshot_id: candidate,
                        capture_digest: capture,
                        policy_digest: bytes_digest(b"policy"),
                        environment_digest: bytes_digest(b"tools"),
                        readable: [SOURCE.to_string()].into(),
                        requirements: policy,
                    },
                )
                .is_err())
            })
            .await?;
        assert!(rejected);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn child_instruction_projection_uses_only_declared_documents_from_the_frozen_tree() {
    run(async |trial| {
        const RULE: &str = "AGENTS.md";
        let target = trial.apply(move |db, req, lease| {
            execution::capture_target(db, req, Owner::Run(lease), CaptureStage::Current)
        }).await?;
        let snapshot = target.snapshot_id.clone();
        let files = [(RULE, "Frozen instructions."), (SOURCE, BODY), ("other/AGENTS.md", "Unrelated.")];
        let rows = files.map(|(path, text)| json!({
            "path":path, "byte_length":text.len(), "executable":false, "digest":bytes_digest(text.as_bytes())
        }));
        let manifest = json!({"schema_version":1, "directories":["other"], "files":rows});
        let hash = digest(&manifest);
        let mut copy = execution::prepare_copy(&trial.store, target, manifest, &hash)?;
        for (path, text) in files {
            copy.file(path, text.as_bytes())?;
        }
        let copy = copy.finish()?;
        trial.apply(move |db, req, lease| {
            execution::complete_capture(db, req, Owner::Run(lease), &copy)
        }).await?;
        let mut allowed = serde_json::to_value(contract(LEAF))?;
        allowed["read_paths"] = json!([
            {"kind":"file","path":LEAF},{"kind":"file","path":SOURCE},{"kind":"file","path":RULE}
        ]);
        trial.assign("instructions", serde_json::from_value(allowed)?).await?;
        let parent = trial.parent.clone();
        let child = trial.apply(move |db, req, lease| {
            delegations::claim(db, req, lease, &parent, Some(&snapshot))
        }).await?.unwrap();
        std::fs::write(trial.project.join(RULE), "Changed in live workspace.").unwrap();
        let view = trial.apply(move |db, req, lease| {
            let names = vec![RULE.into(), SOURCE.into(), "other/AGENTS.md".into()];
            delegations::PrivateInstructions::select(db, req, lease, child.invocation(), names)
        }).await?;
        let mut received = Vec::new();
        view.visit(trial.store.directory(), |path, bytes| {
            received.push((path.to_owned(), bytes));
            Ok(())
        })?;
        assert_eq!(received, vec![(RULE.to_string(), Some(b"Frozen instructions.".to_vec()))]);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn candidate_bytes_are_reconstructed_after_a_temp_tree_closes() {
    run(async |trial| {
        let child = trial.begin_child().await?;
        trial.write_candidate(&child).await?;
        let tree = delegations::private_tree(&trial.store, trial.lease.clone(), child.invocation())
            .await?
            .unwrap();
        assert_eq!(std::fs::read(tree.path.join(LEAF)).unwrap(), CONTENT);
        assert!(!trial.project.join(LEAF).exists());
        Ok(())
    })
    .await
}
