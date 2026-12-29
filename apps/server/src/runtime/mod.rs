//! Composition root for one active run. Only the scheduler takes a worker lease.
//! The continuation is a persisted cursor, not a retained async stack.
mod exchange;
mod journal;
mod tools;
#[cfg(windows)]
mod workspace;

use crate::workers::{Signals, call};
use rusqlite::Connection;
use serde_json::{Value, json};
use std::sync::Arc;
use tokio::sync::{Semaphore, watch};
use zeekagent_api::BrowserHost;
use zeekagent_model_api::ToolCall;
use zeekagent_models::client::Cancellation;
use zeekagent_runtime::{Access, AdviceCache, Cursor, Input, Intent, Step, Transition};
use zeekagent_scheduler::Queue;
use zeekagent_storage::{
    Call, Error, Result, Store, effects,
    execution::{self, Action, Lease, Limits, Outcome, Phase, PhaseState},
    inference::{
        self,
        context::{self, WorkingView},
    },
};

pub(crate) struct Runs {
    store: Arc<Store>,
    models: Arc<Semaphore>,
    limits: Limits,
    changes: watch::Receiver<u64>,
    process_controls: watch::Sender<()>,
    #[cfg(windows)]
    pub(crate) container_cleanup: Arc<tokio::sync::Notify>,
    browser: BrowserHost,
    #[cfg(windows)]
    programs: tokio::sync::OnceCell<workspace::Programs>,
}

struct Frame {
    owner: Arc<Lease>,
    invocation: String,
    cursor: Cursor,
    // Ephemeral only. Recovery reconstructs pending calls from the signed journal.
    issued: Option<(Arc<context::Proposal>, std::collections::VecDeque<ToolCall>)>,
}

fn invalid() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The persisted execution no longer matches the current run.",
    )
}

fn id(item: &Value) -> Result<&str> {
    item["id"]
        .as_str()
        .filter(|id| !id.is_empty())
        .ok_or_else(invalid)
}

impl Runs {
    #[cfg(windows)]
    pub(crate) async fn install_mcp(&self) -> Result<()> {
        if let Some(backend) = self.programs().await?.sandbox.clone() {
            zeekagent_storage::configuration::install_mcp_sandbox(&self.store, backend)?;
        }
        Ok(())
    }
    pub fn new(
        store: Arc<Store>,
        models: Arc<Semaphore>,
        runs: usize,
        changes: watch::Receiver<u64>,
        browser: BrowserHost,
    ) -> Result<Self> {
        let limits = Limits::new(u32::try_from(runs).map_err(|_| invalid())?);
        Ok(Self {
            store,
            models,
            limits,
            changes,
            process_controls: watch::channel(()).0,
            #[cfg(windows)]
            container_cleanup: Default::default(),
            browser,
            #[cfg(windows)]
            programs: Default::default(),
        })
    }

    async fn denied(&self, owner: Arc<Lease>) -> bool {
        let req = call(&self.store, "readExecutionAuthority");
        self.store
            .read(move |db| execution::validate_lease(db, &req, &owner))
            .await
            .is_err()
    }

    async fn monitor(&self, owner: Arc<Lease>, mut shutdown: watch::Receiver<bool>) {
        let mut changes = self.changes.clone();
        changes.borrow_and_update();
        if self.denied(owner.clone()).await {
            return;
        }
        loop {
            tokio::select! {
                _=async{let _=shutdown.wait_for(|s|*s).await;}=>return,
                signal=changes.changed()=>{
                    if signal.is_err()||self.denied(owner.clone()).await{return;}
                }
            }
        }
    }

    async fn run(&self, owner: Arc<Lease>, stop: &Cancellation) -> Result<()> {
        if owner.run["checkpoint_ref"].is_object()
            && !execution::verify_continuation(&self.store, &owner, stop).await?
        {
            return Ok(());
        }
        #[cfg(windows)]
        if owner.configuration["workflow"].is_object() {
            return crate::tasks::workflow(self, &self.store, owner, stop).await;
        }
        let frame = journal::open(&self.store, owner).await?;
        #[cfg(windows)]
        if frame.owner.configuration["harness"]["mode"] == "standard" {
            let source = frame.invocation.clone();
            // Resolve a managed turn's action constraints before parallel
            // planning. Child proposals must inherit the same write ceiling.
            // A read-only mandate cannot distribute a write scope. Individual
            // actions still go through the normal scope and permission gates.
            let limit = &frame.owner.run["execution_limit"];
            if limit.is_object()
                && limit["permission_level"] != "workspace_readonly"
                && frame.cursor.step() == Step::Model
            {
                crate::tasks::resolve_scope(self, &self.store, frame.owner.clone(), &source, stop)
                    .await?;
            }
            return crate::tasks::drive(
                self,
                &self.store,
                frame.owner.clone(),
                &source,
                stop,
                Box::pin(self.advance(frame, stop)),
            )
            .await;
        }
        Box::pin(self.advance(frame, stop)).await
    }

