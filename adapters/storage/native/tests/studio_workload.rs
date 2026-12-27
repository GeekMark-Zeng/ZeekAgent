//! Disposable, opt-in fixture for tests/benchmarks/studio.mjs.
//! No fixture route is part of the service. Only the explicit, empty scratch
//! directory can be initialized, and no model is contacted by the generator.
use serde_json::{Value, json};
use std::{
    env,
    fmt::Write as _,
    fs,
    path::{Path, PathBuf},
};
use zeekagent_security::{Effect, ProposedAction, Targets};
use zeekagent_storage::{
    Call, Error, RequestKey, Result, Store, artifacts,
    conversations::{self, NewMessage},
    effects::{self, Owner},
    execution::{self, Action, InvocationSpec, Lease, Limits, Outcome},
    providers,
    rusqlite::{Connection, params},
};
use zeekagent_verification::{bytes_digest, digest};

const HISTORY: &str = "Mixed load - long history";
const REPORT: &str = "large-report.md";
const MODEL: &str = "controlled/fixture";

fn text(variant: &str) -> String {
    let mut data = String::with_capacity(6_000_000);
    for i in 0..40_000 {
        writeln!(
            data,
            "{i:06} | {variant} | A unique observation for the isolated mixed-load report. {}",
            "No production data is present. ".repeat(2)
        )
        .unwrap();
    }
    data
}

