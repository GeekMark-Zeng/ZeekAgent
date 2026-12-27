//! Bidirectional protocols in the same pinned process container as one-shot commands.
//! A grant for a command cannot be used to create a persistent pipe.
use super::{CommandRequest, LaunchRecord, Pins, PreparedCommand, Workspace, job, policy};
use crate::{Access, Error, Result};
use sha2::{Digest, Sha256};
use std::{
    io::{self, Read, Write},
    sync::mpsc::{SyncSender, sync_channel},
    thread,
    time::Instant,
};
use zeekagent_security::{Authority, AuthorizedAction, Denial, Effect, ProposedAction};

pub struct PreparedStdio(pub(super) PreparedCommand);

impl Workspace {
    pub fn prepare_mcp(
        &self,
        request: CommandRequest,
        configuration: [u8; 32],
    ) -> Result<PreparedStdio> {
        let read_only = request.access == Access::ReadOnly;
        let mut work = self.prepare(request)?;
        let mut digest = Sha256::new();
        digest.update(b"mcp-connection-v1\0");
        digest.update(work.proposed.fingerprint);
        digest.update(configuration);
        work.proposed.tool = "mcp_connection".into();
        work.proposed.effect = Effect::Mcp {
            read_only,
            target_authorized: false,
        };
        work.proposed.high_risk = true;
        work.proposed.fingerprint = digest.finalize().into();
        Ok(PreparedStdio(work))
    }
}

impl PreparedStdio {
    pub fn action(&self) -> &ProposedAction {
        self.0.action()
    }

    /// As for a batch command, register the actual suspended process first.
    pub fn open(
        self,
        grant: AuthorizedAction,
        register: impl FnOnce(&LaunchRecord) -> io::Result<()>,
        live: impl FnOnce() -> io::Result<Authority>,
    ) -> Result<StdioSession> {
        self.launch(&grant, register, live)
    }

    pub(super) fn launch(
        self,
        grant: &AuthorizedAction,
        register: impl FnOnce(&LaunchRecord) -> io::Result<()>,
        live: impl FnOnce() -> io::Result<Authority>,
    ) -> Result<StdioSession> {
        let work = self.0;
        grant.check_proposal(&work.proposed)?;
        if let Some(snapshot) = &work.snapshot {
            snapshot.check_owner(grant.binding(), &work.proposed.tool)?;
        }
        let mut pins = Pins::default();
        let image = work.workspace.image(&work.request, &work.source)?;
        if work
            .workspace
            .capture_command(&work.request, image, false, &mut pins)?
            != work.scope
        {
            return Err(Error::Denied(Denial::Changed));
        }
        let backend = &work.workspace.backend;
        let policy =
            policy::PolicyFile::create(backend, image, &work.scope, &work.request, &work.line)?;
        let mut process = policy::launch_piped(backend, &policy.filename, true)?;
        let bound = grant.binding();
        let record = LaunchRecord {
            workspace_id: bound.workspace_id.clone(),
            session_id: bound.session_id.clone(),
            run_id: bound.run_id.clone(),
            operation_id: bound.operation_id.clone(),
            database_generation: bound.database_generation,
            run_generation: bound.run_generation,
            permission_revision: bound.permission_revision,
            action_fingerprint: work.proposed.fingerprint,
            input_digest: work.snapshot.as_ref().map(|s| s.digest().to_owned()),
            process: process.identity.clone(),
        };
        register(&record)?;
        if let Some(snapshot) = &work.snapshot {
            snapshot.verify(&crate::StopToken::default())?;
        }
        let mut input = process.stdin.take().ok_or(Error::Unsupported)?;
        let (tx, rx) = sync_channel::<Vec<u8>>(1);
        let writer = thread::Builder::new()
            .name("isolated-input".into())
            .spawn(move || {
                // A stalled peer is terminated by the job owner. No service
                // transaction or async executor waits in a blocking pipe write.
                while let Ok(frame) = rx.recv() {
                    if input.write_all(&frame).and_then(|_| input.flush()).is_err() {
                        break;
                    }
                }
            })?;
        grant.verify(&live()?, &work.proposed)?;
        process
            .resume()
            .map_err(|_| Error::Unknown(record.process))?;
        Ok(StdioSession {
            process,
            _policy: policy,
            _pins: pins,
            _workspace: work.workspace,
            _snapshot: work.snapshot,
            input: Some(tx),
            writer: Some(writer),
            deadline: Instant::now() + work.request.timeout,
            limit: work.request.output_limit,
            stderr_left: work.request.output_limit,
            bytes: vec![],
            scanned: 0,
        })
    }
}

