//! Offline fixture for a process whose isolated exit has already been
//! observed. Only this test module installs a synthetic launch.
#[tokio::test]
async fn disabling_the_image_on_disk_after_exit_blocks_publication() {
    exercise("completed", 0, async |host, live, seal, path| {
        std::fs::write(host.store.directory().join("config.yaml"), "settings: {}\n").unwrap();
        let (state, _) = publish(&live, seal, UPDATED).await?;
        assert!(matches!(state, State::Failed));
        assert_eq!(std::fs::read_to_string(path).unwrap(), SOURCE);
        Ok(())
    })
    .await;
}
use super::*;
use effects::{Outcome as State, processes};
use publish::container;

const SOURCE: &str = "before";
const UPDATED: &str = "after";
const FILE: &str = "result.txt";

async fn launch(
    host: &Runs,
    owner: Arc<Lease>,
    actor: &str,
) -> Result<(Live, container::Seal, Value)> {
    let capture = host
        .capture(
            owner.clone(),
            inputs::Stage::Current,
            None,
            false,
            &Cancellation::new(),
        )
        .await?;
    let input = capture.files.digest().to_owned();
    let req = call(&host.store, "prepareTestCommand");
    let executor = actor.to_owned();
    let active = owner.clone();
    let (operation, identity) = host.store.write(move |db| {
        let key = "synthetic-command";
        let arguments = json!({"program":"fixture","argv":[]});
        let prepared = effects::isolation::prepare(db, &active, &executor, key, &arguments, &input)?;
        let dispatch = Dispatch {
            public_call: None,
            key,
            invocation: &executor,
            proposal: &prepared.proposal,
            arguments,
            target: prepared.target,
            context: prepared.context,
            permission_revision: execution::permission_revision(db, &active.session_id)?,
            read_only: false,
            reusable: false,
        };
        let Admission::Granted(permit) = effects::admit(db, &req, &active, dispatch)? else {
            return Err(invalid());
        };
        let id = id(&permit.operation)?.to_owned();
        let auth = effects::authority(db, &req, &active, &id)?;
        permit.grant.consume(&auth, &prepared.proposal).map_err(|_| invalid())?;
        let binding = auth.binding;
        let identity = json!({
            "workspace_id":binding.workspace_id,"session_id":binding.session_id,"run_id":binding.run_id,
            "operation_id":binding.operation_id,"database_generation":binding.database_generation,
            "run_generation":binding.run_generation,"permission_revision":binding.permission_revision,
            "action_fingerprint":prepared.proposal.fingerprint,"input_digest":input,
        });
        Ok((id, identity))
    }).await?;
    let live = Live {
        store: host.store.clone(),
        owner: owner.clone(),
        operation: operation.clone(),
        process: "process_synthetic".into(),
        notice: None,
        handle: Handle::current(),
    };
    let before = host
        .capture(
            owner.clone(),
            inputs::Stage::Before(operation.clone()),
            None,
            false,
            &Cancellation::new(),
        )
        .await?;
    let bound = container::seal(&live, &before).await?;
    let req = call(&host.store, "observeTestLaunch");
    let pid = live.process.clone();
    let launched = identity.clone();
    host.store
        .write(move |db| processes::launch(db, &req, &owner, &operation, &pid, &launched))
        .await?;
    Ok((live, bound, identity))
}

fn archive(text: &str) -> Vec<(String, Vec<u8>)> {
    vec![(FILE.to_owned(), text.as_bytes().to_vec())]
}

