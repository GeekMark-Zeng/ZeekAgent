//! Exercise the same immutable Python command receipts as a live run. The
//! provider semaphore is closed so no generation can ever reach a provider.
use super::*;
use crate::tasks::TaskHost;
use std::path::{Path, PathBuf};
use zeekagent_model_api::{Completion, ModelResponse};
use zeekagent_verification::digest;

const SOURCE: &str = r#"import unittest
class Checks(unittest.TestCase):
    def test_rejected(self):
        with self.assertRaises(ValueError):
            int('bad')
"#;

pub(super) fn host(store: Arc<Store>) -> Result<(Runs, watch::Sender<u64>)> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(2)
        .unwrap();
    let cfg = std::fs::read_to_string(root.join(".venv/pyvenv.cfg")).unwrap();
    let home = PathBuf::from(
        cfg.lines()
            .find_map(|line| line.strip_prefix("home = "))
            .unwrap(),
    );
    let sandbox = native::Sandbox::probe(
        &root.join("resources/vendor/mxc/win32-x86_64/wxc-exec.exe"),
        [native::Toolchain {
            name: "python".into(),
            executable: home.join("python.exe"),
            installation: Some(home),
        }],
    )
    .expect("PSEC Python fixture");
    let fingerprint = sandbox.fingerprint().unwrap();
    let gate = Arc::new(Semaphore::new(0));
    gate.close();
    let (tx, rx) = watch::channel(0);
    let runs = Runs::new(store, gate, 1, rx, BrowserHost::new(None))?;
    assert!(
        runs.programs
            .set(Programs {
                sandbox: Some(sandbox),
                digest: digest(&json!(["readiness", fingerprint]))
            })
            .is_ok()
    );
    Ok((runs, tx))
}

fn draft(cursor: &mut Cursor) {
    let reply = ModelResponse {
        response_id: None,
        text: "The rejection check passed.".into(),
        reasoning_summary: String::new(),
        usage: Default::default(),
        completion: Completion::Completed { tool_calls: vec![] },
    };
    cursor.accepted(&reply, "draft").unwrap();
    assert_eq!(cursor.step(), Step::Review);
}

async fn fixture(source: &str, check: impl AsyncFnOnce(&Runs, Frame) -> Result<()>) {
    assignment(
        "Implement a database update and check recovery after invalid writes.",
        &[("test_change.py", source)],
        check,
    )
    .await
}

async fn assignment(
    task: &str,
    files: &[(&str, &str)],
    check: impl AsyncFnOnce(&Runs, Frame) -> Result<()>,
) {
    crate::review::tests::workspace_request(
        "workspace_full",
        "sim",
        false,
        task,
        async |fixture, owner, actor| {
            let (engine, _tx) = host(fixture.store.clone())?;
            let cancel = Cancellation::new();
            let writes = files
                .iter()
                .map(|(path, content)| ("write_file", json!({"path":path,"content":content})));
            let validate = (
                "run_validation",
                json!({"program":"python","argv":["-B","-m","unittest","-v","test_change"],
                "input_paths":files.iter().map(|f|f.0).collect::<Vec<_>>()}),
            );
            for (index, (name, args)) in writes.chain([validate]).enumerate() {
                let key = format!("{name}_{index}");
                let action = ToolCall {
                    call_id: key.clone(),
                    name: name.into(),
                    arguments: args.as_object().unwrap().clone(),
                };
                let result =
                    TaskHost::inspect(&engine, owner.clone(), actor, &action, &key, &cancel)
                        .await?;
                assert!(result["error"].is_null(), "{name}: {result}");
                if name == "run_validation" {
                    assert_eq!(result["exit_code"], 0, "{result}");
                    assert!(result["stderr"].as_str().unwrap().contains("test_rejected"));
                }
            }
            let mut cursor = Cursor::start(&owner.run_id, owner.generation, actor, true).unwrap();
            cursor.edited = true;
            draft(&mut cursor);
            check(
                &engine,
                Frame {
                    owner,
                    invocation: actor.to_owned(),
                    cursor,
                },
            )
            .await
        },
    )
    .await
}

