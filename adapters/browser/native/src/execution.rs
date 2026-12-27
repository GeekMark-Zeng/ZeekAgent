use std::future::Future;
use std::io;
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use serde::Serialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::{Semaphore, mpsc, watch};
use zeekagent_security::{Authority, AuthorizedAction, Binding, Effect, ProposedAction, Targets};

use crate::flow::Flow;
use crate::host::nonce;
use crate::receipts::{self, Admission, Completed, Delivery, Frame};
use crate::{Capability, Error, Host, Result, Scenario};

pub type JournalResult<'a, T> = Pin<Box<dyn Future<Output = io::Result<T>> + Send + 'a>>;

/// Stored before dispatch and before acknowledging every browser action. A
/// pending Started entry after a crash must be reconciled, never resubmitted.
#[derive(Clone, Serialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum Entry {
    Started {
        execution_id: String,
        owner: Value,
        workspace_id: String,
        database_generation: u64,
        permission_revision: u64,
        action_fingerprint: String,
        input_digest: String,
        scenario: Box<Scenario>,
        host: Box<Capability>,
    },
    NotStarted {
        execution_id: String,
    },
    Checkpoint {
        execution_id: String,
        checkpoint: Value,
    },
    Finished {
        execution_id: String,
        passed: bool,
        report: Value,
    },
    Unknown {
        execution_id: String,
    },
}

pub struct Artifact {
    pub execution_id: String,
    pub filename: String,
    pub media_type: String,
    pub digest: String,
    pub data: Vec<u8>,
}

/// Each journal is scoped to the operation being executed. Implementations
/// persist through the service writer or fail. Neither the page nor the
/// model can supply the artifact identity or a grant.
pub trait BrowserJournal: Send + Sync + 'static {
    fn authority(&self) -> JournalResult<'_, Authority>;
    fn persist(&self, entry: Entry) -> JournalResult<'_, ()>;
    fn publish(&self, artifact: Artifact) -> JournalResult<'_, String>;
}

#[derive(Debug)]
pub struct Verification {
    pub passed: bool,
    pub report: Value,
}

type ReadResource = dyn Fn(&Binding, &str) -> Result<Vec<u8>> + Send + Sync;
type CheckOwner = dyn Fn(&Binding) -> Result<()> + Send + Sync;

pub struct Prepared {
    host: Host,
    epoch: String,
    action: ProposedAction,
    capability: Capability,
    digest: String,
    scenario: Scenario,
    check_owner: Box<CheckOwner>,
    read: Arc<ReadResource>,
    output_limit: usize,
    #[cfg(windows)]
    application: Option<crate::application::Prepared>,
    #[cfg(windows)]
    worker: Option<zeekagent_sandbox::BrowserService>,
}

impl Host {
    #[cfg(windows)]
    pub fn prepare(
        &self,
        inputs: zeekagent_sandbox::FrozenInputs,
        scenario: Scenario,
        output_limit: usize,
    ) -> Result<Prepared> {
        if scenario.service().is_some() || scenario.is_webkit() {
            return Err(Error::Denied);
        }
        self.prepare_site(inputs, scenario, output_limit)
    }

    #[cfg(windows)]
    pub fn prepare_webkit(
        &self,
        inputs: zeekagent_sandbox::FrozenInputs,
        scenario: Scenario,
        output_limit: usize,
        sandbox: &zeekagent_sandbox::Sandbox,
    ) -> Result<Prepared> {
        if !scenario.is_webkit() || scenario.service().is_some() {
            return Err(Error::Denied);
        }
        let mut site = self.prepare_site(inputs.clone(), scenario, output_limit)?;
        let worker = inputs
            .browser_webkit(sandbox, &site.action, site.scenario.timeout())
            .map_err(|_| Error::Capability)?;
        site.action = worker.action().clone();
        site.worker = Some(worker);
        Ok(site)
    }

    #[cfg(windows)]
    pub fn prepare_service(
        &self,
        inputs: zeekagent_sandbox::FrozenInputs,
        scenario: Scenario,
        output_limit: usize,
        sandbox: &zeekagent_sandbox::Sandbox,
        source: Value,
    ) -> Result<Prepared> {
        let mount = scenario.service().ok_or(Error::Invalid)?;
        let item = inputs
            .manifest()
            .files
            .iter()
            .find(|f| f.path == mount.entry_path)
            .ok_or(Error::Denied)?;
        crate::application::validate(&scenario, &source, &item.digest)?;
        let mut site = self.prepare_site(inputs.clone(), scenario, output_limit)?;
        let service = site.scenario.service().ok_or(Error::Invalid)?;
        let stamp = serde_json::to_vec(&("adopted-service-v1", site.action.fingerprint, &source))
            .map_err(|_| Error::Invalid)?;
        site.action.fingerprint = Sha256::digest(stamp).into();
        let command = inputs
            .browser_service(
                sandbox,
                &site.action,
                &service.entry_path,
                &service.mount,
                site.scenario.timeout(),
            )
            .map_err(|_| Error::Denied)?;
        site.action = command.action().clone();
        site.application = Some(crate::application::Prepared { command, source });
        Ok(site)
    }

