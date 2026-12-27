//! Intersect inherited file scopes. Logical paths are distinct from OS paths. Adapters
//! still have to verify every directory, target identity and expected content digest.

use serde::Serialize;
use std::collections::BTreeSet;

use crate::Denial;

#[derive(Clone, Copy, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FileEffect {
    Create,
    Write,
    Delete,
}

#[derive(Clone, Eq, Ord, PartialEq, PartialOrd, Serialize)]
pub struct PathTarget {
    path: String,
    subtree: bool,
}

fn below(path: &str, ancestor: &str) -> bool {
    path.strip_prefix(ancestor)
        .is_some_and(|suffix| suffix.starts_with('/'))
}

fn validate(path: &str) -> Result<(), Denial> {
    if path.chars().count() > 4096
        || path.contains(['\\', '\0', ':', '*', '?'])
        || path.split('/').any(|part| {
            part.is_empty()
                || part.ends_with([' ', '.'])
                || part.eq_ignore_ascii_case(".git")
                || part.eq_ignore_ascii_case(".zeek")
        })
    {
        return Err(Denial::MissingTarget);
    }
    Ok(())
}

impl PathTarget {
    pub fn path(&self) -> &str {
        &self.path
    }

    pub fn is_subtree(&self) -> bool {
        self.subtree
    }

    pub fn file(path: &str) -> Result<Self, Denial> {
        validate(path)?;
        if path.contains(['[', ']']) {
            return Err(Denial::MissingTarget);
        }
        Ok(Self {
            path: path.to_owned(),
            subtree: false,
        })
    }

    pub fn subtree(path: &str) -> Result<Self, Denial> {
        Ok(Self {
            subtree: true,
            ..Self::file(path)?
        })
    }

    fn matches(&self, path: &str) -> bool {
        path == self.path || (self.subtree && below(path, &self.path))
    }
}

#[derive(Clone, Eq, PartialEq, Serialize)]
pub struct WriteAllowance {
    pub target: PathTarget,
    pub operations: Vec<FileEffect>,
}

#[derive(Clone, Eq, PartialEq, Serialize)]
struct WriteBoundary {
    allowed: Vec<WriteAllowance>,
    denied: Vec<String>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    workspace_operations: Vec<FileEffect>,
}

/// Empty layers represent no task-specific constraints. An explicitly empty
/// allowlist is a real layer and denies all corresponding operations.
#[derive(Clone, Default, Eq, PartialEq, Serialize)]
pub struct FileScope {
    reads: Option<BTreeSet<PathTarget>>,
    writes: Vec<WriteBoundary>,
    #[serde(default, skip_serializing_if = "BTreeSet::is_empty")]
    reserved: BTreeSet<String>,
}

impl FileScope {
    /// Only absence of a read boundary admits a full-tree capture. An empty
    /// selector set still means the actor cannot read any project file.
    pub fn unrestricted_reads(&self) -> bool {
        self.reads.is_none()
    }

    /// Reserve child-owned leaves without granting access to any new path.
    /// Removing such a reservation requires rebuilding the parent authority.
    pub fn deny_writes(mut self, owned: Vec<PathTarget>) -> Self {
        self.reserved
            .extend(owned.into_iter().map(|p| p.path.to_lowercase()));
        self
    }

    pub fn allows_input(&self, desired: &PathTarget) -> bool {
        self.reads.as_ref().is_none_or(|layer| {
            layer
                .iter()
                .any(|rule| rule.matches(&desired.path) && (!desired.subtree || rule.subtree))
        })
    }

    pub fn restrict_read(mut self, targets: Vec<PathTarget>) -> Self {
        // Intersect exact leaves before exposing ancestor directories. Two disjoint grants
        // below the same parent must not reveal that parent by accident.
        self.reads = Some(match self.reads.take() {
            None => targets.into_iter().collect(),
            Some(previous) => {
                let mut effective = BTreeSet::new();
                for new in targets {
                    for old in &previous {
                        if old == &new || (old.subtree && old.matches(&new.path)) {
                            effective.insert(new.clone());
                        } else if new.subtree && new.matches(&old.path) {
                            effective.insert(old.clone());
                        }
                    }
                }
                effective
            }
        });
        self
    }

    pub fn restrict_write(mut self, allowed: Vec<WriteAllowance>, denied: Vec<PathTarget>) -> Self {
        self.writes.push(WriteBoundary {
            allowed,
            denied: denied
                .into_iter()
                .map(|target| target.path.to_lowercase())
                .collect(),
            workspace_operations: Vec::new(),
        });
        self
    }

    /// Constrain the operations on already admitted descendants. The workspace
    /// itself never becomes a writable path or a transferable path target.
    pub fn restrict_workspace_operations(
        mut self,
        operations: Vec<FileEffect>,
        denied: Vec<PathTarget>,
    ) -> Self {
        self.writes.push(WriteBoundary {
            allowed: Vec::new(),
            denied: denied
                .into_iter()
                .map(|target| target.path.to_lowercase())
                .collect(),
            workspace_operations: operations,
        });
        self
    }

    pub fn readable(&self, path: &str) -> bool {
        validate(path).is_ok()
            && self
                .reads
                .as_ref()
                .is_none_or(|layer| layer.iter().any(|t| t.matches(path)))
    }

    /// Allow navigation to an admitted file without revealing other entries in its ancestors.
    pub fn visible_directory(&self, path: &str) -> bool {
        if path == "." {
            return true;
        }
        validate(path).is_ok()
            && self.reads.as_ref().is_none_or(|layer| {
                layer
                    .iter()
                    .any(|t| (t.subtree && t.matches(path)) || below(&t.path, path))
            })
    }

    pub fn writable(&self, path: &str, effect: FileEffect, recursive: bool) -> bool {
        if validate(path).is_err() || (!self.writes.is_empty() && path.contains(['[', ']'])) {
            return false;
        }
        let folded = path.to_lowercase();
        if self
            .reserved
            .iter()
            .any(|other| *other == folded || below(&folded, other) || below(other, &folded))
        {
            return false;
        }
        self.writes.iter().all(|layer| {
            if layer.denied.iter().any(|deny| {
                &folded == deny || below(&folded, deny) || (recursive && below(deny, &folded))
            }) {
                return false;
            }
            layer.workspace_operations.contains(&effect)
                || layer.allowed.iter().any(|rule| {
                    rule.operations.contains(&effect)
                        && rule.target.matches(path)
                        && (!rule.target.subtree || path != rule.target.path || recursive)
                        && (!recursive || rule.target.subtree)
                })
        })
    }
}
