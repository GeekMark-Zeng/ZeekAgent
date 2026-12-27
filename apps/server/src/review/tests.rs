//! Host-level integration. Scoped input bytes and leases are real. The model
//! returns deterministic typed proposals and never opens a network connection.
use super::*;
use std::sync::atomic::{AtomicUsize, Ordering};
use zeekagent_security::{Effect, ProposedAction, Targets};
use zeekagent_storage::{
    RequestKey, conversations,
    effects::{self, Owner},
    providers,
};
use zeekagent_verification::bytes_digest;

const SOURCE: &str = "policy.md";
const DATA: &str = "Rule\nUse a signed manifest.\n";
const PROMPT: &str = "Read policy.md and identify the required manifest.";

pub(crate) struct Host {
    pub(crate) store: Arc<Store>,
    requests: AtomicUsize,
    tools: AtomicUsize,
    project: std::path::PathBuf,
    rejected: bool,
}

async fn publish(store: &Store, op: &str, body: Value) -> Result<Value> {
    let mut req = call(store, op);
    req.body = body;
    let key = RequestKey::new("POST", op, op, &req)?;
    store
        .mutate(req, key, conversations::prepare, conversations::handle)
        .await
        .map(|r| r.body)
}

impl Host {
    async fn capture(&self, owner: Option<Arc<Lease>>) -> Result<Scope> {
        let req = call(&self.store, "captureTarget");
        let run = owner.clone();
        let (job, target) = self
            .store
            .write(move |db| {
                if let Some(owner) = run {
                    return Ok((
                        None,
                        execution::capture_target(
                            db,
                            &req,
                            Owner::Run(&owner),
                            execution::CaptureStage::Current,
                        )?,
                    ));
                }
                let job = execution::claim_job(db, &req, "worker", &["working_copy"])?
                    .ok_or_else(invalid)?;
                let target = execution::copy_target(db, &req, &job)?;
                Ok((Some(job), target))
            })
            .await?;
        let data = std::fs::read(target.root_path.join(SOURCE)).unwrap();
        let scope = Scope {
            snapshot_id: target.snapshot_id.clone(),
            environment_digest: bytes_digest(b"runtime"),
            policy_digest: bytes_digest(b"policy"),
            capture_digest: digest(&target.settings),
            readable: [SOURCE.into()].into(),
        };
        let manifest = json!({"schema_version":1,"directories":[],"files":[
           {"path":SOURCE,"byte_length":data.len(),"executable":false,"digest":bytes_digest(&data)}]});
        let hash = digest(&manifest);
        let mut copy = execution::prepare_copy(&self.store, target, manifest, &hash)?;
        copy.file(SOURCE, &data)?;
        let copy = copy.finish()?;
        let req = call(&self.store, "capture");
        self.store
            .write(move |db| {
                if let Some(active) = owner {
                    execution::complete_capture(db, &req, Owner::Run(&active), &copy)?;
                } else {
                    execution::complete_copy(db, &req, &job.unwrap(), &copy)?;
                }
                Ok(())
            })
            .await?;
        Ok(scope)
    }
}

impl ReviewHost for Host {
    fn tools(&self, _: &Lease) -> BTreeSet<String> {
        [
            "read_file",
            "write_file",
            "run_shell",
            "delegate",
            "run_validation",
        ]
        .into_iter()
        .map(String::from)
        .collect()
    }
    async fn snapshot(&self, owner: Arc<Lease>) -> Result<Scope> {
        self.capture(Some(owner)).await
    }

    async fn generate(
        &self,
        _: Arc<Lease>,
        _: &str,
        request: &ModelRequest,
        _: &str,
        _: &Cancellation,
    ) -> Result<ModelResponse> {
        let n = self.requests.fetch_add(1, Ordering::SeqCst);
        assert!(!request.tools.iter().any(|t| matches!(
            t.name.as_str(),
            "run_shell" | "write_file" | "delegate" | "run_validation"
        )));
        let (tool, args) = if self.rejected {
            (
                "write_file",
                json!({"path":"policy.md","content":"replaced"}),
            )
        } else if n == 0 {
            ("read_file", json!({"path":SOURCE}))
        } else {
            let Message::User(input) = &request.messages[1] else {
                panic!("missing assignment")
            };
            let Content::Text(data) = &input[0] else {
                panic!("text assignment expected")
            };
            let assigned = parse_submission(data).unwrap();
            assert_eq!(assigned["assigned"][0]["requirement"], PROMPT);
            assert!(matches!(
                request.messages.last(),
                Some(Message::Tool { failed: false, .. })
            ));
            (
                prompt::SUBMIT,
                json!({"observations":[{"criterion_id":assigned["assigned"][0]["criterion_id"],
                "finding":"The manifest must be signed.","citations":[{"path":SOURCE,"quote":"signed manifest"}]}]}),
            )
        };
        Ok(ModelResponse {
            response_id: None,
            text: String::new(),
            reasoning_summary: String::new(),
            usage: Default::default(),
            completion: Completion::Completed {
                tool_calls: vec![ToolCall {
                    call_id: format!("request-{n}"),
                    name: tool.into(),
                    arguments: args.as_object().unwrap().clone(),
                }],
            },
        })
    }

