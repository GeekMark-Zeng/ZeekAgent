//! The default Node test isolation model creates one process per test file.
//! Identify that file and only its direct children. A printed command line,
//! nested helper process or relative path cannot nominate a product script.
use super::{Child, absolute};
use std::{collections::BTreeMap, path::Path};

#[derive(Default)]
pub(super) struct Suites {
    cwd: std::path::PathBuf,
    startup: Option<String>,
    workers: BTreeMap<u32, Worker>,
    pending: BTreeMap<u32, (u32, String)>,
    completed: Vec<(String, String)>,
    lifetimes: BTreeMap<u32, Lifetime>,
    uncertain: bool,
}

struct Worker {
    path: String,
    launches: Vec<String>,
}

struct Lifetime {
    created: u64,
    exited: bool,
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
        // Windows can recycle a PID within one long suite. Match distinct
        // lifetimes only after a job exit and a strictly later OS birth time.
        if child.created == 0
            || self
                .lifetimes
                .get(&pid)
                .is_some_and(|prior| !prior.exited || child.created <= prior.created)
        {
            self.uncertain = true;
            return;
        }
        self.lifetimes.insert(
            pid,
            Lifetime {
                created: child.created,
                exited: false,
            },
        );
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
            if self.lifetimes[&child.parent].created > child.created {
                self.uncertain = true;
                return;
            }
            self.pending.insert(pid, (child.parent, target));
        }
    }

    pub fn exit(&mut self, pid: u32) {
        if let Some(lifetime) = self.lifetimes.get_mut(&pid) {
            self.uncertain |= lifetime.exited;
            lifetime.exited = true;
        }
        if let Some((owner, entry)) = self.pending.remove(&pid) {
            if let Some(worker) = self.workers.get_mut(&owner) {
                worker.launches.push(entry);
            } else {
                self.uncertain = true;
            }
        }
        if let Some(worker) = self.workers.remove(&pid) {
            // A surviving child must never be credited to a later worker.
            if self.pending.values().any(|(owner, _)| *owner == pid) {
                self.uncertain = true;
                return;
            }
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

#[cfg(test)]
mod tests {
    use super::*;

    fn start(suites: &mut Suites, parent: u32, pid: u32, created: u64, path: &str) {
        let root = Path::new(r"C:\project");
        suites.start(
            root,
            1,
            pid,
            Child {
                parent,
                created,
                arguments: vec![root.join(path).to_str().unwrap().into()],
            },
        );
    }

    fn runner() -> Suites {
        let mut suites = Suites::new(Path::new(r"C:\project"), None);
        start(&mut suites, 1, 2, 100, "test.mjs");
        start(&mut suites, 2, 3, 101, "entry.mjs");
        suites
    }

    #[test]
    fn completed_children_can_have_recycled_ids_and_distinct_creation_times() {
        let mut suites = runner();
        suites.exit(3);
        start(&mut suites, 2, 3, 102, "entry.mjs");
        suites.exit(3);
        suites.exit(2);
        assert_eq!(
            suites.finish(),
            vec![("test.mjs".into(), "entry.mjs".into()); 2]
        );
    }

    #[test]
    fn recycled_ids_need_a_prior_exit_and_strictly_newer_identity() {
        for (exited, created) in [(false, 102), (true, 101), (true, 100), (true, 0)] {
            let mut suites = runner();
            if exited {
                suites.exit(3);
            }
            start(&mut suites, 2, 3, created, "entry.mjs");
            suites.exit(3);
            suites.exit(2);
            assert!(suites.finish().is_empty());
        }
    }

    #[test]
    fn a_recycled_worker_cannot_inherit_its_predecessors_unfinished_child() {
        let mut suites = runner();
        suites.exit(2);
        start(&mut suites, 1, 2, 102, "other.mjs");
        suites.exit(3);
        suites.exit(2);
        assert!(suites.finish().is_empty());
    }

    #[test]
    fn an_extra_exit_makes_child_identity_uncertain() {
        let mut suites = runner();
        suites.exit(3);
        suites.exit(3);
        suites.exit(2);
        assert!(suites.finish().is_empty());
    }

    #[test]
    fn a_child_older_than_its_claimed_worker_cannot_be_bound() {
        let mut suites = runner();
        suites.exit(3);
        start(&mut suites, 2, 4, 99, "entry.mjs");
        suites.exit(4);
        suites.exit(2);
        assert!(suites.finish().is_empty());
    }
}