pub struct StdioSession {
    process: job::Process,
    _policy: policy::PolicyFile,
    _pins: Pins,
    _workspace: Workspace,
    _snapshot: Option<crate::FrozenInputs>,
    input: Option<SyncSender<Vec<u8>>>,
    writer: Option<thread::JoinHandle<()>>,
    deadline: Instant,
    limit: usize,
    stderr_left: usize,
    bytes: Vec<u8>,
    scanned: usize,
}

impl StdioSession {
    pub fn terminate(&mut self) -> Result<()> {
        self.input.take();
        if self.process.counts()?.0 > 0 {
            self.process.stop()?;
        }
        Ok(())
    }
    pub fn stopped(&self) -> Result<bool> {
        Ok(self.process.counts()?.0 == 0)
    }

    pub fn send(&mut self, mut frame: Vec<u8>) -> Result<()> {
        if frame.is_empty()
            || frame.len() > self.limit
            || frame.contains(&b'\n')
            || frame.contains(&b'\r')
        {
            return Err(Error::Invalid("Expected a single bounded protocol frame."));
        }
        if Instant::now() >= self.deadline || self.process.exited(0)? {
            return Err(Error::Cancelled);
        }
        frame.push(b'\n');
        self.input
            .as_ref()
            .ok_or(Error::Cancelled)?
            .try_send(frame)
            .map_err(|_| Error::Cancelled)
    }
    /// At most one pipe chunk is read per poll. The caller controls its
    /// deadline and can cancel without joining a blocked read.
    pub fn poll(&mut self) -> Result<Option<Vec<u8>>> {
        if Instant::now() >= self.deadline {
            return Err(Error::Cancelled);
        }
        let mut buf = [0u8; 16384];
        let errors = job::available(&self.process.stderr)?.min(buf.len());
        if errors > self.stderr_left {
            return Err(Error::FileLimit);
        }
        if errors > 0 {
            self.stderr_left -= self.process.stderr.read(&mut buf[..errors])?;
        }
        let size = if self.bytes[self.scanned..].contains(&b'\n') {
            0
        } else {
            job::available(&self.process.stdout)?.min(buf.len())
        };
        if size > 0 {
            let used = self.process.stdout.read(&mut buf[..size])?;
            if used == 0 {
                return Err(Error::Cancelled);
            }
            self.bytes.extend_from_slice(&buf[..used]);
        }
        if let Some(idx) = self.bytes[self.scanned..].iter().position(|b| *b == b'\n') {
            let end = idx + self.scanned;
            if end > self.limit {
                return Err(Error::FileLimit);
            }
            let mut frame = self.bytes.drain(..=end).collect::<Vec<_>>();
            frame.pop();
            if frame.last() == Some(&b'\r') {
                frame.pop();
            }
            self.scanned = 0;
            return Ok(Some(frame));
        }
        self.scanned = self.bytes.len();
        if self.scanned > self.limit {
            return Err(Error::FileLimit);
        }
        if size == 0 && self.process.exited(0)? {
            return Err(Error::Cancelled);
        }
        Ok(None)
    }
}

impl Drop for StdioSession {
    fn drop(&mut self) {
        self.input.take();
        let _ = self.process.stop();
        if let Some(writer) = self.writer.take()
            && writer.is_finished()
        {
            let _ = writer.join();
        }
    }
}
