use super::*;
use crate::review::{
    ReviewHost,
    tests::{Host, workspace_mode},
};
use std::{
    sync::atomic::{AtomicUsize, Ordering},
    time::Duration,
};
use tokio::sync::Barrier;
use zeekagent_model_api::{Completion, Message};

struct Local<'a> {
    host: &'a Host,
    started: AtomicUsize,
    release: Barrier,
    invalid_scope: bool,
    failed_scope: bool,
}

impl<'a> Local<'a> {
    fn new(host: &'a Host, count: usize) -> Self {
        Self {
            host,
            started: AtomicUsize::new(0),
            release: Barrier::new(count),
            invalid_scope: false,
            failed_scope: false,
        }
    }
}

impl TaskHost for Local<'_> {
    fn tools(&self, _: &Lease) -> BTreeSet<String> {
        ["read_file", "write_file", "start_agent_task"]
            .into_iter()
            .map(String::from)
            .collect()
    }
    async fn snapshot(&self, owner: Arc<Lease>) -> Result<String> {
        Ok(ReviewHost::snapshot(self.host, owner).await?.snapshot_id)
    }
    async fn generate(
        &self,
        _: Arc<Lease>,
        _: &str,
        request: &ModelRequest,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<ModelResponse> {
        self.started.fetch_add(1, Ordering::SeqCst);
        let mut calls = vec![];
        if key.starts_with("scope/") {
            if self.failed_scope {
                return Err(Error::new(422, "model_failed", "The request was rejected."));
            }
            assert_eq!(request.tools.len(), 1);
            let quote = if self.invalid_scope {
                "No such trusted message."
            } else {
                "Read policy.md"
            };
            let args = json!({"action":"restrict","evidence":quote,"write_scope":{"allow":[],"deny":[]},
                "release_ids":[],"question":""});
            calls.push(ToolCall {
                call_id: "resolve".into(),
                name: "resolve_task_scope".into(),
                arguments: args.as_object().unwrap().clone(),
            });
        } else {
            assert!(
                request
                    .tools
                    .iter()
                    .all(|t| matches!(t.name.as_str(), "read_file" | "report_agent_blocked"))
            );
            if !matches!(request.messages.last(), Some(Message::Tool { .. })) {
                tokio::select! {
                    _=self.release.wait()=>{},
                    _=cancel.wait()=>return Err(invalid()),
                };
                calls.push(ToolCall {
                    call_id: "first".into(),
                    name: "read_file".into(),
                    arguments: json!({"path":"policy.md"}).as_object().unwrap().clone(),
                });
            }
        }
        Ok(ModelResponse {
            response_id: None,
            text: "Signature required.".into(),
            reasoning_summary: String::new(),
            usage: Default::default(),
            completion: Completion::Completed { tool_calls: calls },
        })
    }
    async fn inspect(
        &self,
        owner: Arc<Lease>,
        actor: &str,
        tool: &ToolCall,
        _: &str,
        _: &Cancellation,
    ) -> Result<Value> {
        assert_eq!(tool.name, "read_file");
        let tree = delegations::private_tree(&self.host.store, owner, actor)
            .await?
            .ok_or_else(invalid)?;
        let text = std::fs::read_to_string(tree.path.join("policy.md")).unwrap();
        assert!(text.contains("signed manifest"));
        Ok(json!({"text":text}))
    }
}

#[tokio::test]
async fn waiting_parent_runs_two_isolated_children_without_a_second_run_slot() {
    workspace_mode("workspace_full","standard",false,async|fixture,owner,parent|{
        let host=Local::new(fixture,2);
        let store=&fixture.store;
        let signal=Cancellation::new();
        let main=async{
            for key in ["first","second"]{
                coordinate(&host,store,owner.clone(),delegations::Command{parent,name:"start_agent_task",arguments:&json!({
                    "title":key,"task":"Review policy.md.","purpose":"analysis",
                    "read_paths":[{"kind":"file","path":"policy.md"}],
                    "acceptance_criteria":["State the required manifest."]}),key},&signal).await?;
            }
            let mut cursor=0;
            let mut complete=BTreeSet::new();
            while complete.len()!=2{
                let page=coordinate(&host,store,owner.clone(),delegations::Command{parent,name:"wait_agent_tasks",arguments:&json!({
                    "timeout_seconds":3,"after_cursor":cursor}),key:"wait"},&signal).await?;
                let items=page["items"].as_array().unwrap();
                assert!(!items.is_empty());
                cursor=page["cursor"].as_u64().unwrap();
                for row in items{
                    let id=row["id"].as_str().unwrap();
                    assert!(!matches!(row["status"].as_str(),Some("failed"|"blocked"|"unknown")));
                    if row["status"]=="succeeded"&&complete.insert(id.to_owned()){
                        let result=coordinate(&host,store,owner.clone(),delegations::Command{parent,name:"reply_agent_task",
                            arguments:&json!({"task_id":id,"expected_revision":row["revision"],"action":"accept"}),
                            key:&format!("accept/{id}")},&signal).await?;
                        assert_eq!(result["status"],"accepted");
                    }
                }
            }
            Ok(())
        };
        tokio::time::timeout(Duration::from_secs(6),drive(&host,store,owner.clone(),parent,&signal,Box::pin(main)))
            .await.expect("child scheduling stalled")?;
        assert_eq!(host.started.load(Ordering::SeqCst),4);
        Ok(())
    }).await
}