    #[cfg(windows)]
    fn prepare_site(
        &self,
        inputs: zeekagent_sandbox::FrozenInputs,
        scenario: Scenario,
        output_limit: usize,
    ) -> Result<Prepared> {
        if output_limit == 0 {
            return Err(Error::Invalid);
        }
        let (epoch, capability) = self.provider()?;
        let manifest = inputs.manifest();
        let file = |name: &str| {
            manifest
                .files
                .binary_search_by(|f| f.path.as_str().cmp(name))
                .is_ok()
        };
        if !file(scenario.entry_path())
            || scenario.input_paths().iter().any(|path| {
                path != "." && !file(path) && manifest.directories.binary_search(path).is_err()
            })
            || manifest
                .files
                .iter()
                .any(|file| !scenario.declares(&file.path))
        {
            return Err(Error::Denied);
        }
        let canonical = serde_json::to_vec(&(
            "paired-browser-v1",
            inputs.workspace_id(),
            inputs.workspace_identity(),
            inputs.digest(),
            &scenario,
            capability.fingerprint(),
            output_limit,
        ))
        .map_err(|_| Error::Invalid)?;
        let action = ProposedAction {
            workspace_id: inputs.workspace_id().into(),
            tool: "run_browser".into(),
            effect: Effect::WorkspaceCommand { read_only: true },
            targets: Targets::AllInside,
            high_risk: false,
            fingerprint: Sha256::digest(&canonical).into(),
        };
        let owner = inputs.clone();
        Ok(Prepared {
            host: self.clone(),
            epoch,
            capability,
            scenario,
            output_limit,
            action,
            application: None,
            worker: None,
            digest: inputs.digest().to_owned(),
            check_owner: Box::new(move |binding| {
                owner
                    .check_owner(binding, "run_browser")
                    .map_err(|_| Error::Denied)
            }),
            read: Arc::new(move |binding, path| {
                inputs
                    .browser_resource(binding, path)
                    .map_err(|_| Error::Denied)
            }),
        })
    }
}

impl Prepared {
    pub fn action(&self) -> &ProposedAction {
        &self.action
    }

    pub async fn run(
        self,
        grant: AuthorizedAction,
        journal: Arc<dyn BrowserJournal>,
        mut stop: watch::Receiver<bool>,
    ) -> Result<Verification> {
        grant
            .check_proposal(&self.action)
            .map_err(|_| Error::Denied)?;
        (self.check_owner)(grant.binding())?;
        let id = nonce()?;
        let (sender, receiver) = mpsc::channel(2);
        let (revoked, mut cancelled) = watch::channel(false);
        #[cfg(windows)]
        let grant = match (self.application, self.worker) {
            (Some(app), None) => Credential::Service(Box::new(
                crate::application::Application::bind(app, &self.scenario, grant)?,
            )),
            (None, Some(worker)) if self.scenario.is_webkit() => {
                Credential::WebKit(Arc::new(worker.bind(grant).map_err(|_| Error::Denied)?))
            }
            (None, None) if !self.scenario.is_webkit() => Credential::Page(grant),
            _ => return Err(Error::Denied),
        };
        #[cfg(not(windows))]
        let grant = Credential::Page(grant);
        let job = Arc::new(Job {
            id: id.clone(),
            grant,
            journal: journal.clone(),
            stop: stop.clone(),
            read: self.read,
            scenario: self.scenario,
            action: self.action,
            revoked,
            queue: Mutex::new(Admission::new(sender)),
            page: AtomicBool::new(false),
            entry: AtomicBool::new(false),
            resources: Semaphore::new(16),
        });
        job.current().await?;
        let owner = job.grant.binding();
        journal
            .persist(Entry::Started {
                execution_id: id.clone(),
                owner: job.owner(),
                workspace_id: owner.workspace_id.clone(),
                database_generation: owner.database_generation,
                permission_revision: owner.permission_revision,
                input_digest: self.digest,
                scenario: Box::new(job.scenario.clone()),
                host: Box::new(self.capability.clone()),
                action_fingerprint: hex::encode(job.action.fingerprint),
            })
            .await
            .map_err(|_| Error::Unknown)?;
        // Move the sole grant into this job. Keep verifying it at each action
        // boundary until the final durable acknowledgement retires the lease.
        let admission = job
            .current()
            .await
            .and_then(|()| self.host.dispatch(&self.epoch, job.clone()));
        if let Err(cause) = admission {
            journal
                .persist(Entry::NotStarted { execution_id: id })
                .await
                .map_err(|_| Error::Unknown)?;
            return Err(cause);
        }
        let mut ticket = Ticket {
            host: self.host,
            epoch: self.epoch,
            job: job.clone(),
            terminal: None,
        };
        let result = tokio::select! {
            biased;
            _ = cancelled.wait_for(|revoked| *revoked) => Err(Error::Unknown),
            _ = stop.wait_for(|requested| *requested) => Err(Error::Unknown),
            _ = tokio::time::sleep(job.scenario.timeout()) => Err(Error::Unknown),
            outcome = job.execute(receiver,self.capability,self.output_limit) => outcome,
        };
        if let Ok((outcome, terminal)) = result {
            if !job.scenario.is_webkit() {
                ticket.terminal = Some(terminal);
            }
            return Ok(outcome);
        }
        drop(ticket);
        // The Started entry remains recoverable if even this transaction fails.
        let _ = journal.persist(Entry::Unknown { execution_id: id }).await;
        Err(Error::Unknown)
    }
}