struct World {
    store: Store,
    projects: PathBuf,
}
impl World {
    fn call(&self, op: &str) -> Call {
        let mut c = Call::new(op);
        c.epoch = self.store.epoch().to_owned();
        c
    }
    async fn write<T: Send + 'static>(
        &self,
        f: impl FnOnce(&Connection, &Call) -> Result<T> + Send + 'static,
    ) -> Result<T> {
        let req = self.call("workload");
        self.store.write(move |db| f(db, &req)).await
    }
    async fn submit(&self, op: &str, key: &str, body: Value) -> Result<Value> {
        let mut req = self.call(op);
        req.body = body;
        let id = RequestKey::new("POST", op, key, &req)?;
        self.store
            .mutate(req, id, conversations::prepare, conversations::handle)
            .await
            .map(|r| r.body)
    }
    async fn session(&self, title: &'static str, file: &'static str, body: &str) -> Result<Lease> {
        let path = self.projects.join(title);
        fs::create_dir(&path).unwrap();
        fs::write(path.join(file), body).unwrap();
        let ws = self
            .submit("createWorkspace", title, json!({"root_path":path}))
            .await?;
        let session=self.submit("createSessionFromMessage",title,json!({
            "workspace_id":ws["id"],"execution_mode":"trusted_local",
            "permission_level":if title==HISTORY{"workspace_full"}else{"workspace_readonly"},
            "harness_mode":"standard","verification_strategy":"standard",
            "input":{"content_blocks":[{"type":"text","text":title}]}
        })).await?;
        let (job, target) = self
            .write(|db, req| {
                let job = execution::claim_job(db, req, "copy", &["working_copy"])?
                    .ok_or_else(Error::missing)?;
                let target = execution::copy_target(db, req, &job)?;
                Ok((job, target))
            })
            .await?;
        let receipt = json!({"schema_version":1,"directories":[],"files":[
            {"path":file,"byte_length":body.len(),"executable":false,"digest":bytes_digest(body.as_bytes())}
        ]});
        let hash = digest(&receipt);
        let mut copy = execution::prepare_copy(&self.store, target, receipt, &hash)?;
        copy.file(file, body.as_bytes())?;
        let prepared = copy.finish()?;
        self.write(move |db, req| {
            execution::complete_copy(db, req, &job, &prepared)?;
            let lease =
                execution::claim(db, req, "local", Limits::new(5))?.ok_or_else(Error::missing)?;
            assert_eq!(session["session"]["id"], lease.session_id);
            let job = execution::claim_job(db, req, "title", &["session_title"])?
                .ok_or_else(Error::missing)?;
            execution::complete_title(db, req, &job, title, None)?;
            Ok(lease)
        })
        .await
    }

    async fn cancel(&self, lease: Lease) -> Result<()> {
        self.write(move |db, req| {
            let mut cancel = Call::new("cancelRun");
            cancel.epoch = req.epoch.clone();
            cancel.version = lease.run["version"].as_i64();
            cancel.path.insert("run_id".into(), lease.run_id.clone());
            cancel.body =
                json!({"expected_generation":lease.generation,"expected_version":cancel.version});
            execution::handle(db, &cancel)?;
            let state = execution::apply(
                db,
                req,
                &lease,
                Action::Finish {
                    outcome: Outcome::Cancelled,
                    reason: None,
                },
            )?;
            assert_eq!(state["status"], "cancelled");
            Ok(())
        })
        .await
    }

    async fn changed(&self, lease: &Lease, before: &str, after: &str) -> Result<()> {
        let fingerprint: [u8; 32] = hex::decode(&bytes_digest(after.as_bytes())[7..])
            .unwrap()
            .try_into()
            .unwrap();
        let digest = bytes_digest(before.as_bytes());
        let owner = lease.clone();
        let (actor,operation,attempt)=self.write(move|db,req|{
            let main=execution::begin_invocation(db,req,&owner,&InvocationSpec::main("main",MODEL))?;
            let actor=main.snapshot["id"].as_str().unwrap().to_owned();
            let proposal=ProposedAction{workspace_id:owner.workspace_id.clone().unwrap(),
                tool:"write_file".into(),effect:Effect::FileWrite,targets:Targets::AllInside,high_risk:false,fingerprint};
            let spec=effects::Dispatch{
                public_call:None,
                key:"fixture/large-report",invocation:&actor,proposal:&proposal,
                arguments:json!({"path":REPORT,"expected_digest":digest}),
                target:json!({"path":REPORT,"workspace_id":owner.workspace_id}),
                context:json!({"working_copy_id":owner.working_copy_id,"mode":owner.configuration["execution_mode"]}),
                permission_revision:execution::permission_revision(db,&owner.session_id)?,read_only:false,reusable:false,
            };
            let effects::Admission::Granted(permit)=effects::admit(db,req,&owner,spec)? else{return Err(Error::missing())};
            let id=permit.operation["id"].as_str().unwrap();
            permit.grant.consume(&effects::authority(db,req,&owner,id)?,&proposal).unwrap();
            Ok((actor,id.to_owned(),permit.attempt_id))
        }).await?;
        let artifact = |data: &str| {
            artifacts::prepare_output(
                &self.store,
                Owner::Run(lease),
                &operation,
                REPORT,
                "text/markdown",
                data.as_bytes(),
                8 * 1024 * 1024,
            )
        };
        let intent = effects::FileIntent {
            operation_id: operation.clone(),
            path: REPORT.into(),
            fingerprint,
            before: Some(artifact(before)?),
            after: Some(artifact(after)?),
            created_parents: vec![],
            staging_path: None,
        };
        let owner = lease.clone();
        self.write(move |db, req| effects::save_file_intent(db, req, &owner, intent))
            .await?;
        let file = self.projects.join(HISTORY).join(REPORT);
        assert_eq!(fs::read(&file).unwrap(), before.as_bytes());
        fs::write(&file, after).unwrap();
        let owner = lease.clone();
        self.write(move |db, req| {
            let result = effects::file_result(db, &operation)?;
            effects::settle(
                db,
                req,
                Owner::Run(&owner),
                &operation,
                effects::Outcome::Succeeded,
                result,
            )?;
            execution::finish_attempt(db, req, &owner, &attempt, "succeeded", None, None)?;
            execution::finish_invocation(db, req, &owner, &actor, "succeeded", None, None)?;
            let record = execution::recorded_changes(db, &owner.run_id)?;
            assert_eq!(record["total"], 1);
            assert_eq!(record["files"][0]["path"], REPORT);
            Ok(())
        })
        .await
    }
}

