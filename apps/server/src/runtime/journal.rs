use super::*;
use execution::InvocationSpec;

pub fn save(db: &Connection, req: &Call, frame: &Frame) -> Result<()> {
    execution::save_checkpoint(
        db,
        req,
        &frame.owner,
        frame.cursor.checkpoint().map_err(|_| invalid())?,
    )?;
    Ok(())
}

fn phase(
    db: &Connection,
    req: &Call,
    owner: &Lease,
    phase: Phase,
    status: PhaseState,
    details: Value,
) -> Result<()> {
    execution::apply(
        db,
        req,
        owner,
        Action::Phase {
            phase,
            iteration: 1,
            status,
            details,
            reason: None,
        },
    )?;
    Ok(())
}

fn mandatory(db: &Connection, owner: &Lease) -> Result<bool> {
    let config = &owner.configuration;
    let goal = config["verification_policy"]["strategy"] != "standard";
    let required: bool = db
        .prepare_cached(
            "SELECT json_array_length(snapshot_json,'$.acceptance_criteria')>0
        FROM zeek_developments WHERE id=? AND session_id=?",
        )?
        .query_row(
            [
                config["development_id"].as_str(),
                Some(owner.session_id.as_str()),
            ],
            |r| r.get(0),
        )?;
    Ok(Intent {
        goal,
        managed: !owner.run["execution_limit"].is_null(),
        explicit_requirements: required,
        verification_required: false,
    }
    .needs_verification())
}

pub async fn open(store: &Store, owner: Arc<Lease>) -> Result<Frame> {
    let req = call(store, "openRun");
    store
        .write(move |db| {
            let saved = execution::checkpoint(db, &owner)?;
            let model = owner.configuration["model_ref"]
                .as_str()
                .ok_or_else(invalid)?;
            let spec = InvocationSpec::main(&format!("main/{}", owner.generation), model);
            let row = execution::begin_invocation(db, &req, &owner, &spec)?;
            if row.snapshot["status"] != "running" {
                return Err(invalid());
            }
            let invocation = id(&row.snapshot)?.to_owned();
            let formal = mandatory(db, &owner)?;
            let mut cursor = match saved {
                Some(mut record) => Cursor::resume(
                    record["state"].take(),
                    &owner.run_id,
                    owner.generation,
                    &invocation,
                )
                .map_err(|_| invalid())?,
                None => {
                    if !row.created {
                        return Err(invalid());
                    }
                    phase(
                        db,
                        &req,
                        &owner,
                        Phase::Context,
                        PhaseState::Completed,
                        json!({}),
                    )?;
                    phase(
                        db,
                        &req,
                        &owner,
                        Phase::Intent,
                        PhaseState::Completed,
                        json!({"verification_required":formal}),
                    )?;
                    phase(
                        db,
                        &req,
                        &owner,
                        Phase::Execute,
                        PhaseState::Started,
                        json!({}),
                    )?;
                    Cursor::start(&owner.run_id, owner.generation, &invocation, formal)
                        .map_err(|_| invalid())?
                }
            };
            cursor.formal |= formal;
            let mut frame = Frame {
                owner,
                invocation,
                cursor,
            };
            if frame.cursor.step() != Step::AwaitAnswer && frame.cursor.calls_remaining() == 0 {
                boundary(db, &req, &mut frame)?;
            }
            save(db, &req, &frame)?;
            Ok(frame)
        })
        .await
}

pub fn boundary(db: &Connection, req: &Call, frame: &mut Frame) -> Result<bool> {
    let input = execution::boundary(db, req, &frame.owner, true)?;
    let applied = !input.applied.is_empty();
    if applied {
        frame.cursor.input_changed().map_err(|_| invalid())?;
    }
    frame.owner = Arc::new(input.lease);
    Ok(applied)
}