    async fn inspect(
        &self,
        owner: Arc<Lease>,
        actor: &str,
        tool: &ToolCall,
        key: &str,
        _: &Cancellation,
    ) -> Result<Value> {
        assert_eq!(tool.name, "read_file");
        self.tools.fetch_add(1, Ordering::SeqCst);
        let key = key.to_owned();
        let actor = actor.to_owned();
        let req = call(&self.store, "read");
        let text = std::fs::read_to_string(self.project.join(SOURCE)).unwrap();
        self.store.write(move |db|{
            let target=execution::capture_target(db,&req,Owner::Run(&owner),execution::CaptureStage::Current)?;
            let proposal=ProposedAction{workspace_id:target.workspace_id.clone(),tool:"read_file".into(),
                effect:Effect::FileRead,targets:Targets::AllInside,high_risk:false,fingerprint:[7;32]};
            let dispatch=effects::Dispatch{
                public_call:None,key:&key,invocation:&actor,proposal:&proposal,
                arguments:json!({"path":SOURCE}),target:json!({"workspace_id":target.workspace_id,"path":SOURCE}),
                context:json!({"mode":owner.configuration["execution_mode"],"working_copy_id":owner.working_copy_id,
                               "capture_digest":digest(&target.settings)}),
                permission_revision:target.permission_revision,read_only:true,reusable:false};
            let effects::Admission::Granted(permit)=effects::admit(db,&req,&owner,dispatch)? else{return Err(invalid())};
            let id=permit.operation["id"].as_str().unwrap();
            permit.grant.consume(&effects::authority(db,&req,&owner,id)?,&proposal).unwrap();
            let record=effects::settle(db,&req,Owner::Run(&owner),id,effects::Outcome::Succeeded,
               json!({"path":SOURCE,"digest":bytes_digest(text.as_bytes()),"text":text,
                  "start_line":1,"end_line":2,"truncated":false}))?;
            verification::bind_read(db,&req,&owner,&record)?;
            execution::finish_attempt(db,&req,&owner,&permit.attempt_id,"succeeded",None,None)?;
            Ok(record["result"].clone())
        }).await
    }
}

async fn fixture(rejected: bool, check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>) {
    workspace("workspace_readonly", rejected, check).await
}

pub(crate) async fn workspace(
    permission: &str,
    rejected: bool,
    check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>,
) {
    workspace_mode(permission, "sim", rejected, check).await
}

pub(crate) async fn workspace_mode(
    permission: &str,
    mode: &str,
    rejected: bool,
    check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>,
) {
    workspace_request(permission, mode, rejected, PROMPT, check).await
}

pub(crate) async fn workspace_request(
    permission: &str,
    mode: &str,
    rejected: bool,
    prompt: &str,
    check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>,
) {
    workspace_policy(permission, mode, rejected, prompt, ("goal", None), check).await
}

pub(crate) async fn workspace_policy(
    permission: &str,
    mode: &str,
    rejected: bool,
    prompt: &str,
    (strategy, policy): (&str, Option<Value>),
    check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>,
) {
    workspace_policy_with_files(
        permission,
        mode,
        rejected,
        prompt,
        (strategy, policy),
        &[],
        check,
    )
    .await
}

pub(crate) async fn workspace_policy_with_files(
    permission: &str,
    mode: &str,
    rejected: bool,
    prompt: &str,
    (strategy, policy): (&str, Option<Value>),
    inputs: &[(&str, &str)],
    check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>,
) {
    workspace_configured(
        permission,
        mode,
        rejected,
        prompt,
        (strategy, policy),
        (inputs, false),
        check,
    )
    .await
}