struct Ticket {
    host: Host,
    epoch: String,
    job: Arc<Job>,
    terminal: Option<Completed>,
}

impl Drop for Ticket {
    fn drop(&mut self) {
        self.host
            .retire(&self.epoch, &self.job, self.terminal.take());
    }
}

enum Credential {
    Page(AuthorizedAction),
    #[cfg(windows)]
    WebKit(Arc<zeekagent_sandbox::AuthorizedService>),
    #[cfg(windows)]
    Service(Box<crate::application::Application>),
}

impl Credential {
    fn binding(&self) -> &Binding {
        match self {
            Self::Page(grant) => grant.binding(),
            #[cfg(windows)]
            Self::WebKit(grant) => grant.binding(),
            #[cfg(windows)]
            Self::Service(app) => app.grant.binding(),
        }
    }
    fn verify(&self, live: &Authority, action: &ProposedAction) -> bool {
        match self {
            Self::Page(grant) => grant.verify(live, action).is_ok(),
            #[cfg(windows)]
            Self::WebKit(grant) => grant.verify(live, action).is_ok(),
            #[cfg(windows)]
            Self::Service(app) => app.grant.verify(live, action).is_ok(),
        }
    }
}

pub(crate) struct Job {
    pub id: String,
    pub scenario: Scenario,
    pub journal: Arc<dyn BrowserJournal>,
    grant: Credential,
    action: ProposedAction,
    stop: watch::Receiver<bool>,
    revoked: watch::Sender<bool>,
    queue: Mutex<Admission>,
    page: AtomicBool,
    entry: AtomicBool,
    resources: Semaphore,
    read: Arc<ReadResource>,
}

impl Job {
    fn owner(&self) -> Value {
        let owner = self.grant.binding();
        json!({
            "session_id":owner.session_id,"run_id":owner.run_id,
            "operation_id":owner.operation_id,"generation":owner.run_generation,
        })
    }

    pub fn announcement(&self) -> Value {
        let mut event = self.owner();
        event["kind"] = json!("available");
        event["execution_id"] = json!(self.id);
        event
    }

    pub fn revoke(&self) {
        self.revoked.send_replace(true);
        self.resources.close();
        #[cfg(windows)]
        if let Some(app) = self.service() {
            app.revoke();
        }
    }

    pub fn cancelled(&self) -> bool {
        *self.revoked.borrow() || *self.stop.borrow() || self.stop.has_changed().is_err()
    }

    pub async fn current(&self) -> Result<()> {
        let live = self.journal.authority().await.map_err(|_| Error::Denied);
        if self.cancelled() {
            return Err(Error::Denied);
        }
        if !live.is_ok_and(|authority| self.grant.verify(&authority, &self.action)) {
            self.revoke();
            return Err(Error::Denied);
        }
        Ok(())
    }