fn prefix(db: &Connection, req: &Call, session: &str) -> Result<()> {
    // Prepend inert historical exchanges to the one real, settled diff run.
    // All messages go through the normal digest, index and version writer.
    assert_eq!(
        db.execute(
            "UPDATE zeek_turns SET ordinal=241 WHERE session_id=? AND ordinal=1",
            [session]
        )?,
        1
    );
    assert_eq!(
        db.execute(
            "UPDATE zeek_session_messages SET ordinal=481 WHERE session_id=? AND ordinal=1",
            [session]
        )?,
        1
    );
    for index in 0..240 {
        let turn = format!("turn_{:032x}", index + 1);
        let user = format!("Synthetic history item {}: inspect the report.", index + 1);
        let sections=(0..6).map(|part|format!(
            "### Observation {part}\n\n{}\n\n```typescript\nexport const sample = {{ ready: true, index: {index} }};\n```",
            "A generated history fixture measures rendering, scrolling and retained memory. ".repeat(5)
        )).collect::<Vec<_>>().join("\n\n");
        let assistant = format!("## Synthetic response {}\n\n{sections}", index + 1);
        let input = json!({"content_blocks":[{"type":"text","text":user}]});
        db.execute("INSERT INTO zeek_turns(id,version,created_at,updated_at,session_id,ordinal,status,input_json)
            VALUES(?1,1,?2,?2,?3,?4,'completed',?5)",params![turn,req.now,session,index+1,input.to_string()])?;
        for (role, text) in [("user", user), ("assistant", assistant)] {
            conversations::append_message(
                db,
                req,
                NewMessage {
                    session_id: session,
                    turn_id: Some(&turn),
                    invocation_id: None,
                    attempt_id: None,
                    role,
                    agent_name: None,
                    status: "completed",
                    source_ids: vec![],
                    blocks: vec![
                        json!({"block_id":format!("block_{role}_{index}"),"type":"text","text":text}),
                    ],
                },
            )?;
        }
    }
    assert_eq!(db.execute("UPDATE zeek_session_messages SET ordinal=ordinal-481 WHERE session_id=? AND ordinal>481",
        [session])?,480);
    Ok(())
}

fn root() -> PathBuf {
    let parent = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../../.dev/studio-client/tmp")
        .canonicalize()
        .unwrap();
    let requested = PathBuf::from(env::var_os("ZEEK_STUDIO_WORKLOAD_ROOT").unwrap());
    let folder = requested.canonicalize().unwrap();
    assert_eq!(folder.parent(), Some(parent.as_path()));
    assert!(
        folder
            .file_name()
            .unwrap()
            .to_str()
            .unwrap()
            .starts_with("native-mixed-")
    );
    assert_eq!(fs::read_dir(&folder).unwrap().count(), 0);
    requested
}

#[tokio::test]
#[ignore = "Opt in from the two-window packaged Studio benchmark on Windows"]
async fn fresh_mixed_load_profile() -> Result<()> {
    let root = root();
    let port = env::var("ZEEK_STUDIO_WORKLOAD_PORT")
        .unwrap()
        .parse::<u16>()
        .unwrap();
    assert_ne!(port, 0);
    let projects = root.join("projects");
    fs::create_dir(&projects).unwrap();
    let store = Store::open(root.join("profile/core-dev")).await?;
    let world = World { store, projects };
    world.write(move|db,req|{
        let mut provider=Call::new("createProvider");
        provider.epoch=req.epoch.clone();
        provider.body=json!({"write_scope":{"scope":"user"},"enabled":true,"definition":{
            "name":"controlled","protocol":"openai_chat","base_url":format!("http://127.0.0.1:{port}/v1"),
            "model_profiles":[{"name":"fixture","vision":false,"tool_calling":true,"structured_output":false,
                "context_window_tokens":1048576,"max_output_tokens":128000}]}});
        providers::handle(db,&provider)?;
        db.execute("UPDATE zeek_settings SET body=json_set(body,'$.default_model_ref',?1,
            '$.limits.concurrent_runs',5,'$.limits.concurrent_model_requests',10)",[MODEL])?;
        Ok(())
    }).await?;
    let before = text("before");
    let history = world.session(HISTORY, REPORT, &before).await?;
    world.changed(&history, &before, &text("after")).await?;
    let id = history.session_id.clone();
    world.cancel(history).await?;
    world.write(move |db, req| prefix(db, req, &id)).await?;
    // Bind the page to the first immutable snapshot. A later fixture write
    // would be indistinguishable from an unrelated external workspace edit.
    let (file, body) = match env::var("ZEEK_STUDIO_WORKLOAD_SCENARIO").ok().as_deref() {
        Some("browser") => (
            "index.html",
            include_str!("../../../../tests/benchmarks/animation.html"),
        ),
        Some("release") | None => ("release.txt", "Release note verified.\n"),
        _ => panic!("Unknown Studio workload fixture"),
    };
    for name in [
        "Mixed load - task 1",
        "Mixed load - task 2",
        "Mixed load - task 3",
        "Mixed load - task 4",
        "Mixed load - task 5",
    ] {
        let task = world.session(name, file, body).await?;
        world.cancel(task).await?;
    }
    world.store.shutdown().await?;
    Ok(())
}