async fn exercise(
    termination: &str,
    code: i32,
    check: impl AsyncFnOnce(&Runs, Live, container::Seal, &std::path::Path) -> Result<()>,
) {
    let project = tempfile::tempdir().unwrap();
    let path = project.path().join(FILE);
    std::fs::write(&path, SOURCE).unwrap();
    fixture::run_mode(
        Some(project.path()),
        "workspace_full",
        "isolated",
        async |host, owner, actor| {
            let (live, seal, launch) = launch(host, owner.clone(), actor).await?;
            let result =
                json!({"process_id":live.process,"termination":termination,"exit_code":code});
            let receipt = json!({"launch":launch,"termination":termination,"exit_code":code,
            "output_manifest_digest":container::digest(&archive(UPDATED),&[])?});
            let req = call(&host.store, "observeTestExit");
            let id = live.operation.clone();
            host.store
                .write(move |db| processes::exit(db, &req, &owner, &id, &result, receipt))
                .await?;
            check(host, live, seal, &path).await
        },
    )
    .await
}

async fn publish(live: &Live, seal: container::Seal, content: &str) -> Result<(State, Value)> {
    container::publish(live, seal, archive(content), vec![], &StopToken::default()).await
}

async fn confirmed(
    host: &Runs,
    live: Live,
    seal: container::Seal,
    path: &std::path::Path,
    code: i32,
) -> Result<()> {
    let (outcome, mut receipt) = publish(&live, seal, UPDATED).await?;
    assert!(matches!(outcome, State::Succeeded), "{receipt}");
    assert_eq!(receipt["published_paths"], json!([FILE]));
    assert_eq!(std::fs::read_to_string(path).unwrap(), UPDATED);
    let after = host
        .capture(
            live.owner.clone(),
            inputs::Stage::After(live.operation.clone()),
            None,
            false,
            &Cancellation::new(),
        )
        .await?;
    receipt["after_snapshot_id"] = json!(after.id);
    let req = call(&host.store, "finishTestCommand");
    let active = live.owner.clone();
    let id = live.operation.clone();
    host.store
        .write(move |db| {
            let state = if code == 0 {
                State::Succeeded
            } else {
                State::Failed
            };
            effects::settle(db, &req, Owner::Run(&active), &id, state, receipt)?;
            let changes = execution::recorded_changes(db, &active.run_id)?;
            assert_eq!(changes["total"], 1);
            assert_eq!(changes["files"][0]["path"], FILE);
            assert_eq!(changes["files"][0]["continuous"], true);
            Ok(())
        })
        .await
}

#[tokio::test]
async fn successful_output_and_the_live_after_capture_count_as_one_edit() {
    exercise("completed", 0, async |host, live, seal, path| {
        confirmed(host, live, seal, path, 0).await
    })
    .await;
}

#[tokio::test]
async fn confirmed_nonzero_exit_preserves_changes_without_claiming_success() {
    exercise("completed", 9, async |host, live, seal, path| {
        confirmed(host, live, seal, path, 9).await
    })
    .await;
}

#[tokio::test]
async fn a_timeout_cannot_publish_even_when_the_bytes_match() {
    exercise("timeout", 9, async |_, live, seal, path| {
        let (state, _) = publish(&live, seal, UPDATED).await?;
        assert!(matches!(state, State::Failed));
        assert_eq!(std::fs::read_to_string(path).unwrap(), SOURCE);
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn a_different_archive_cannot_consume_the_exit_receipt() {
    exercise("completed", 0, async |_, live, seal, path| {
        let (state, _) = publish(&live, seal, "other").await?;
        assert!(matches!(state, State::Failed));
        assert_eq!(std::fs::read_to_string(path).unwrap(), SOURCE);
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn withdrawing_permission_after_exit_prevents_writeback() {
    exercise("completed", 0, async |host, live, seal, path| {
        let session = live.owner.session_id.clone();
        host.store
            .write(move |db| {
                db.execute(
                    "UPDATE zeek_sessions SET permission_revision=permission_revision+1 WHERE id=?",
                    [session],
                )?;
                Ok(())
            })
            .await?;
        let (state, _) = publish(&live, seal, UPDATED).await?;
        assert!(matches!(state, State::Failed));
        assert_eq!(std::fs::read_to_string(path).unwrap(), SOURCE);
        Ok(())
    })
    .await;
}
