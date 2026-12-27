//! Explicit write paths request a disposable command tree, never host access.
use super::*;
use effects::{Outcome as State, command_snapshot};
use std::time::Instant;

pub(super) mod container;
mod plan;
mod writeback;

fn adapter_error(error: native::Error) -> Error {
    Error::new(422, "invalid_request", &reason(&error))
}

impl Runs {
    pub(super) async fn publish_command(
        &self,
        job: Job,
        request: Request,
        cancel: &Cancellation,
    ) -> Result<Progress> {
        if cancel.cancelled() {
            return Err(invalid());
        }
        if job.read_only
            || job.suite_source.is_some()
            || effects::host::requested(&request.arguments)
        {
            return Ok(Progress::Skip(Observation::error(
                &request.name,
                "This actor or target cannot run a scoped workspace command.",
            )));
        }
        let owner = job.owner.clone();
        let admitted = async {
            let plan = plan::prepare(self, &job, request, cancel).await?;
            if let Some(deferred) = self
                .command_instruction_gate(&job, &plan.target, &plan.arguments)
                .await?
            {
                return Ok(Err(deferred));
            }
            plan::admit(self, job, plan).await.map(Ok)
        }
        .await;
        let (admission, command, target) = match admitted {
            Ok(Ok(value)) => value,
            Ok(Err(deferred)) => return Ok(Progress::Skip(deferred)),
            Err(e) if matches!(e.status, 400 | 403 | 404 | 409 | 412 | 422) => {
                return Ok(Progress::Skip(Observation::error("run_shell", &e.message)));
            }
            Err(e) => return Err(e),
        };
        let permit = match admission {
            Admission::Waiting(_) => return Ok(Progress::Pending),
            Admission::Denied(message) => {
                return Ok(Progress::Skip(Observation::error("run_shell", &message)));
            }
            Admission::Granted(permit) => *permit,
        };
        let operation = id(&permit.operation)?.to_owned();
        let live = Live {
            owner,
            operation: operation.clone(),
            store: self.store.clone(),
            handle: Handle::current(),
            process: zeekagent_storage::new_id("process"),
            notice: None,
        };
        let attempt = permit.attempt_id.clone();
        let result = self
            .isolated_command(live, command, permit, target, cancel)
            .await
            .unwrap_or(ResultKind::Unknown);
        Ok(Progress::Finished(Receipt {
            result,
            operation,
            attempt,
            name: "run_shell".into(),
        }))
    }

    async fn isolated_command(
        &self,
        live: Live,
        command: native::ScopedCommand,
        permit: effects::Admitted,
        target: Target,
        cancel: &Cancellation,
    ) -> Result<ResultKind> {
        let stop = StopToken::default();
        let signal = stop.clone();
        let current = live.clone();
        let started = Instant::now();
        let mut work = tokio::task::spawn_blocking(move || {
            command.run(
                permit.grant,
                &signal,
                |record| current.record_launch(record),
                || current.authority(),
            )
        });
        let execution = tokio::select! {
            result=&mut work=>result,
            _=cancel.wait()=>{stop.cancel();work.await},
            _=self.watch_process(live.owner.clone(),live.operation.clone())=>{stop.cancel();work.await},
        };
        let (executed, output) = match execution {
            Ok(Ok(result)) => result,
            Err(_) | Ok(Err(native::Error::Unknown(_))) => return Ok(ResultKind::Unknown),
            Ok(Err(error)) => return Ok(ResultKind::Error(reason(&error))),
        };
        let current = live.clone();
        let operation = live.operation.clone();
        let action = permit.operation["normalized_action"].clone();
        let mut finished = tokio::task::spawn_blocking(move || {
            current.output(&permit.operation, executed, started)
        })
        .await
        .map_err(|_| invalid())??;
        finished.result["after_snapshot_id"] = Value::Null;
        let req = call(&live.store, "recordPrivateCommandExit");
        let owner = live.owner.clone();
        let (mut state, mut result, outputs) = live
            .store
            .write(move |db| {
                let allowed = effects::authority(db, &req, &owner, &operation).is_ok();
                finished.persist(db, &req, &owner, &operation, allowed)
            })
            .await?;
        result["execution_scope"] = json!("command_snapshot");
        result["input_snapshot_id"] = action["before_snapshot_id"].clone();
        result["input_snapshot_digest"] = action["snapshot_digest"].clone();
        result["integrated_input"] = action["integrated_input"].clone();
        result["excluded_task_ids"] = action["excluded_task_ids"].clone();
        result["published_paths"] = json!([]);
        let snapshot = action["after_snapshot_id"]
            .as_str()
            .ok_or_else(invalid)?
            .to_owned();
        let publish = matches!(state, State::Succeeded)
            && action["write_paths"]
                .as_array()
                .is_some_and(|items| !items.is_empty());
        if cancel.cancelled() {
            stop.cancel();
        }
        let checked = writeback::inspect(
            &live,
            &target,
            output,
            snapshot.clone(),
            stop.clone(),
            publish,
        )
        .await;
        match checked {
            Ok(data) => {
                result["after_snapshot_id"] = json!(snapshot);
                if publish {
                    if cancel.cancelled() {
                        stop.cancel();
                    }
                    let (outcome, receipt) = writeback::publish(&live, data, &stop).await?;
                    if matches!(outcome, State::Unknown) {
                        return Ok(ResultKind::Unknown);
                    }
                    state = outcome;
                    result
                        .as_object_mut()
                        .ok_or_else(invalid)?
                        .extend(receipt.as_object().ok_or_else(invalid)?.clone());
                }
            }
            Err(error) => {
                state = State::Failed;
                result["error"] = json!(error.message);
            }
        }
        Ok(ResultKind::Recorded(state, result, outputs))
    }
}