#[tokio::test]
async fn scope_decision_persists_across_two_calls_without_an_extra_model_exchange() {
    workspace_mode(
        "workspace_full",
        "sim",
        false,
        async |fixture, owner, parent| {
            let host = Local::new(fixture, 1);
            let store = &fixture.store;
            let req = call(store, "inputs");
            let active = owner.clone();
            store
                .write(move |db| delegations::track_inputs(db, &req, &active))
                .await?;
            for _ in 0..2 {
                let question =
                    resolve_scope(&host, store, owner.clone(), parent, &Cancellation::new())
                        .await?;
                assert!(question.is_none())
            }
            let actor = parent.to_string();
            let scope = store
                .read(move |db| delegations::guard(db, &owner, &actor, "write_file"))
                .await?;
            assert!(!scope.writable("policy.md", zeekagent_security::FileEffect::Write, false));
            assert_eq!(host.started.load(Ordering::SeqCst), 1);
            Ok(())
        },
    )
    .await
}

impl TaskHost for Host {
    fn tools(&self, lease: &Lease) -> BTreeSet<String> {
        ReviewHost::tools(self, lease)
    }
    async fn module_capture(&self, owner: Arc<Lease>) -> Result<delegations::pipeline::Capture> {
        let scope = ReviewHost::snapshot(self, owner).await?;
        Ok(delegations::pipeline::Capture {
            snapshot_id: scope.snapshot_id,
            environment_digest: scope.environment_digest,
            policy_digest: scope.policy_digest,
            capture_digest: scope.capture_digest,
        })
    }
    async fn snapshot(&self, owner: Arc<Lease>) -> Result<String> {
        Ok(ReviewHost::snapshot(self, owner).await?.snapshot_id)
    }
    async fn generate(
        &self,
        owner: Arc<Lease>,
        actor: &str,
        request: &ModelRequest,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<ModelResponse> {
        ReviewHost::generate(self, owner, actor, request, key, cancel).await
    }
    async fn inspect(
        &self,
        owner: Arc<Lease>,
        actor: &str,
        tool: &ToolCall,
        key: &str,
        cancel: &Cancellation,
    ) -> Result<Value> {
        ReviewHost::inspect(self, owner, actor, tool, key, cancel).await
    }
}

#[tokio::test]
async fn a_scoped_worker_reviews_once_and_cannot_copy_its_signed_result_to_main_acceptance() {
    workspace_mode(
        "workspace_full",
        "standard",
        false,
        async |host, owner, parent| {
            let rule = "Read policy.md and identify the required manifest.";
            let plan = json!({"plan":{"design_summary":"Verify the rule.","requirements":{"r":rule},
          "modules":[{"id":"doc","files":["policy.md"],"owner_key":"main","objective":rule,
              "acceptance_criteria":[rule],"parallel_notes":"Separate document."}],
          "scopes":[{"id":"verify","level":"module","module_ids":["doc"],"requirement_ids":["r"],
              "check":{"name":"v","stage":"review","instructions":rule}}]}});
            let stop = Cancellation::new();
            let issue = async |name: &str, key: &str, arguments: Value| {
                module_tool(
                    host,
                    &host.store,
                    owner.clone(),
                    delegations::Command {
                        parent,
                        name,
                        key,
                        arguments: &arguments,
                    },
                    &stop,
                )
                .await
            };
            issue("configure_module_pipeline", "setup", plan).await?;
            let delivery = json!({"module_id":"doc","summary":"Ready for review."});
            let original = issue("publish_module_delivery", "published", delivery.clone()).await?;
            assert_eq!(
                original,
                issue("publish_module_delivery", "published", delivery).await?
            );
            let current = issue(
                "accept_module_delivery",
                "accept",
                json!({"module_id":"doc","version":1}),
            )
            .await?;
            assert_eq!(current["status"], "accepted");
            let final_state = issue("get_module_pipeline", "inspect", json!({})).await?;
            assert_eq!(final_state["complete"], true);
            let identities =
                host.store
                    .read(move |db| {
                        Ok(db.query_row(
            "SELECT (SELECT count(*) FROM zeek_module_reviews WHERE status='passed'),
                    (SELECT count(*) FROM zeek_verification_steps),
                    (SELECT count(*) FROM zeek_module_evidence),
                    (SELECT count(*) FROM zeek_verification_reviews)",[],
             |r|Ok((r.get::<_,u64>(0)?,r.get::<_,u64>(1)?,r.get::<_,u64>(2)?,r.get::<_,u64>(3)?)))?)
                    })
                    .await?;
            assert_eq!(identities, (1, 3, 1, 0));
            Ok(())
        },
    )
    .await
}

struct WorkflowHost<'a>(&'a Store, AtomicUsize);

