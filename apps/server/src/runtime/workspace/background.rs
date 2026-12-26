//! A background command can overlap model requests but cannot outlive its
//! run. The two futures are joined, including on cancellation and errors.
use super::*;
use tokio::sync::{Notify, mpsc, oneshot};

pub(super) struct Launch {
    pub live: Live,
    pub item: Engine,
    pub permit: effects::Admitted,
}

/// Only the owning invocation can hold this handle. It is never serialized.
/// After a restart, the operation journal and process identity take precedence.
pub(in crate::runtime) struct Background {
    queue: mpsc::Sender<Command>,
    active: Option<Active>,
}

struct Active {
    stop: Cancellation,
    completion: oneshot::Receiver<Result<()>>,
}

impl Drop for Background {
    fn drop(&mut self) {
        self.abort();
    }
}

impl Background {
    pub(in crate::runtime) fn abort(&self) {
        if let Some(active) = &self.active {
            active.stop.cancel();
        }
    }
}

struct Command {
    work: Launch,
    stop: Cancellation,
    started: oneshot::Sender<Option<Receipt>>,
    published: oneshot::Receiver<()>,
    finished: oneshot::Sender<Result<()>>,
}

impl Runs {
    pub(in crate::runtime) async fn advance(
        &self,
        frame: Frame,
        stop: &Cancellation,
    ) -> Result<()> {
        let (queue, mut commands) = mpsc::channel::<Command>(1);
        let driver = self.turn(
            frame,
            stop,
            Background {
                queue,
                active: None,
            },
        );
        let worker = async {
            while let Some(command) = commands.recv().await {
                command.run(self, stop).await;
            }
        };
        let (result, ()) = tokio::join!(driver, worker);
        result
    }
}

impl Background {
    #[cfg(test)]
    pub(in crate::runtime) fn inactive() -> Self {
        Self {
            queue: mpsc::channel(1).0,
            active: None,
        }
    }

    pub(in crate::runtime) async fn drain(&mut self) -> Result<()> {
        if let Some(active) = self.active.take() {
            active.completion.await.map_err(|_| invalid())??;
        }
        Ok(())
    }

    pub(in crate::runtime) fn check(&mut self) -> Result<bool> {
        if let Some(active) = &mut self.active {
            match active.completion.try_recv() {
                Ok(result) => {
                    self.active = None;
                    result?;
                }
                Err(oneshot::error::TryRecvError::Empty) => return Ok(true),
                Err(_) => return Err(invalid()),
            }
        }
        Ok(false)
    }

    pub(super) async fn launch(
        &mut self,
        store: &Store,
        frame: Frame,
        tool: ToolCall,
        work: Launch,
    ) -> Result<Option<Frame>> {
        if self.active.is_some() {
            return Err(invalid());
        }
        let operation = work.live.operation.clone();
        let process = work.live.process.clone();
        let attempt = work.permit.attempt_id.clone();
        let (started, ready) = oneshot::channel();
        let (release, published) = oneshot::channel();
        let (finished, completion) = oneshot::channel();
        let stop = Cancellation::new();
        self.queue
            .send(Command {
                work,
                stop: stop.clone(),
                started,
                published,
                finished,
            })
            .await
            .map_err(|_| invalid())?;
        let early = ready.await.map_err(|_| invalid())?;
        let running = early.is_none();
        let req = call(store, "publishProcessHandle");
        let next = store.write(move |db| {
            if let Some(receipt) = early {
                let Some(result) = receipt.settle(db, &req, &frame.owner)? else { return Ok(None) };
                return tools::publish(db, &req, frame, &tool, &attempt, result);
            }
            let op = effects::get(db, &operation)?;
            if op["run_id"] != frame.owner.run_id
                || op["generation"] != frame.owner.generation
                || op["invocation_id"] != frame.invocation
                || op["normalized_action"]["adapter"] != "run_shell"
                || op["normalized_action"]["arguments"]["background"] != true
                || op["status"] != "running"
            {
                return Err(invalid());
            }
            let mut value = json!({"operation_id":operation, "process_id":process, "status":"starting","background":true});
            effects::explain_edit(db, &op, &mut value)?;
            tools::publish_start(db, &req, frame, &tool, &attempt, value)
        }).await?;
        if running {
            self.active = Some(Active { stop, completion });
            release.send(()).map_err(|_| invalid())?;
        }
        Ok(next)
    }
}

impl Command {
    async fn run(self, runs: &Runs, stop: &Cancellation) {
        let Launch {
            mut live,
            item,
            permit,
        } = self.work;
        let owner = live.owner.clone();
        let operation = live.operation.clone();
        let attempt = permit.attempt_id.clone();
        let notice = Arc::new(Notify::new());
        live.notice = Some(notice.clone());
        let cancel = self.stop;
        let work = async {
            let task = async {
                match item {
                    Engine::Native(plan) => {
                        runs.native_task(live, plan, permit, &cancel, "run_shell")
                            .await
                    }
                    Engine::Container(plan) => {
                        Box::pin(runs.container_task(live, *plan, permit, &cancel)).await
                    }
                    _ => Err(invalid()),
                }
            };
            tokio::pin!(task);
            let result = tokio::select! {
                result = &mut task => result,
                _ = stop.wait() => { cancel.cancel(); task.await }
            };
            Receipt {
                result: result.unwrap_or(ResultKind::Unknown),
                operation,
                attempt,
                name: "run_shell".to_owned(),
            }
        };
        tokio::pin!(work);
        tokio::select! {
            biased;
            _ = notice.notified() => {}
            receipt = &mut work => {
                let _ = self.started.send(Some(receipt));
                return;
            }
        }
        if self.started.send(None).is_err() {
            cancel.cancel();
        }
        // The single tool response announces registration, not success. A
        // process that exits quickly must not race the checkpoint of that response.
        let (receipt, _) = tokio::join!(&mut work, async {
            if self.published.await.is_err() {
                cancel.cancel();
            }
        });
        let req = call(&runs.store, "finishBackgroundCommand");
        let result = runs
            .store
            .write(move |db| {
                let attempt = receipt.attempt.clone();
                let Some(observation) = receipt.settle(db, &req, &owner)? else {
                    // Preserve the durable recovery transition made by settle.
                    return Ok(false);
                };
                tools::finish(db, &req, &owner, &attempt, &observation)?;
                Ok(true)
            })
            .await
            .and_then(|settled| if settled { Ok(()) } else { Err(invalid()) });
        let _ = self.finished.send(result);
    }
}
