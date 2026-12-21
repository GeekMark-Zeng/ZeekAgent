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
        tokio::time::timeout(Duration::from_secs(6),drive(&host,store,owner.clone(),parent,&signal,main))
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
              "SELECT 1 FROM zeek_invocations WHERE run_id=? AND status='failed' AND execution_key LIKE 'task-scope/%'"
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
            let answer =
                resolve_scope(&host, &fixture.store, owner, parent, &Cancellation::new()).await?;
            assert!(answer.is_some());
            Ok(())
        },
    )
    .await
}
