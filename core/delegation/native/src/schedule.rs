//! A blocked task never occupies an executor. Ready work is dependency-aware;
//! bounded overtaking still serves an older independent task.
use crate::{Error, Result};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Queued,
    Running,
    Blocked,
    Succeeded,
    Accepted,
    Failed,
    Cancelling,
    Cancelled,
    Unknown,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Transition {
    Claim,
    Succeed,
    Block,
    Fail,
    Cancel,
    StopConfirmed,
    Interrupted,
    ReconcileStopped,
    Accept,
    Takeover,
    Resume,
    DependencyChanged,
}

impl Status {
    pub fn next(self, action: Transition) -> Result<Self> {
        use Status::*;
        use Transition::*;
        match (self, action) {
            (Queued, Claim) => Ok(Running),
            (Running, Succeed) => Ok(Succeeded),
            (Running, Fail) => Ok(Failed),
            (Running | Queued, Block) => Ok(Blocked),
            (Queued | Blocked | Failed | Succeeded | Cancelled, Cancel) => Ok(Cancelled),
            (Running | Cancelling, Cancel) => Ok(Cancelling),
            (Cancelling, StopConfirmed) => Ok(Cancelled),
            (Running | Cancelling, Interrupted) => Ok(Unknown),
            (Unknown, ReconcileStopped) => Ok(Blocked),
            (Succeeded, Accept) => Ok(Accepted),
            (Accepted | Succeeded | Blocked | Failed | Cancelled, Takeover) => Ok(Cancelled),
            (Accepted | Succeeded | Blocked | Failed | Cancelled, Resume) => Ok(Queued),
            (Accepted | Succeeded | Queued | Blocked, DependencyChanged) => Ok(Blocked),
            (Running | Cancelling, DependencyChanged) => Ok(Cancelling),
            (Unknown, _) => Err(Error::Unknown),
            _ => Err(Error::State),
        }
    }
    pub fn active(self) -> bool {
        matches!(self, Self::Running | Self::Cancelling | Self::Unknown)
    }
    pub fn can_receive(self) -> bool {
        matches!(self, Self::Queued | Self::Running | Self::Blocked)
    }
}

pub fn intersects(left: &str, right: &str) -> bool {
    let a = left.to_lowercase();
    let b = right.to_lowercase();
    a == b
        || a.strip_prefix(&b).is_some_and(|v| v.starts_with('/'))
        || b.strip_prefix(&a).is_some_and(|v| v.starts_with('/'))
}

pub struct Pending<'a> {
    pub id: &'a str,
    pub status: Status,
    pub dependencies: &'a [String],
    pub writable_paths: &'a [String],
    pub deferrals: u32,
    pub allowed: bool,
}

fn graph(tasks: &[Pending<'_>]) -> Result<Vec<Vec<usize>>> {
    if tasks.len() > 4096 {
        return Err(Error::Limit);
    }
    let positions = tasks
        .iter()
        .enumerate()
        .map(|(i, t)| (t.id, i))
        .collect::<BTreeMap<_, _>>();
    if positions.len() != tasks.len() {
        return Err(Error::Identity);
    }
    tasks
        .iter()
        .map(|task| {
            let mut parents = BTreeSet::new();
            for dependency in task.dependencies {
                let pos = positions
                    .get(dependency.as_str())
                    .ok_or(Error::Dependency)?;
                if task.id == dependency || !parents.insert(*pos) {
                    return Err(Error::Dependency);
                }
            }
            Ok(parents.into_iter().collect())
        })
        .collect()
}

pub fn provenance<'a>(tasks: &'a [Pending<'a>], root: &str) -> Result<BTreeSet<&'a str>> {
    let edges = graph(tasks)?;
    let origin = tasks
        .iter()
        .position(|t| t.id == root)
        .ok_or(Error::Identity)?;
    let mut children = vec![Vec::new(); tasks.len()];
    for (child, parents) in edges.iter().enumerate() {
        for &parent in parents {
            children[parent].push(child);
        }
    }
    let mut impacted = BTreeSet::new();
    let mut pending = VecDeque::from([origin]);
    while let Some(pos) = pending.pop_front() {
        for &child in &children[pos] {
            if child == origin {
                return Err(Error::Dependency);
            }
            if impacted.insert(tasks[child].id) {
                pending.push_back(child)
            }
        }
    }
    Ok(impacted)
}

/// The returned indices are in claim order. The writer increments deferrals
/// only for other currently-ready assignments on a successful admission.
pub fn choose(tasks: &[Pending<'_>]) -> Result<Vec<usize>> {
    let edges = graph(tasks)?;
    let n = tasks.len();
    let mut remaining = vec![0usize; n];
    for parents in &edges {
        for &parent in parents {
            remaining[parent] += 1;
        }
    }
    let mut leaves = (0..n)
        .filter(|&i| remaining[i] == 0)
        .collect::<VecDeque<_>>();
    let mut depth = vec![0usize; n];
    let mut reach = vec![vec![0u64; n.div_ceil(64)]; n];
    let mut visited = 0;
    while let Some(child) = leaves.pop_front() {
        visited += 1;
        for &parent in &edges[child] {
            remaining[parent] -= 1;
            if remaining[parent] == 0 {
                leaves.push_back(parent)
            }
            if matches!(tasks[child].status, Status::Accepted | Status::Cancelled) {
                continue;
            }
            depth[parent] = depth[parent].max(1 + depth[child]);
            reach[parent][child / 64] |= 1u64 << (child % 64);
            for index in 0..reach[child].len() {
                reach[parent][index] |= reach[child][index];
            }
        }
    }
    if visited != n {
        return Err(Error::Dependency);
    }
    let busy = tasks
        .iter()
        .filter(|t| t.status.active())
        .flat_map(|t| t.writable_paths)
        .collect::<Vec<_>>();
    let mut ready = (0..n)
        .filter(|&i| {
            let task = &tasks[i];
            task.allowed
                && task.status == Status::Queued
                && edges[i]
                    .iter()
                    .all(|&p| tasks[p].status == Status::Accepted)
                && !task
                    .writable_paths
                    .iter()
                    .any(|path| busy.iter().any(|other| intersects(path, other)))
        })
        .collect::<Vec<_>>();
    ready.sort_by_cached_key(|&i| {
        let due = tasks[i].deferrals >= 3;
        let descendants = reach[i].iter().map(|v| v.count_ones()).sum::<u32>();
        std::cmp::Reverse((
            due,
            if due { 0 } else { depth[i] },
            if due { 0 } else { descendants },
        ))
    });
    Ok(ready)
}
