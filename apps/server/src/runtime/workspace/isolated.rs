//! Bind an isolated command to one immutable image and workspace snapshot.
//! Host process preparation is never reachable through this path.
use super::*;
use effects::{Outcome, isolation, processes};
use std::time::Instant;
use zeekagent_containers as containers;
use zeekagent_storage::configuration;

mod launch;
mod transport;

pub(super) struct Command {
    pub(super) bound: isolation::Prepared,
    engine: containers::Engine,
}

#[cfg(test)]
tokio::task_local! {
    pub(super) static TEST_ENGINE: containers::Engine;
}

fn engine() -> containers::Engine {
    #[cfg(test)]
    if let Ok(engine) = TEST_ENGINE.try_with(Clone::clone) {
        return engine;
    }
    containers::Engine::local()
}

fn unavailable() -> Error {
    Error::new(
        422,
        "invalid_request",
        "Isolated commands require an available, approved command image. No local command was started.",
    )
}

impl Live {
    pub(super) fn publication_authority(&self) -> io::Result<Authority> {
        if self.owner.configuration["execution_mode"] != "isolated" {
            return self.authority();
        }
        let live = self.clone();
        let req = call(&self.store, "checkContainerPublication");
        self.handle
            .block_on(
                self.store
                    .read(move |db| transport::authorized(db, &req, &live)),
            )
            .map_err(io::Error::other)
    }
}

impl Runs {
    pub(super) async fn prepare_isolated(
        &self,
        job: &Job,
        request: Request,
        cancel: &Cancellation,
    ) -> Result<Prepared> {
        if job.read_only
            || job.suite_source.is_some()
            || job.public_call.is_none()
            || job.owner.configuration["execution_mode"] != "isolated"
            || request.arguments.get("write_paths").is_some()
        {
            return Err(unavailable());
        }
        let profile = self.store.directory().to_owned();
        let owner = job.owner.clone();
        let actor = job.invocation.clone();
        let args = request.arguments.clone();
        let settings = self
            .store
            .read(move |db| {
                isolation::preflight(db, &owner, &actor, &args)?;
                configuration::container_settings_on_disk(db, &owner, &profile)
                    .map_err(|_| unavailable())
            })
            .await?;
        let target = job.target(&self.store, &request.name).await?;
        if target.policy != FileScope::default() {
            return Err(denied("A scoped command cannot publish a full workspace."));
        }
        let engine = engine();
        let routed = request.arguments["network_targets"]
            .as_array()
            .is_some_and(|v| !v.is_empty());
        engine
            .command_image(&settings, routed)
            .await
            .map_err(|_| unavailable())?;
        let current = self
            .capture(
                job.owner.clone(),
                inputs::Stage::Current,
                None,
                false,
                cancel,
            )
            .await?;
        let digest = current.files.digest().to_owned();
        let actor = job.invocation.clone();
        let key = job.key.clone();
        let owner = job.owner.clone();
        let args = request.arguments.clone();
        let bound = self
            .store
            .read(move |db| isolation::prepare(db, &owner, &actor, &key, &args, &digest))
            .await?;
        Ok(Prepared {
            revision: target.config.permission_revision,
            request,
            target: bound.target.clone(),
            context: bound.context.clone(),
            plan: Engine::Container(Box::new(Command { bound, engine })),
        })
    }

    pub(super) async fn container_task(
        &self,
        live: Live,
        command: Command,
        permit: effects::Admitted,
        cancel: &Cancellation,
    ) -> Result<ResultKind> {
        let launch = match self.bind_launch(&live, &command, permit, cancel).await {
            Ok(launch) => launch,
            Err(err) => return Ok(ResultKind::Error(err.message)),
        };
        if let Some(notice) = &live.notice {
            notice.notify_one();
        }
        let stop = async {
            tokio::select! {
                _=cancel.wait()=>(),
                _=self.watch_process(live.owner.clone(),live.operation.clone())=>(),
            }
        };
        let started = Instant::now();
        let exit = match Box::pin(command.engine.command(
            launch.plan,
            launch.inputs,
            command.bound.limits,
            launch.access,
            stop,
        ))
        .await
        {
            Ok(exit) => exit,
            Err(_) => {
                let current = live.clone();
                let req = call(&self.store, "interruptContainer");
                self.store
                    .write(move |db| {
                        processes::interrupted(db, &req, &current.owner, &current.operation, true)
                    })
                    .await?;
                self.container_cleanup.notify_one();
                return Ok(ResultKind::Unknown);
            }
        };
        let pending = launch::Receipt {
            seal: launch.seal,
            started,
            launch: launch.native,
            snapshot: launch.snapshot,
        };
        self.record_container(live, pending, exit, cancel).await
    }
}