impl crate::review::ReviewHost for WorkflowHost<'_> {
    async fn snapshot(&self, _: Arc<Lease>) -> Result<crate::review::Scope> {
        panic!("A node without a write scope cannot mint a verification assignment.")
    }

    async fn generate(
        &self,
        _: Arc<Lease>,
        _: &str,
        _: &ModelRequest,
        _: &str,
        _: &Cancellation,
    ) -> Result<ModelResponse> {
        panic!("A read-only workflow cannot ask for an unsolicited reviewer.")
    }

    async fn inspect(
        &self,
        _: Arc<Lease>,
        _: &str,
        _: &ToolCall,
        _: &str,
        _: &Cancellation,
    ) -> Result<Value> {
        panic!("A read-only workflow cannot dispatch an unsolicited reviewer.")
    }
}

impl TaskHost for WorkflowHost<'_> {
    fn tools(&self, _: &Lease) -> BTreeSet<String> {
        ["read_file", "write_file"]
            .into_iter()
            .map(str::to_owned)
            .collect()
    }
    async fn snapshot(&self, _: Arc<Lease>) -> Result<String> {
        panic!("A workflow model does not mint a private workspace.")
    }
    async fn generate(
        &self,
        lease: Arc<Lease>,
        actor: &str,
        request: &ModelRequest,
        _: &str,
        _: &Cancellation,
    ) -> Result<ModelResponse> {
        let id = actor.to_owned();
        self.0
            .read(move |db| {
                let binding = zeekagent_storage::workflows::actor_binding(db, &lease, &id)?
                    .ok_or_else(invalid)?;
                assert_eq!(binding["model_ref"], "fixture/model");
                assert!(delegations::guard(db, &lease, &id, "read_file").is_ok());
                assert!(delegations::guard(db, &lease, &id, "write_file").is_err());
                Ok(())
            })
            .await?;
        assert_eq!(
            request
                .tools
                .iter()
                .map(|x| x.name.as_str())
                .collect::<Vec<_>>(),
            ["read_file"]
        );
        let attempt = self.1.fetch_add(1, Ordering::SeqCst);
        let tool_calls = if attempt == 0 {
            vec![ToolCall {
                call_id: "no".into(),
                name: "write_file".into(),
                arguments: json!({"path":"test.txt","content":"denied"})
                    .as_object()
                    .unwrap()
                    .clone(),
            }]
        } else {
            assert!(matches!(
                request.messages.last(),
                Some(Message::Tool { failed: true, .. })
            ));
            vec![]
        };
        Ok(ModelResponse {
            response_id: None,
            text: json!({"text":"node result"}).to_string(),
            reasoning_summary: String::new(),
            usage: Default::default(),
            completion: Completion::Completed { tool_calls },
        })
    }
    async fn inspect(
        &self,
        _: Arc<Lease>,
        _: &str,
        _: &ToolCall,
        _: &str,
        _: &Cancellation,
    ) -> Result<Value> {
        panic!("The workflow must filter tools before calling the effect host.")
    }
}

