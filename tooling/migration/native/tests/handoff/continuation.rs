use super::*;
use serde_json::json;
use std::sync::Arc;
use zeekagent_storage::{Call, RequestKey, Result, conversations, effects, execution, inference};

fn identity(case: &Case) -> (String, String) {
    let data = fs::read(case.package.join("checkpoints.ndjson")).unwrap();
    let record: Value =
        serde_json::from_slice(data.split(|c| *c == b'\n').next().unwrap()).unwrap();
    let run = &record["snapshot"];
    (
        run["session_id"].as_str().unwrap().to_string(),
        run["id"].as_str().unwrap().to_string(),
    )
}

fn before(case: &Case, state: &str, via_reducer: bool) -> Result<Value> {
    let report = case.import();
    let (session, run) = identity(case);
    let mut digest = report["review_sha256"].as_str().unwrap().to_string();
    if via_reducer {
        let step = history::apply_answer(&case.package, &case.target, &digest, &session, &run)?;
        digest = step["review_sha256"].as_str().unwrap().to_string();
    }
    let new = history::prepare_resume(&case.package, &case.target, &digest, &session, &run)
        .expect("eligible sealed boundary");
    assert_eq!(new["review"]["prepared"][0]["status"], state);
    assert_eq!(new["review"]["blockers"], json!([]));
    let reviewed = new["review_sha256"].as_str().unwrap();
    assert!(
        history::prepare_resume(&case.package, &case.target, reviewed, &session, &run).is_err()
    );
    assert!(case.prepare_cutover(&digest).is_err());
    let blocked = history::activate(&case.target, reviewed).unwrap_err();
    assert_eq!(history::diagnostic(&blocked)["check"], "cutover_required");
    case.activate_pair(reviewed);
    Ok(new["review"]["prepared"][0].clone())
}

async fn update(store: &Store, mut action: Call) -> Result<Value> {
    let handle = if action.operation == "decideApproval" {
        effects::handle
    } else {
        execution::handle
    };
    action.epoch = store.epoch().to_string();
    let key = RequestKey::new("POST", &action.operation, "decision", &action)?;
    Ok(store.mutate(action, key, |_, _| Ok(()), handle).await?.body)
}

async fn claim(store: &Store) -> Result<Option<execution::Lease>> {
    let mut request = Call::new("worker");
    request.epoch = store.epoch().to_string();
    store
        .write(move |db| execution::claim(db, &request, "native", execution::Limits::new(1)))
        .await
}