// The independent reviewer must be admitted once. Its first model request is
// intentionally stopped by the closed semaphore, before an effect can start.
async fn reaches_review(engine: &Runs, frame: Frame) -> Result<()> {
    let outcome = journal::deliver(engine, frame, &Cancellation::new()).await;
    assert!(matches!(outcome, Err(ref e) if e.code == "dependency_unavailable"));
    engine.store.read(move |db| {
        let counts: (i64, i64, i64) = db.query_row(
            "SELECT (SELECT count(*) FROM zeek_verification_reviews),
                    (SELECT count(*) FROM zeek_verification_admissions WHERE invocation_id IS NOT NULL),
                    (SELECT count(*) FROM zeek_model_requests)",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )?;
        assert_eq!(counts, (1, 1, 0));
        Ok(())
    }).await
}

#[tokio::test]
async fn an_observed_rejection_without_a_followup_returns_to_development_before_any_review() {
    fixture(SOURCE, revisit_once).await
}

#[tokio::test]
async fn keyed_retries_without_cli_launches_return_once_even_when_recovery_is_covered() {
    let source = format!("{SOURCE}        self.assertEqual(int('7'), 7)\n");
    assignment(
        "Build a CLI named order.py. Handle idempotent retries using the same key.",
        &[
            ("order.py", "print('saved')\n"),
            ("test_change.py", &source),
        ],
        revisit_once,
    )
    .await
}

#[tokio::test]
async fn a_relative_launch_cannot_supply_a_path_for_the_formal_obligation() {
    let relative = SCRIPT_CHECK.replace("str(ROOT / 'order.py')", "'order.py'");
    assignment(
        "Build a CLI. Make retries idempotent and reject changed payloads under the same key.",
        &[
            ("order.py", "print('saved')\n"),
            ("other.py", "print('saved')\n"),
            ("test_change.py", &relative),
        ],
        async |engine, frame| {
            let next = journal::deliver(engine, frame, &Cancellation::new())
                .await?
                .unwrap();
            assert!(next.cursor.readiness_entry().is_none());
            let state = next.cursor.checkpoint().unwrap();
            assert!(matches!(
                state["readiness"].as_str(),
                Some("pending_cli_retries" | "pending_both")
            ));
            Ok(())
        },
    )
    .await;
}

const SCRIPT_CHECK: &str = r#"import subprocess, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent
class Checks(unittest.TestCase):
    def test_rejected(self):
        cmd = [sys.executable, '-B', str(ROOT / 'order.py')]
        result = subprocess.run(cmd, capture_output=True)
        self.assertEqual(result.stdout.strip(), b'saved')
"#;

async fn revised_delivery(replacement: &str, selector: &str) {
    assignment(
        "Build a CLI. Make retries idempotent and reject changed payloads under the same key.",
        &[
            ("order.py", "print('saved')\n"),
            ("other.py", "print('saved')\n"),
            ("test_change.py", SCRIPT_CHECK),
        ],
        async |engine, frame| {
            let cancel = Cancellation::new();
            let mut next = journal::deliver(engine, frame, &cancel)
                .await?
                .expect("the command needs a retry check");
            let owner = next.owner.clone();
            let state = engine.store.read(move |db| {
                Ok(execution::checkpoint(db, &owner)?.unwrap()["state"].clone())
            }).await?;
            assert_eq!(state["readiness_entry"]["path"], "order.py", "gap: {}", state["readiness"]);
            next.cursor = Cursor::resume(state, &next.owner.run_id, next.owner.generation, &next.invocation).unwrap();
            let adjusted = SCRIPT_CHECK.replace("order.py", replacement) + "\n";
            for (key, name, args) in [
                ("update", "write_file", json!({"path":"test_change.py", "content":adjusted,
                    "expected_digest":zeekagent_verification::bytes_digest(SCRIPT_CHECK.as_bytes())})),
                ("rerun", "run_validation", json!({"program":"python",
                    "argv":["-B","-m","unittest","-v",selector],
                    "input_paths":["order.py","other.py","test_change.py"]})),
            ] {
                let action = ToolCall {
                    call_id: key.into(),
                    name: name.into(),
                    arguments: args.as_object().unwrap().clone(),
                };
                let result = TaskHost::inspect(
                    engine, next.owner.clone(), &next.invocation, &action, key, &cancel
                ).await?;
                assert!(result["error"].is_null(), "{name}: {result}");
                if name == "run_validation" {
                    assert_eq!(result["exit_code"],0,"{result}");
                }
            }
            draft(&mut next.cursor);
            reaches_review(engine, next).await?;
            engine.store.read(move |db| {
                let entry: Option<String> = db.query_row(
                    "SELECT json_extract(document_json,'$.requirements.cli_entry')
                     FROM zeek_verification_reviews ORDER BY ordinal LIMIT 1",
                    [], |row| row.get(0)
                )?;
                assert_eq!(entry.as_deref(), Some("order.py"));
                Ok(())
            }).await
        },
    ).await;
}

#[tokio::test]
async fn a_selective_rerun_after_resume_does_not_drop_the_required_entry() {
    revised_delivery("order.py", "test_change.Checks.test_rejected").await
}

#[tokio::test]
async fn a_rewritten_suite_cannot_redirect_the_preflight_entry_after_resume() {
    revised_delivery("other.py", "test_change").await
}

async fn revisit_once(engine: &Runs, frame: Frame) -> Result<()> {
    let owner = frame.owner.clone();
    let mut next = journal::deliver(engine, frame, &Cancellation::new())
        .await
        .expect("a genuine missing check should return to the developer before any model admission")
        .expect("a writable assignment can still collect the missing check");
    assert_eq!(next.cursor.step(), Step::Model);
    let checkpoint = engine
        .store
        .read(move |db| {
            assert!(
                !db.prepare_cached("SELECT 1 FROM zeek_verification_reviews")?
                    .exists([])?
            );
            assert!(
                !db.prepare_cached("SELECT 1 FROM zeek_verification_admissions")?
                    .exists([])?
            );
            assert!(
                !db.prepare_cached("SELECT 1 FROM zeek_model_requests")?
                    .exists([])?
            );
            Ok(execution::checkpoint(db, &owner)?.unwrap()["state"].clone())
        })
        .await?;
    assert_eq!(checkpoint, next.cursor.checkpoint().unwrap());
    next.cursor = Cursor::resume(
        checkpoint,
        &next.owner.run_id,
        next.owner.generation,
        &next.invocation,
    )
    .unwrap();
    draft(&mut next.cursor);
    reaches_review(engine, next).await
}

#[tokio::test]
async fn a_current_followup_goes_straight_to_independent_review() {
    let source = format!("{SOURCE}        self.assertEqual(int('7'),7)\n");
    fixture(&source, reaches_review).await
}

#[tokio::test]
async fn a_live_opt_out_suppresses_the_reminder_without_skipping_review() {
    fixture(SOURCE, async |engine, frame| {
        engine.store.write(move |db| {
            db.execute(
                "UPDATE zeek_settings SET body=json_set(body,'$.pipeline.verification.automatic',json('false'))",
                [],
            )?;
            Ok(())
        }).await?;
        reaches_review(engine, frame).await
    }).await
}