pub(crate) async fn visual_workspace(
    check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>,
) {
    workspace_configured(
        "workspace_full",
        "standard",
        false,
        PROMPT,
        ("goal", None),
        (&[], true),
        check,
    )
    .await
}

async fn workspace_configured(
    permission: &str,
    mode: &str,
    rejected: bool,
    prompt: &str,
    (strategy, policy): (&str, Option<Value>),
    (inputs, vision): (&[(&str, &str)], bool),
    check: impl AsyncFnOnce(&Host, Arc<Lease>, &str) -> Result<()>,
) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("profile")).await.unwrap();
    let project = temp.path().join("project");
    std::fs::create_dir(&project).unwrap();
    std::fs::write(project.join(SOURCE), DATA).unwrap();
    for (name, bytes) in inputs {
        assert_eq!(
            std::path::Path::new(name).file_name(),
            Some(std::ffi::OsStr::new(name))
        );
        std::fs::write(project.join(name), bytes).unwrap();
    }
    let mut req = call(&store, "createProvider");
    req.body = json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{"name":"fixture",
         "protocol":"openai_chat","base_url":"http://127.0.0.1:9999/v1",
         "model_profiles":[{"name":"model","vision":vision,"tool_calling":true,"structured_output":false,
              "context_window_tokens":32000,"max_output_tokens":4096}]}});
    store.write(move |db|{
        providers::handle(db,&req)?;
        db.execute("UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref','fixture/model')",[])?;
        if let Some(policy)=policy {
            db.execute("UPDATE zeek_settings SET body=json_set(body,'$.pipeline.verification',json(?))",
                [policy.to_string()])?;
        }
        Ok(())
    }).await.unwrap();
    let workspace = publish(&store, "createWorkspace", json!({"root_path":project}))
        .await
        .unwrap();
    publish(&store,"createSessionFromMessage",json!({
         "workspace_id":workspace["id"],"permission_level":permission,"execution_mode":"trusted_local",
         "verification_strategy":strategy,"harness_mode":mode,
         "input":{"content_blocks":[{"type":"text","text":prompt}]}
    })).await.unwrap();
    let host = Host {
        store: Arc::new(store),
        requests: AtomicUsize::new(0),
        tools: AtomicUsize::new(0),
        project,
        rejected,
    };
    host.capture(None).await.unwrap();
    let req = call(&host.store, "lease");
    let (owner, parent) = host
        .store
        .write(move |db| {
            let owner = execution::claim(db, &req, "worker", execution::Limits::new(5))?
                .ok_or_else(invalid)?;
            let main = execution::begin_invocation(
                db,
                &req,
                &owner,
                &execution::InvocationSpec::main("main", "fixture/model"),
            )?;
            Ok((
                Arc::new(owner),
                main.snapshot["id"].as_str().unwrap().to_owned(),
            ))
        })
        .await
        .unwrap();
    let result = check(&host, owner, &parent).await;
    Arc::into_inner(host.store)
        .expect("no leaked worker handles")
        .shutdown()
        .await
        .unwrap();
    result.unwrap();
}

#[tokio::test]
async fn a_confirmed_goal_is_recovered_without_a_second_call_or_read() {
    fixture(false, async |host, lease, parent| {
        let cancel = Cancellation::new();
        let cursor = Cursor::start(&lease.run_id, lease.generation, parent, true).unwrap();
        let first = review(host, &host.store, lease.clone(), &cursor, &cancel, None).await?;
        assert!(matches!(
            first,
            Review::Decided(Decision {
                next: Next::Complete,
                ..
            })
        ));
        let repeated = review(host, &host.store, lease, &cursor, &cancel, None).await?;
        assert_eq!(repeated, first);
        assert_eq!(host.tools.load(Ordering::SeqCst), 1);
        assert_eq!(host.requests.load(Ordering::SeqCst), 2);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn repeated_prohibited_writes_do_not_reach_the_host() {
    fixture(true, async |host, lease, parent| {
        let cursor = Cursor::start(&lease.run_id, lease.generation, parent, true).unwrap();
        let decision = review(
            host,
            &host.store,
            lease,
            &cursor,
            &Cancellation::new(),
            None,
        )
        .await?;
        assert!(matches!(
            decision,
            Review::Decided(Decision {
                next: Next::Preserve,
                ..
            })
        ));
        assert_eq!(host.tools.load(Ordering::SeqCst), 0);
        assert_eq!(host.requests.load(Ordering::SeqCst), 3);
        Ok(())
    })
    .await
}
