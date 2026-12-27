//! End-to-end native module checks run under the same Windows broker and
//! restricted read-only invocation used by the production executor.
use super::*;
use crate::tasks::{TaskHost, module_tool};
use std::path::{Path, PathBuf};
use zeekagent_storage::delegations::{Command, Outcome};
use zeekagent_verification::digest;

fn broker(store: &Arc<Store>) -> Result<(Runs, watch::Sender<u64>)> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(2)
        .unwrap();
    let image = root.join("resources/vendor/mxc/win32-x86_64/wxc-exec.exe");
    let installed = PathBuf::from(std::env::var_os("ProgramFiles").unwrap()).join("nodejs");
    let sandbox = native::Sandbox::probe(
        &image,
        [native::Toolchain {
            name: "node".into(),
            executable: installed.join("node.exe"),
            installation: Some(installed),
        }],
    )
    .expect("PSEC broker");
    let fingerprint = sandbox.fingerprint().unwrap();
    let (send, receive) = watch::channel(0);
    let host = Runs::new(
        store.clone(),
        Arc::new(Semaphore::new(1)),
        1,
        receive,
        BrowserHost::new(None),
    )?;
    let programs = Programs {
        sandbox: Some(sandbox),
        digest: digest(&json!(["module-test", fingerprint])),
    };
    assert!(host.programs.set(programs).is_ok());
    Ok((host, send))
}

#[tokio::test]
async fn a_new_path_with_a_replacement_digest_returns_creation_guidance_without_writing() {
    let root = tempfile::tempdir().unwrap();
    fixture::run(
        Some(root.path()),
        "workspace_full",
        async |host, owner, actor| {
            let (runs, _guard) = broker(&host.store)?;
            let proposal = ToolCall {
                name: "write_file".into(),
                call_id: "new_file".into(),
                arguments: json!({
                    "path":"new.txt", "content":"first",
                    "expected_digest":zeekagent_verification::bytes_digest(b"")
                })
                .as_object()
                .unwrap()
                .clone(),
            };
            let observed = TaskHost::inspect(
                &runs,
                owner,
                actor,
                &proposal,
                "write/new",
                &Cancellation::new(),
            )
            .await?;
            assert!(!root.path().join("new.txt").exists());
            let error = observed["error"].as_str().unwrap_or_default();
            assert!(error.contains("omit expected_digest"), "{observed}");
            Ok(())
        },
    )
    .await;
}

async fn issue(
    host: &Runs,
    lease: &Arc<Lease>,
    actor: &str,
    name: &str,
    arguments: Value,
    key: &str,
) -> Result<Value> {
    module_tool(
        host,
        &host.store,
        lease.clone(),
        Command {
            parent: actor,
            name,
            arguments: &arguments,
            key,
        },
        &Cancellation::new(),
    )
    .await
}

const SCRIPT: &str = r#"const assert = require('node:assert/strict');
const fs = require('node:fs');
assert.equal(fs.existsSync('policy.md'), false);
assert.ok(fs.readFileSync('source.txt','utf8').includes('approved'));
console.log('Command checked both isolation and the delivered file.');"#;

