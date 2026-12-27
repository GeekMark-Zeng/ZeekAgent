//! Synchronous supervisor for a blocking worker. Never hold a service transaction here.

use std::io::{self, PipeReader, Read};
use std::time::{Duration, Instant};

use super::job::{Process, available};
use super::launch::Monitor;
use crate::{Error, Result, StopToken, Termination};

pub(super) struct Captured {
    pub termination: Termination,
    pub exit_code: u32,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
    pub owned_processes: u32,
    pub launches: Vec<(String, usize, usize)>,
    pub node_launches: Vec<(String, String)>,
}

enum Flow {
    Quiet,
    Receiving,
    Full,
}

fn drain(reader: &mut PipeReader, out: &mut Vec<u8>, remaining: &mut usize) -> io::Result<Flow> {
    let ready = available(reader)?;
    if ready == 0 {
        return Ok(Flow::Quiet);
    }
    if *remaining == 0 {
        return Ok(Flow::Full);
    }
    let mut buf = [0u8; 16384];
    let size = ready.min(*remaining).min(buf.len());
    let bytes = reader.read(&mut buf[..size])?;
    if bytes == 0 {
        return Err(io::Error::from(io::ErrorKind::UnexpectedEof));
    }
    *remaining -= bytes;
    out.extend_from_slice(&buf[..bytes]);
    Ok(Flow::Receiving)
}

fn capture(
    process: &mut Process,
    timeout: Duration,
    mut remaining: usize,
    stop: &StopToken,
    mut monitor: Option<Monitor>,
) -> io::Result<Captured> {
    let started = Instant::now();
    let mut stdout = Vec::new();
    let mut stderr = Vec::new();
    let mut reason = loop {
        if stop.is_cancelled() {
            break Termination::Cancelled;
        }
        if started.elapsed() >= timeout {
            break Termination::Timeout;
        }
        if let Some(active) = &mut monitor {
            active.poll(process, stderr.len(), 0);
        }
        let out = drain(&mut process.stdout, &mut stdout, &mut remaining)?;
        let err = drain(&mut process.stderr, &mut stderr, &mut remaining)?;
        if matches!(out, Flow::Full) || matches!(err, Flow::Full) {
            break Termination::OutputLimit;
        }
        let idle = matches!((out, err), (Flow::Quiet, Flow::Quiet));
        let left = timeout.saturating_sub(started.elapsed()).as_millis();
        let wait_ms = if idle { left.min(10) as u32 } else { 0 };
        let wait_ms = if let Some(active) = &mut monitor {
            if active.poll(process, stderr.len(), wait_ms) {
                0
            } else {
                wait_ms
            }
        } else {
            wait_ms
        };
        if process.exited(wait_ms)? {
            break Termination::Completed;
        }
    };

    // A normal top-level exit does not release descendants or prove they have exited.
    if process.counts()?.0 != 0 {
        process.stop()?;
    }
    let cleanup = Instant::now();
    let total = loop {
        if let Some(active) = &mut monitor {
            active.poll(process, stderr.len(), 0);
        }
        let (active, total) = process.counts()?;
        if active == 0 && process.exited(0)? {
            break total;
        }
        if cleanup.elapsed() >= Duration::from_secs(10) {
            return Err(io::Error::from(io::ErrorKind::TimedOut));
        }
        std::thread::sleep(Duration::from_millis(5));
    };

    loop {
        let out = drain(&mut process.stdout, &mut stdout, &mut remaining)?;
        let err = drain(&mut process.stderr, &mut stderr, &mut remaining)?;
        if matches!(out, Flow::Full) || matches!(err, Flow::Full) {
            if reason == Termination::Completed {
                reason = Termination::OutputLimit;
            }
            break;
        }
        if matches!((out, err), (Flow::Quiet, Flow::Quiet)) {
            break;
        }
    }
    let exit_code = process.exit_code()?;
    let launches = monitor
        .filter(|_| reason == Termination::Completed && exit_code == 0)
        .map(Monitor::finish)
        .unwrap_or_default();
    Ok(Captured {
        termination: reason,
        exit_code,
        stdout,
        stderr,
        owned_processes: total,
        launches: launches.intervals,
        node_launches: launches.node,
    })
}

/// Only a failure before this function is known not to have started user code.
pub(super) fn resume(
    mut process: Process,
    timeout: Duration,
    output_limit: usize,
    stop: &StopToken,
    monitor: Option<Monitor>,
) -> Result<Captured> {
    process
        .resume()
        .and_then(|()| capture(&mut process, timeout, output_limit, stop, monitor))
        .map_err(|_| Error::Unknown(process.identity.clone()))
}