async fn workflow(
    scenario: &str,
    state: &str,
    via_reducer: bool,
    approval: Option<&str>,
) -> Result<()> {
    let case = Case::boundary(scenario);
    let (session, run) = identity(&case);
    let path = case.source.join("project/note.txt");
    let previous = path.is_file().then(|| {
        (
            fs::read(&path).unwrap(),
            fs::metadata(&path).unwrap().modified().unwrap(),
        )
    });
    let prepared = before(&case, state, via_reducer)?;
    let store = Store::open(case.target.clone()).await?;
    if previous.is_some() {
        let original = run.clone();
        let protected = store
            .read(move |db| {
                Ok(db.prepare(
                    "SELECT 1 FROM zeek_write_owners w
                     JOIN zeek_operations o ON o.id=w.operation_id AND o.status='succeeded'
                     JOIN zeek_development_executions x ON x.run_id=o.run_id AND x.development_id=w.development_id
                     WHERE o.run_id=? AND w.path_key='note.txt'
                       AND json_extract(o.snapshot_json,'$.target.workspace_id')=w.workspace_id",
                )?.exists([original])?)
            })
            .await?;
        assert!(protected, "The transferred run lost its write reservation.");
    }
    assert!(claim(&store).await?.is_none());
    let snapshot = ask("getRunSnapshot", &run, "run_id");
    let view = store
        .read(move |db| Ok(conversations::handle(db, &snapshot)?.body))
        .await
        .expect("existing public snapshot");
    let mut old = ask("getCheckpointDetails", &session, "session_id");
    old.path.insert(
        "checkpoint_id".into(),
        prepared["source_checkpoint_id"].as_str().unwrap().into(),
    );
    old.query.insert("run_id".into(), run.clone());
    old.query.insert("section".into(), "paths".into());
    store
        .read(move |db| execution::handle(db, &old))
        .await
        .expect("retained original checkpoint");
    let active = &view["run"];
    let version = active["version"].as_i64().unwrap();
    let mut req = match state {
        "waiting_input" => {
            assert_eq!(view["questions"][0]["status"], "pending");
            let mut q = ask("submitRunInput", &run, "run_id");
            q.body = json!({"kind":"answer","question_id":view["questions"][0]["id"],
                "expected_generation":active["generation"],"input":{"content_blocks":[{"type":"text","text":"Keep."}]}});
            q
        }
        "waiting_approval" => {
            let item = &view["approvals"][0];
            assert_eq!(item["allowed_grant_scopes"], json!(["none"]));
            let mut q = ask(
                "decideApproval",
                item["id"].as_str().unwrap(),
                "approval_id",
            );
            q.body = json!({"decision":approval.unwrap(),"expected_version":item["version"],
                "action_digest":item["action_digest"],"grant_scope":"none"});
            q.version = item["version"].as_i64();
            q
        }
        "paused" => {
            assert_eq!(active["checkpoint_ref"]["graph_version"], "zeek-native-v1");
            let mut q = ask("resumeRun", &run, "run_id");
            q.body = json!({"action":"continue","checkpoint_ref":active["checkpoint_ref"],
                "expected_generation":active["generation"],"expected_version":version});
            q
        }
        _ => unreachable!(),
    };
    if req.version.is_none() {
        req.version = Some(version);
    }
    update(&store, req).await.expect("typed human resolution");
    let owner = claim(&store)
        .await?
        .expect("expected an explicitly authorized continuation");
    assert_eq!(owner.run_id, run);
    assert_eq!(owner.session_id, session);
    if scenario == "pre-harness-paused" {
        assert_eq!(
            owner.configuration["harness"],
            json!({"mode":"standard","source":"default","version":1})
        );
    }
    assert!(claim(&store).await?.is_none());
    let current = owner.clone();
    let mut cmd = Call::new("load");
    cmd.epoch = store.epoch().to_owned();
    let (actor, saved) = store
        .write(move |db| {
            let selected = execution::InvocationSpec::active_main(&current, "test/test-model");
            let row = execution::begin_invocation(db, &cmd, &current, &selected)?;
            assert!(!row.created);
            let checkpoint = execution::checkpoint(db, &current)?.unwrap();
            Ok((row.snapshot["id"].as_str().unwrap().to_owned(), checkpoint))
        })
        .await
        .expect("native guarded cursor");
    let view = inference::context::working_view(
        &store,
        Arc::new(owner.clone()),
        &actor,
        Default::default(),
    )
    .await
    .expect("resumed context");
    assert_eq!(saved["state"]["actor"], actor);
    match state {
        "paused" => assert!(view.pending.is_empty()),
        "waiting_input" => {
            assert_eq!(view.pending.len(), 1);
            assert_eq!(view.pending[0].name, "ask_user");
            assert_eq!(saved["state"]["step"], "await_answer");
            let mut cmd = Call::new("resolveQuestion");
            cmd.epoch = store.epoch().to_owned();
            let answer = store
                .write(move |db| execution::boundary(db, &cmd, &owner, true))
                .await?;
            assert_eq!(answer.applied.len(), 1);
            assert_eq!(
                answer.applied[0]["input"]["content_blocks"][0]["text"],
                "Keep."
            );
        }
        "waiting_approval" => {
            assert_eq!(view.pending.len(), 1);
            let call = view.pending[0].clone();
            let mut cmd = Call::new("reviewMigratedApproval");
            cmd.epoch = store.epoch().to_owned();
            let op = owner.configuration["historical_boundary"]["approval_key"]
                .as_str()
                .unwrap()
                .to_owned();
            assert_eq!(
                store
                    .read(move |db| execution::denied_by_history(db, &cmd, &owner, &op, &call))
                    .await?,
                approval == Some("reject")
            );
            assert!(
                store
                    .read(|db| Ok(!db.prepare("SELECT 1 FROM zeek_grants")?.exists([])?))
                    .await?
            );
        }
        _ => unreachable!(),
    }
    if let Some((bytes, modified)) = previous {
        assert_eq!(bytes, fs::read(&path).unwrap());
        assert_eq!(modified, fs::metadata(&path).unwrap().modified().unwrap());
    }
    store.shutdown().await?;
    Ok(())
}

