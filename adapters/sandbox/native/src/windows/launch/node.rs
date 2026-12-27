//! The default Node test isolation model creates one process per test file.
//! Identify that file and only its direct children. A printed command line,
//! nested helper process or relative path cannot nominate a product script.
use super::{Child, absolute};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};

#[derive(Default)]
pub(super) struct Suites {
    cwd: std::path::PathBuf,
    startup: Option<String>,
    workers: BTreeMap<u32, Worker>,
    pending: BTreeMap<u32, (u32, String)>,
    completed: Vec<(String, String)>,
    seen: BTreeSet<u32>,
    uncertain: bool,
}

struct Worker {
    path: String,
    launches: Vec<String>,
}

fn script(root: &Path, value: &str) -> Option<String> {
    if value.len() > 4096 {
        return None;
    }
    let path = absolute(Path::new(value)).ok()?;
    let relative = path.strip_prefix(root).ok()?;
    if !matches!(relative.extension()?.to_str()?, "mjs" | "cjs" | "js") {
        return None;
    }
    Some(relative.to_str()?.replace('\\', "/"))
}

impl Suites {
    pub fn new(cwd: &Path, startup: Option<String>) -> Self {
        Self {
            cwd: cwd.to_owned(),
            startup,
            ..Self::default()
        }
    }
    pub fn start(&mut self, root: &Path, runner: u32, pid: u32, child: Child) {
        if child.created == 0 || !self.seen.insert(pid) {
            self.uncertain = true;
            return;
        }
        if child.parent == runner {
            let Some((key, flags)) = child.arguments.split_last() else {
                return;
            };
            // Some Node versions prepend their resolved runtime settings.
            // Options are inherited from the already bound --test invocation.
            if !flags.iter().all(|f| {
                Some(f) == self.startup.as_ref()
                    || f.starts_with("--")
                        && !matches!(
                            f.split('=').next(),
                            Some(
                                "--eval"
                                    | "--print"
                                    | "--import"
                                    | "--require"
                                    | "--input-type"
                                    | "--experimental-loader"
                            )
                        )
            }) {
                return;
            }
            let local = self.cwd.join(key);
            if let Some(path) = local.to_str().and_then(|s| script(root, s)) {
                self.workers.insert(
                    pid,
                    Worker {
                        path,
                        launches: Vec::new(),
                    },
                );
            }
        } else if self.workers.contains_key(&child.parent)
            && let Some(target) = child.arguments.first().and_then(|arg| script(root, arg))
        {
            self.pending.insert(pid, (child.parent, target));
        }
    }

    pub fn exit(&mut self, pid: u32) {
        if let Some((owner, entry)) = self.pending.remove(&pid) {
            if let Some(worker) = self.workers.get_mut(&owner) {
                worker.launches.push(entry);
            } else {
                self.uncertain = true;
            }
        }
        if let Some(worker) = self.workers.remove(&pid) {
            self.completed.extend(
                worker
                    .launches
                    .into_iter()
                    .map(|target| (worker.path.clone(), target)),
            );
        }
    }

    pub fn finish(self) -> Vec<(String, String)> {
        if self.uncertain || !self.workers.is_empty() || !self.pending.is_empty() {
            Vec::new()
        } else {
            self.completed
        }
    }
}