#[tokio::test]
async fn workflow_dispatches_a_pinned_agent_and_rejects_undeclared_tools() {
    use zeekagent_storage::{RequestKey, providers, workflows};
    let dir = tempfile::tempdir().unwrap();
    let database = Store::open(dir.path().join("profile")).await.unwrap();
    let store = &database;
    let outcome:Result<()>=async{
        let mut provider=call(store,"createProvider");
        provider.body=json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{
            "name":"fixture","protocol":"openai_chat","base_url":"http://127.0.0.1:1/v1",
            "model_profiles":[{"name":"model","vision":false,"tool_calling":true,
                "structured_output":false,"context_window_tokens":32000,"max_output_tokens":4096}]}})
        ;
        let key=RequestKey::new("POST","createProvider","provider",&provider)?;
        providers::dispatch(store,provider,Some(key)).await?;
        let now=call(store,"seed").now;
        store.write(move|db|{
            db.execute("INSERT INTO zeek_sessions(id,version,created_at,updated_at,title,permission_level,execution_mode)
                VALUES('workflow',1,?1,?1,'Workflow','workspace_readonly','trusted_local')",[now])?;
            Ok(())
        }).await?;
        let input=json!({"type":"object","properties":{"topic":{"type":"string"}},"required":["topic"]});
        let output=json!({"type":"object","properties":{"text":{"type":"string"}},"required":["text"]});
        let mut create=call(store,"createWorkflow");
        create.body=json!({"write_scope":{"scope":"user"},"enabled":true,"name":"Read","document":{
            "schema_version":"zeek.workflow/1","id":"reader","version":"1","state_schema":{"type":"object"},
            "initial_state":{},"input_schema":input,"output_schema":output,"entry":"read",
            "nodes":{"read":{"type":"agent","agent_ref":"zeekagent","model_ref":"fixture/model",
                "tools":["read_file"],"prompt":"Read the supplied value.","input_schema":input,
                "output_schema":output,"bindings":{"topic":{"from":"/input/topic"}}}},
            "edges":[{"from":"read","to":"END"}],"output_bindings":{"text":{"from":"/nodes/read/output/text"}}
        }});
        let key=RequestKey::new("POST","createWorkflow","create",&create)?;
        let source=workflows::dispatch(store,create,Some(key)).await?.body;
        let mut run=call(store,"runWorkflow");
        run.path.insert("workflow_id".into(),source["id"].as_str().unwrap().into());
        run.body=json!({"input":{"topic":"demo"},"session_id":"workflow","version_id":source["current_version_id"]});
        let key=RequestKey::new("POST","runWorkflow","run",&run)?;
        let accepted=workflows::dispatch(store,run,Some(key)).await?.body;
        let req=call(store,"claim");
        let owner=store.write(move|db|execution::claim(db,&req,"workflow",execution::Limits::new(5)))
            .await?.ok_or_else(invalid)?;
        assert_eq!(accepted["run_id"],owner.run_id);
        let host=WorkflowHost(store,AtomicUsize::new(0));
        workflow(&host,store,Arc::new(owner),&Cancellation::new()).await?;
        assert_eq!(host.1.load(Ordering::SeqCst),2);
        store.read(move|db|{
            let status:String=db.query_row("SELECT status FROM zeek_runs WHERE id=?",
                [accepted["run_id"].as_str()],|r|r.get(0))?;
            assert_eq!(status,"succeeded");
            Ok(())
        }).await
    }.await;
    database.shutdown().await.unwrap();
    outcome.unwrap()
}

#[tokio::test]
async fn a_definitive_model_failure_seals_the_scope_invocation_with_writes_still_blocked() {
    workspace_mode("workspace_full","standard",false,async|fixture,owner,parent|{
        let mut host=Local::new(fixture,1);
        host.failed_scope=true;
        let req=call(&fixture.store,"inputs");
        let active=owner.clone();
        fixture.store.write(move|db|delegations::track_inputs(db,&req,&active)).await?;
        let answer=resolve_scope(&host,&fixture.store,owner.clone(),parent,&Cancellation::new()).await?;
        assert!(answer.is_some());
        let rejected=fixture.store.read(move|db|{
            let pending=delegations::constraints(db,&owner)?.pending();
            let closed=db.prepare_cached(
              "SELECT 1 FROM zeek_invocations WHERE run_id=? AND status='failed' AND execution_key LIKE 'task-scope/%'
               AND json_extract(snapshot_json,'$.structured_result.failure_kind')='model_failed'"
            )?.exists([&owner.run_id])?;
            Ok(pending&&closed)
        }).await?;
        assert!(rejected);
        Ok(())
    }).await
}

#[tokio::test]
async fn fabricated_scope_quotes_require_a_question_instead_of_write_permission() {
    workspace_mode(
        "workspace_full",
        "standard",
        false,
        async |fixture, owner, parent| {
            let mut host = Local::new(fixture, 1);
            host.invalid_scope = true;
            let req = call(&fixture.store, "inputs");
            let active = owner.clone();
            fixture
                .store
                .write(move |db| delegations::track_inputs(db, &req, &active))
                .await?;
            let answer = resolve_scope(
                &host,
                &fixture.store,
                owner.clone(),
                parent,
                &Cancellation::new(),
            )
            .await?;
            assert!(answer.is_some());
            let detail = fixture
                .store
                .read(move |db| {
                    let raw: String = db.prepare_cached(
                    "SELECT json_extract(snapshot_json,'$.structured_result') FROM zeek_invocations
                     WHERE run_id=? AND status='failed' AND execution_key LIKE 'task-scope/%'",
                )?.query_row([&owner.run_id], |row| row.get(0))?;
                    Ok(serde_json::from_str::<Value>(&raw)?)
                })
                .await?;
            assert_eq!(detail["failure_kind"], "unverified_restriction");
            assert_eq!(detail["scope_diagnostic"], "unmatched_evidence");
            assert!(!detail.to_string().contains("No such trusted message."));
            Ok(())
        },
    )
    .await
}
