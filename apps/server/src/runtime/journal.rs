use super::*;
use execution::InvocationSpec;
use zeekagent_runtime::ReviewPolicy;
use zeekagent_storage::verification::{self, Decision, Next};

pub fn save(db: &Connection, req: &Call, frame: &Frame) -> Result<()> {
    execution::save_checkpoint(
        db,
        req,
        &frame.owner,
        frame.cursor.checkpoint().map_err(|_| invalid())?,
    )?;
    if matches!(
        frame.cursor.step(),
        Step::Model | Step::Review | Step::Complete
    ) && frame.cursor.calls_remaining() == 0
    {
        execution::transfer_at_boundary(db, req, &frame.owner, &frame.invocation)?;
    }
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
    let goal = verification::live_policy(db, owner)?["strategy"] != "standard";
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
        managed: !owner.run["execution_limit"].is_null() && !verification::self_directed(config),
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
            let spec = InvocationSpec::active_main(&owner, model);
            let row = execution::begin_invocation(db, &req, &owner, &spec)?;
            if row.snapshot["status"] != "running" {
                return Err(invalid());
            }
            let invocation = id(&row.snapshot)?.to_owned();
            let self_checks = verification::self_directed(&owner.configuration);
            let formal = mandatory(db, &owner)?
                || !self_checks
                    && cfg!(windows)
                    && owner.workspace_id.is_some()
                    && owner.working_copy_id.is_some()
                    && verification::requested_at_open(db, &owner)?;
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
                    let current = if let Some(source) = execution::replay_source(db, &req, &owner)?
                    {
                        Cursor::replay(
                            &source,
                            &owner.run_id,
                            owner.generation,
                            &invocation,
                            if formal {
                                ReviewPolicy::Required
                            } else if self_checks {
                                ReviewPolicy::SelfDirected
                            } else {
                                ReviewPolicy::Adaptive
                            },
                        )
                        .map_err(|_| invalid())?
                    } else {
                        Cursor::start(&owner.run_id, owner.generation, &invocation, formal)
                            .map_err(|_| invalid())?
                    };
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
                        json!({"verification_required":current.formal}),
                    )?;
                    phase(
                        db,
                        &req,
                        &owner,
                        Phase::Execute,
                        PhaseState::Started,
                        json!({}),
                    )?;
                    current
                }
            };
            if formal {
                cursor.require_review();
            } else if self_checks {
                cursor.use_self_checks().map_err(|_| invalid())?;
            }
            let mut frame = Frame {
                issued: None,
                owner,
                invocation,
                cursor,
            };
            if frame.cursor.step() == Step::AwaitAnswer
                || frame.cursor.calls_remaining() > 0
                || !boundary(db, &req, &mut frame)?
            {
                zeekagent_storage::delegations::track_inputs(db, &req, &frame.owner)?;
            }
            save(db, &req, &frame)?;
            Ok(frame)
        })
        .await
}

pub fn boundary(db: &Connection, req: &Call, frame: &mut Frame) -> Result<bool> {
    // Registering a background command may advance the dialogue, but never
    // steering, verification or delivery. Keep new user input queued until
    // the issuing worker has committed the exit and final capture.
    if effects::processes::running_command(db, &frame.owner, &frame.invocation)? {
        return Ok(false);
    }
    if db
        .prepare_cached("SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'")?
        .exists([&frame.owner.run_id])?
    {
        verification::supersede(db, req, &frame.owner, &frame.invocation)?;
    }
    let input = execution::boundary(db, req, &frame.owner, true)?;
    let applied = !input.applied.is_empty();
    if applied {
        frame.cursor.input_changed().map_err(|_| invalid())?;
    }
    frame.owner = Arc::new(input.lease);
    if applied {
        zeekagent_storage::delegations::track_inputs(db, req, &frame.owner)?;
    }
    // This is also reached when reopening a saved, undelivered response.
    // Recheck the authoritative net effect, never an SDK count or tool name.
    if frame.cursor.step() == Step::Complete && frame.owner.working_copy_id.is_some() {
        let changes = execution::recorded_changes(db, &frame.owner.run_id)?;
        if changes["unknown_operations"] != 0 || changes["active_operations"] != 0 {
            return Err(Error::outstanding());
        }
        frame
            .cursor
            .observe_changes(changes["total"].as_u64().ok_or_else(invalid)?);
    }
    Ok(applied)
}

struct Delivery {
    verdict: &'static str,
    source: String,
    details: Value,
    reason: Option<&'static str>,
}