pub async fn deliver(store: &Store, mut frame: Frame) -> Result<Option<Frame>> {
    let req = call(store, "completeRun");
    store
        .write(move |db| {
            if boundary(db, &req, &mut frame)? {
                save(db, &req, &frame)?;
                return Ok(Some(frame));
            }
            let owner = &frame.owner;
            let id = frame.cursor.delivery.as_deref().ok_or_else(invalid)?;
            if frame.cursor.step() == Step::Review || mandatory(db, owner)? {
                // No provider output, including a self-reported pass, is authority
                // to manufacture an independent acceptance record.
                execution::apply(
                    db,
                    &req,
                    owner,
                    Action::Pause {
                        reason: "Independent verification is required before delivery.".into(),
                    },
                )?;
                return Ok(None);
            }
            execution::record_disposition(
                db,
                &req,
                owner,
                "not_required",
                &frame.invocation,
                json!({"final_message_id":id,"source":"conversation"}),
            )?;
            phase(
                db,
                &req,
                owner,
                Phase::Execute,
                PhaseState::Completed,
                json!({}),
            )?;
            phase(
                db,
                &req,
                owner,
                Phase::Verify,
                PhaseState::Skipped,
                json!({"required":false}),
            )?;
            phase(
                db,
                &req,
                owner,
                Phase::Response,
                PhaseState::Completed,
                json!({"delivery":{"final_message_id":id}}),
            )?;
            execution::finish_invocation(
                db,
                &req,
                owner,
                &frame.invocation,
                "succeeded",
                None,
                None,
            )?;
            execution::apply(
                db,
                &req,
                owner,
                Action::Finish {
                    outcome: Outcome::Succeeded,
                    reason: None,
                },
            )?;
            Ok(None)
        })
        .await
}

pub fn cancelling(db: &Connection, owner: &Lease) -> Result<bool> {
    Ok(db
        .prepare_cached("SELECT status='cancelling' FROM zeek_runs WHERE id=? AND worker_owner=?")?
        .query_row([&owner.run_id, &owner.token], |row| row.get(0))?)
}

pub async fn interrupt(store: &Store, owner: Arc<Lease>) -> Result<()> {
    let req = call(store, "settleRunInterruption");
    store
        .write(move |db| {
            if !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_runs WHERE id=? AND worker_owner=? AND generation=?",
                )?
                .exists(rusqlite::params![
                    owner.run_id,
                    owner.token,
                    owner.generation
                ])?
            {
                return Ok(());
            }
            if cancelling(db, &owner)?
                && effects::ensure_settled(db, Some(&owner.run_id), None).is_ok()
            {
                let active = db
                    .prepare_cached(
                        "SELECT id FROM zeek_invocations WHERE run_id=? AND status='running'
                ORDER BY json_extract(snapshot_json,'$.depth') DESC",
                    )?
                    .query_map([&owner.run_id], |r| r.get::<_, String>(0))?
                    .collect::<rusqlite::Result<Vec<_>>>()?;
                let attempts = db
                    .prepare_cached(
                        "SELECT id FROM zeek_attempts WHERE run_id=? AND status='running'",
                    )?
                    .query_map([&owner.run_id], |r| r.get::<_, String>(0))?
                    .collect::<rusqlite::Result<Vec<_>>>()?;
                for attempt in attempts {
                    if has_stream(db, &attempt)? {
                        execution::finish_message(db, &req, &owner, &attempt, "superseded")?;
                    }
                    execution::finish_attempt(db, &req, &owner, &attempt, "cancelled", None, None)?;
                }
                for invocation in active {
                    execution::finish_invocation(
                        db,
                        &req,
                        &owner,
                        &invocation,
                        "cancelled",
                        None,
                        None,
                    )?;
                }
                execution::apply(
                    db,
                    &req,
                    &owner,
                    Action::Finish {
                        outcome: Outcome::Cancelled,
                        reason: None,
                    },
                )?;
            } else {
                execution::recover_worker(db, &req, &owner)?;
            }
            Ok(())
        })
        .await
}

pub fn has_stream(db: &Connection, attempt: &str) -> Result<bool> {
    Ok(db
        .prepare_cached(
            "SELECT 1 FROM zeek_message_streams s JOIN zeek_messages m ON m.id=s.message_id
        WHERE s.attempt_id=? AND m.status='streaming'",
        )?
        .exists([attempt])?)
}