    #[cfg(not(windows))]
    async fn advance(&self, frame: Frame, stop: &Cancellation) -> Result<()> {
        self.turn(frame, stop).await
    }

    async fn turn(
        &self,
        mut frame: Frame,
        stop: &Cancellation,
        #[cfg(windows)] mut background: workspace::Background,
    ) -> Result<()> {
        let mut advice = AdviceCache::default();
        let mut previous = None;
        loop {
            if stop.cancelled() {
                return Err(invalid());
            }
            #[cfg(windows)]
            background.check()?;
            if matches!(frame.cursor.step(), Step::Review | Step::Complete) {
                #[cfg(windows)]
                background.drain().await?;
                previous = None;
                match journal::deliver(self, frame, stop).await? {
                    Some(next) => {
                        frame = next;
                        continue;
                    }
                    None => return Ok(()),
                }
            }
            let (access, steered) = self.access(&frame).await?;
            if !steered
                && frame.cursor.step() == Step::Tools
                && let Some((_, calls)) = &mut frame.issued
                && calls
                    .front()
                    .is_some_and(|tool| tool.name != "manage_context")
            {
                if frame.cursor.calls_remaining() != calls.len() {
                    return Err(invalid());
                }
                let tool = calls.pop_front().ok_or_else(invalid)?;
                frame.cursor.verify(&tool).map_err(|_| invalid())?;
                if calls.is_empty() {
                    frame.issued = None;
                }
                let next = self
                    .execute_tool(
                        frame,
                        None,
                        &access,
                        tool,
                        stop,
                        #[cfg(windows)]
                        &mut background,
                    )
                    .await?;
                let Some(current) = next else { return Ok(()) };
                frame = current;
                continue;
            }
            frame.issued = None;
            let started = std::time::Instant::now();
            let mut view = context::advance(
                &self.store,
                frame.owner.clone(),
                &frame.invocation,
                frame.cursor.context.clone(),
                previous.take(),
            )
            .await?;
            view.history_build_us = started.elapsed().as_micros().min(u64::MAX as u128) as u64;
            if frame.cursor.calls_remaining() != view.pending.len() {
                return Err(invalid());
            }
            let next = if steered && frame.cursor.step() != Step::AwaitAnswer {
                #[cfg(windows)]
                background.drain().await?;
                self.apply_steering(frame, view.pending).await?
            } else if frame.cursor.step() == Step::Model {
                let next = self
                    .generate(
                        frame,
                        &view,
                        &access,
                        &mut advice,
                        stop,
                        #[cfg(windows)]
                        &mut background,
                    )
                    .await?;
                previous = view.into_cache();
                next
            } else {
                let tool = view.pending.first().ok_or_else(invalid)?.clone();
                frame.cursor.verify(&tool).map_err(|_| invalid())?;
                self.execute_tool(
                    frame,
                    Some(&mut view),
                    &access,
                    tool,
                    stop,
                    #[cfg(windows)]
                    &mut background,
                )
                .await?
            };
            let Some(current) = next else { return Ok(()) };
            frame = current;
        }
    }
}

impl Queue for Runs {
    type Work = Lease;
    type Error = Error;
    type Cursor = Signals;
    fn capacity(&self) -> usize {
        self.limits.concurrent_runs as usize
    }
    fn subscribe(&self) -> Signals {
        Signals(self.store.subscribe())
    }
    async fn claim(&self, free: usize) -> Result<Vec<Lease>> {
        let limits = self.limits;
        if !self
            .store
            .read(move |db| execution::has_ready(db, limits))
            .await?
        {
            return Ok(Vec::new());
        }
        let mut req = call(&self.store, "claimRun");
        self.store
            .schedule(zeekagent_storage::Priority::Ready, move |db| {
                req.now = zeekagent_storage::utc_now();
                let mut rows = Vec::new();
                for _ in 0..free {
                    let Some(owner) = execution::claim(db, &req, "runtime", limits)? else {
                        break;
                    };
                    rows.push(owner);
                }
                Ok(rows)
            })
            .await
    }
    async fn execute(&self, lease: Lease, stop: watch::Receiver<bool>) -> Result<()> {
        let owner = Arc::new(lease);
        let cancel = Cancellation::new();
        let task = self.run(owner.clone(), &cancel);
        tokio::pin!(task);
        let result = tokio::select! {
            biased;
            _=self.monitor(owner.clone(),stop)=>{cancel.cancel();task.await},
            result=&mut task=>result
        };
        if let Err(error) = result {
            // Reconcile only this lease. A request failure must not take down
            // unrelated runs or release an uncertain external effect.
            journal::interrupt(&self.store, owner, error.code.to_string()).await?;
        }
        Ok(())
    }
}