#[tokio::test]
async fn offline_answer_rejoins_without_repeating_a_settled_file_write() {
    workflow("answer", "paused", true, None).await.unwrap();
}
#[tokio::test]
async fn a_pending_question_can_be_answered_once_on_the_new_runtime() {
    workflow("waiting_input", "waiting_input", false, None)
        .await
        .unwrap();
}

fn unresolved_reservation(state: &str) {
    let case = Case::boundary(state);
    let (session, run) = identity(&case);
    let before = case.import();
    let key = before["review_sha256"].as_str().unwrap();
    let after = history::prepare_resume(&case.package, &case.target, key, &session, &run).unwrap();
    assert_eq!(
        after["review"]["blockers"],
        json!(["pending_write_reservation_requires_review"])
    );
    assert!(
        case.prepare_cutover(after["review_sha256"].as_str().unwrap())
            .is_err()
    );
    assert!(!case.source.join("profile/restore.pending.json").exists());
}

#[test]
fn a_main_agent_receipt_cannot_transfer_a_workflow_reservation() {
    unresolved_reservation("foreign-reservation");
}

#[test]
fn a_verified_write_does_not_settle_another_reserved_path() {
    unresolved_reservation("unverified-reservation");
}
#[tokio::test]
async fn interrupted_provider_waits_for_explicit_resume() {
    workflow("paused", "paused", false, None).await.unwrap();
}
#[tokio::test]
async fn paused_before_a_harness_selector_resumes_only_with_explicit_confirmation() {
    workflow("pre-harness-paused", "paused", false, None)
        .await
        .unwrap();
}
#[tokio::test]
async fn rejecting_the_original_approval_never_reopens_its_file() {
    workflow(
        "waiting_approval",
        "waiting_approval",
        false,
        Some("reject"),
    )
    .await
    .unwrap();
}
#[tokio::test]
async fn approved_legacy_proposal_still_requires_native_policy_and_has_no_reusable_grant() {
    workflow(
        "waiting_approval",
        "waiting_approval",
        false,
        Some("approve"),
    )
    .await
    .unwrap();
}
#[test]
fn an_unknown_result_cannot_enter_native_execution() {
    let case = Case::boundary("recovery_required");
    let (session, run) = identity(&case);
    let before = case.import();
    let key = before["review_sha256"].as_str().unwrap();
    assert!(history::prepare_resume(&case.package, &case.target, key, &session, &run).is_err());
    assert_eq!(before, history::status(&case.target).unwrap());
    assert!(case.prepare_cutover(key).is_err());
}

#[tokio::test]
async fn service_startup_does_not_invalidate_the_unvisited_user_provider() {
    let case = Case::boundary("paused");
    let (_, run) = identity(&case);
    before(&case, "paused", false).unwrap();
    let store = Store::open(case.target.clone()).await.unwrap();
    zeekagent_storage::configuration::startup(&store)
        .await
        .unwrap();
    let cmd = ask("getRunSnapshot", &run, "run_id");
    let view = store
        .read(move |db| Ok(conversations::handle(db, &cmd)?.body))
        .await
        .unwrap();
    let active = &view["run"];
    let mut request = ask("resumeRun", &run, "run_id");
    request.version = active["version"].as_i64();
    request.body = json!({"action":"continue","checkpoint_ref":active["checkpoint_ref"],
        "expected_version":active["version"],"expected_generation":active["generation"]});
    update(&store, request).await.unwrap();
    let lease = claim(&store)
        .await
        .unwrap()
        .expect("same model must remain selectable");
    store
        .read(move |db| {
            let exposed =
                zeekagent_storage::configuration::allowed_tools(db, &lease.configuration)?;
            assert!(!exposed.is_empty());
            let model = inference::run::run_binding(db, &lease)?;
            assert_eq!(model.model_ref().as_deref(), Some("test/test-model"));
            assert_eq!(model.source().id, lease.configuration["model_source_id"]);
            Ok(())
        })
        .await
        .unwrap();
    store.shutdown().await.unwrap();
}