fn verdict(
    db: &Connection,
    req: &Call,
    frame: &mut Frame,
    checked: Option<Decision>,
    not_selected: bool,
) -> Result<Option<Delivery>> {
    let lease = &frame.owner;
    let Some(checked) = checked else {
        if frame.cursor.step() == Step::Review && !not_selected || mandatory(db, lease)? {
            return Ok(Some(Delivery {
                verdict: "blocked",
                source: frame.invocation.clone(),
                details: json!({"required":true}),
                reason: Some("Independent verification requires an available isolated workspace."),
            }));
        }
        return Ok(Some(Delivery {
            verdict: "not_required",
            source: frame.invocation.clone(),
            details: json!({"required":false}),
            reason: None,
        }));
    };
    let (version, decision) =
        verification::latest_decision(db, &lease.run_id)?.ok_or_else(invalid)?;
    let details = verification::checkpoint(db, &lease.run_id)?;
    let report = &details["reports"]["acceptance"]["report"];
    if checked != decision || report["version"] != version {
        return Err(invalid());
    }
    if decision.next == Next::RepairProduct
        && frame.cursor.reviewed.as_deref() != Some(version.as_str())
        && verification::admit_repair(db, req, lease, &frame.invocation)?
    {
        frame.cursor.input_changed().map_err(|_| invalid())?;
        frame.cursor.formal = true;
        frame.cursor.reviewed = Some(version);
        if let Some(target) = decision.test_only {
            // Only the host's coverage key, test path and pinned digest cross this boundary.
            // The previous reviewer's prose is not a new developer instruction.
            frame.cursor.repair = Some(json!({"test_only":target}));
            return Ok(None);
        }
        let items=report["acceptance_items"].as_array().into_iter().flatten()
            .filter(|item|item["status"]!="passed")
            .map(|item|json!({"requirement":item["requirement"],"issues":item["issues"],"evidence":item["evidence"]}))
            .collect::<Vec<_>>();
        frame.cursor.repair = Some(json!({"issues":report["issues"],"items":items}));
        return Ok(None);
    }
    let issue = |code: &str| {
        report["issues"]
            .as_array()
            .is_some_and(|items| items.iter().any(|v| v == code))
    };
    let (verdict, reason) = match (decision.next, report["status"].as_str()) {
        (Next::Complete, Some("passed")) => ("verified", None),
        (Next::Preserve | Next::RepairProduct, Some("failed")) => {
            ("failed", Some("Verification found unresolved defects."))
        }
        (Next::Preserve, Some("blocked")) if issue("regression_limit") => (
            "blocked",
            Some("The report can cover only 64 changed tests. All changes were preserved."),
        ),
        (Next::Preserve, Some("blocked")) if issue("removal_limit") => (
            "blocked",
            Some(
                "The report can list only 256 affected paths. All deletions were preserved for review.",
            ),
        ),
        (Next::Preserve | Next::RepairProduct, Some("blocked")) => (
            "blocked",
            Some("Verification did not establish all requirements."),
        ),
        _ => return Err(invalid()),
    };
    frame.cursor.reviewed = Some(version.clone());
    frame.cursor.repair = None;
    Ok(Some(Delivery {
        verdict,
        source: version,
        details,
        reason,
    }))
}

pub async fn deliver(
    engine: &Runs,
    mut frame: Frame,
    stop: &Cancellation,
) -> Result<Option<Frame>> {
    let store = &engine.store;
    // Execute verification outside the writer. Publication checks the actor,
    // input revision, generation and evidence again in the final transaction.
    #[cfg(windows)]
    let checked = if frame.cursor.step() == Step::Review && frame.owner.workspace_id.is_some() {
        crate::review::review(
            engine,
            store,
            frame.owner.clone(),
            &frame.cursor,
            stop,
            None,
        )
        .await
        .map(Some)
    } else {
        Ok(None)
    };
    #[cfg(not(windows))]
    let checked: Result<Option<crate::review::Review>> = Ok(None);
    if stop.cancelled() {
        return Err(invalid());
    }
    let req = call(store, "completeRun");
    store
        .write(move |db| {
            if checked
                .as_ref()
                .err()
                .is_none_or(|e| e.code == "dependency_conflict")
                && boundary(db, &req, &mut frame)?
            {
                save(db, &req, &frame)?;
                return Ok(Some(frame));
            }
            if frame.cursor.step() == Step::Complete && mandatory(db, &frame.owner)? {
                frame.cursor.require_review();
                save(db, &req, &frame)?;
                return Ok(Some(frame));
            }
            if execution::transfer_at_boundary(db, &req, &frame.owner, &frame.invocation)? {
                return Ok(None);
            }
            let checked = checked?;
            let not_selected = matches!(checked, Some(crate::review::Review::NotSelected));
            let decision = match checked {
                Some(crate::review::Review::EntryIncomplete(gap, entry)) => {
                    frame
                        .cursor
                        .return_for_checks(gap, None, entry)
                        .map_err(|_| invalid())?;
                    save(db, &req, &frame)?;
                    return Ok(Some(frame));
                }
                Some(crate::review::Review::Decided(decision)) => Some(decision),
                Some(crate::review::Review::NotSelected) | None => None,
            };
            let Some(result) = verdict(db, &req, &mut frame, decision, not_selected)? else {
                save(db, &req, &frame)?;
                return Ok(Some(frame));
            };
            let owner = &frame.owner;
            let id = frame.cursor.delivery.as_deref().ok_or_else(invalid)?;
            let passed = result.reason.is_none();
            let status = if !passed {
                PhaseState::Failed
            } else if result.verdict == "verified" {
                PhaseState::Completed
            } else {
                PhaseState::Skipped
            };
            execution::record_disposition(
                db,
                &req,
                owner,
                result.verdict,
                &result.source,
                json!({"final_message_id":id,"source":result.verdict,"reason":result.reason}),
            )?;
            phase(
                db,
                &req,
                owner,
                Phase::Execute,
                PhaseState::Completed,
                json!({}),
            )?;
            phase(db, &req, owner, Phase::Verify, status, result.details)?;
            phase(
                db,
                &req,
                owner,
                Phase::Response,
                PhaseState::Completed,
                json!({"delivery":{"final_message_id":id},"verification":result.verdict}),
            )?;
            if frame.cursor.reviewed.is_some() {
                save(db, &req, &frame)?;
            }
            execution::finish_invocation(
                db,
                &req,
                owner,
                &frame.invocation,
                if passed { "succeeded" } else { "failed" },
                result.reason,
                None,
            )?;
            execution::apply(
                db,
                &req,
                owner,
                Action::Finish {
                    outcome: if passed {
                        Outcome::Succeeded
                    } else {
                        Outcome::Failed
                    },
                    reason: result.reason.map(String::from),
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

pub async fn interrupt(store: &Store, owner: Arc<Lease>, code: String) -> Result<()> {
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
            eprintln!("Run interrupted ({code})");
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