    pub async fn claim(&self, attempt: &str) -> Result<Value> {
        self.current().await?;
        self.queue
            .lock()
            .map_err(|_| Error::Denied)?
            .claim(attempt)?;
        let mut scenario = json!(&self.scenario);
        if let Some(service) = self.scenario.service() {
            scenario["service"] = json!({"mount":service.mount});
        }
        Ok(json!({"execution_id":self.id,"owner":self.owner(),"scenario":scenario}))
    }

    pub async fn decline(&self, attempt: &str) -> Result<Value> {
        self.current().await?;
        let waiter = self
            .queue
            .lock()
            .map_err(|_| Error::Denied)?
            .decline(attempt)?;
        receipts::receive(waiter).await
    }

    pub async fn submit(&self, frame: Frame) -> Result<Value> {
        self.current().await?;
        let waiter = self
            .queue
            .lock()
            .map_err(|_| Error::Denied)?
            .submit(frame)?;
        receipts::receive(waiter).await
    }

    pub fn entered(&self) -> bool {
        self.entry.load(Ordering::Acquire)
    }

    #[cfg(windows)]
    pub fn service(&self) -> Option<&crate::application::Application> {
        if let Credential::Service(app) = &self.grant {
            Some(app)
        } else {
            None
        }
    }

    #[cfg(windows)]
    pub async fn exchange(&self, input: Value) -> Result<Value> {
        if !self.page.load(Ordering::Acquire) {
            return Err(Error::Denied);
        }
        let app = self.service().ok_or(Error::Denied)?;
        let outcome = app.exchange(self, input).await;
        if matches!(outcome, Err(Error::Unknown)) {
            self.revoke();
        }
        outcome
    }

    pub async fn resource(&self, path: &str) -> Result<Vec<u8>> {
        if !self.page.load(Ordering::Acquire) || !self.scenario.declares(path) {
            return Err(Error::Denied);
        }
        let _slot = self.resources.acquire().await.map_err(|_| Error::Denied)?;
        self.current().await?;
        let read = self.read.clone();
        let owner = self.grant.binding().clone();
        let entry = path == self.scenario.entry_path();
        let path = path.to_owned();
        let data = tokio::time::timeout(
            std::time::Duration::from_secs(5),
            tokio::task::spawn_blocking(move || read(&owner, &path)),
        )
        .await
        .map_err(|_| Error::Denied)?
        .map_err(|_| Error::Denied)??;
        self.current().await?;
        if entry {
            #[cfg(windows)]
            if let Some(app) = self.service() {
                app.entered(&data)?;
            }
            self.entry.store(true, Ordering::Release);
        }
        Ok(data)
    }

    async fn execute(
        self: &Arc<Self>,
        receiver: mpsc::Receiver<Delivery>,
        capability: Capability,
        output_limit: usize,
    ) -> Result<(Verification, Completed)> {
        let drive = self.drive(receiver, capability, output_limit);
        #[cfg(windows)]
        if let Credential::WebKit(grant) = &self.grant {
            let worker = crate::webkit::run(self.clone(), grant.clone());
            return tokio::try_join!(drive, worker).map(|(outcome, ())| outcome);
        }
        drive.await
    }

    async fn drive(
        &self,
        mut receiver: mpsc::Receiver<Delivery>,
        capability: Capability,
        output_limit: usize,
    ) -> Result<(Verification, Completed)> {
        let mut flow = Flow::new(capability, output_limit, self.scenario.is_webkit());
        while let Some(delivery) = receiver.recv().await {
            self.current().await?;
            let frame = &delivery.frame;
            let (ack, checkpoint, terminal) = flow.apply(self, frame).await?;
            self.journal
                .persist(Entry::Checkpoint {
                    execution_id: self.id.clone(),
                    checkpoint,
                })
                .await
                .map_err(|_| Error::Unknown)?;
            self.current().await?;
            if terminal {
                let joint = None;
                #[cfg(windows)]
                let joint = if let Some(app) = self.service() {
                    Some(app.finish().await?)
                } else {
                    joint
                };
                let result = flow.finish(joint)?;
                self.journal
                    .persist(Entry::Finished {
                        execution_id: self.id.clone(),
                        passed: result.passed,
                        report: result.report.clone(),
                    })
                    .await
                    .map_err(|_| Error::Unknown)?;
                self.current().await?;
                return Ok((result, delivery.terminal(&self.id, ack)));
            }
            if frame.kind == "intent" {
                #[cfg(windows)]
                if let Some(app) = self.service() {
                    app.intent(frame.payload["index"].as_u64().ok_or(Error::Conflict)? as usize);
                }
                self.page.store(true, Ordering::Release);
            }
            delivery.acknowledge(ack);
        }
        Err(Error::Unknown)
    }
}