async fn run(
    host: &crate::review::tests::Host,
    lease: Arc<Lease>,
    parent: &str,
    child: bool,
) -> Result<()> {
    let (runs, _controls) = broker(&host.store)?;
    let owner = if child { "developer" } else { "main" };
    let plan = json!({"plan":{"design_summary":"One reader and its test.","requirements":{"r":"Use approved bytes."},
      "modules":[{"id":"reader","owner_key":owner,"objective":"Test the delivered file.",
       "files":["source.txt","check.cjs"],"acceptance_criteria":["The check must pass."],"parallel_notes":"Independent."}],
      "scopes":[{"id":"verify","level":"module","module_ids":["reader"],"requirement_ids":["r"],
        "check":{"name":"closed","stage":"test","instructions":"Run the reader check.","executor":"command",
           "command":{"program":"node","argv":["check.cjs"]}}}]}});
    issue(
        &runs,
        &lease,
        parent,
        "configure_module_pipeline",
        plan,
        "configure",
    )
    .await?;
    let assignment = if child {
        let start = call(&host.store, "newAssignment");
        let active = lease.clone();
        let source = parent.to_owned();
        let baseline = TaskHost::snapshot(&runs, lease.clone()).await?;
        Some(
            host.store
                .write(move |db| {
                    let contract = serde_json::from_value(
                        json!({"title":"Reader","purpose":"implementation","task":"Write files.",
                "acceptance_criteria":["Read only approved bytes."],"owner_key":"developer",
                "writable_paths":["source.txt","check.cjs"]}),
                    )?;
                    delegations::start(db, &start, &active, &source, "owner", contract)?;
                    delegations::claim(db, &start, &active, &source, Some(&baseline))?
                        .ok_or_else(invalid)
                })
                .await?,
        )
    } else {
        None
    };
    let actor = assignment.as_ref().map_or(parent, |item| item.invocation());
    for (path, content) in [("source.txt", "approved"), ("check.cjs", SCRIPT)] {
        let tool = ToolCall {
            call_id: path.into(),
            name: "write_file".into(),
            arguments: json!({"path":path,"content":content})
                .as_object()
                .unwrap()
                .clone(),
        };
        let result = TaskHost::inspect(
            &runs,
            lease.clone(),
            actor,
            &tool,
            &format!("create/{path}"),
            &Cancellation::new(),
        )
        .await?;
        assert!(result["error"].is_null(), "{result}");
    }
    let publication = json!({"module_id":"reader","summary":"Created two files."});
    if let Some(worker) = assignment {
        let capture = TaskHost::module_capture(&runs, lease.clone()).await?;
        let view = delegations::pipeline::inspect(
            &host.store,
            lease.clone(),
            worker.invocation(),
            capture,
        )
        .await?;
        let active = lease.clone();
        let req = call(&host.store, "candidate");
        host.store
            .write(move |db| {
                delegations::pipeline::command(
                    db,
                    &req,
                    &active,
                    &view,
                    &Command {
                        parent: worker.invocation(),
                        name: "publish_module_delivery",
                        arguments: &publication,
                        key: "delivery",
                    },
                )?;
                delegations::settle(
                    db,
                    &req,
                    &active,
                    &worker,
                    Outcome::Succeeded(json!({"summary":"Ready."})),
                )?;
                Ok(())
            })
            .await?;
    } else {
        issue(
            &runs,
            &lease,
            parent,
            "publish_module_delivery",
            publication,
            "delivery",
        )
        .await?;
    }
    let status = issue(
        &runs,
        &lease,
        parent,
        "get_module_pipeline",
        json!({}),
        "view",
    )
    .await?;
    let receipt=host.store.read(|db|Ok(db.query_row(
        "SELECT (SELECT count(*) FROM zeek_module_evidence),
             (SELECT count(*) FROM zeek_processes),
             (SELECT substr(json_extract(reply_json,'$.result.error'),1,200) FROM zeek_verification_steps LIMIT 1)",
        [],|r|Ok((r.get::<_,u64>(0)?,r.get::<_,u64>(1)?,r.get::<_,Option<String>>(2)?)))?)).await?;
    let proof=host.store.read(|db|Ok(db.query_row(
        "SELECT json_extract(snapshot_json,'$.result.termination'),json_extract(snapshot_json,'$.result.exit_code'),
           substr(json_extract(snapshot_json,'$.result.stderr'),1,256)
         FROM zeek_operations WHERE id IN(SELECT operation_id FROM zeek_module_evidence)",
        [],|r|Ok((r.get::<_,Option<String>>(0)?,r.get::<_,Option<i64>>(1)?,r.get::<_,Option<String>>(2)?)))?)).await?;
    assert_eq!(receipt, (1, 1, None), "{status} {proof:?}");
    assert_eq!(status["checks"][0]["status"], "passed", "{status}");
    let accepted = issue(
        &runs,
        &lease,
        parent,
        "accept_module_delivery",
        json!({"module_id":"reader","version":1}),
        "commit",
    )
    .await?;
    assert_eq!(accepted["status"], "accepted");
    let (effects, models, waiting) = host
        .store
        .read(move |db| {
            let (effects, models): (u64, u64) = db.query_row(
                "SELECT
            (SELECT count(*) FROM zeek_module_evidence),
            (SELECT count(*) FROM zeek_model_requests)",
                [],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )?;
            Ok((
                effects,
                models,
                delegations::unsettled(db, &lease.run_id, lease.generation)?,
            ))
        })
        .await?;
    assert_eq!((effects, models, waiting), (1, 0, false));
    Ok(())
}

#[tokio::test]
async fn module_commands_check_only_their_declared_inputs_in_a_real_sandbox() {
    crate::review::tests::workspace_mode(
        "workspace_full",
        "standard",
        false,
        async |host, owner, actor| run(host, owner, actor, false).await,
    )
    .await
}

#[tokio::test]
async fn a_private_module_command_verifies_the_candidate_before_parent_integration() {
    crate::review::tests::workspace_mode(
        "workspace_full",
        "standard",
        false,
        async |host, owner, actor| run(host, owner, actor, true).await,
    )
    .await
}
