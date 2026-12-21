//! Restriction proposals only tighten authority. Releasing a stored layer
//! requires a fresh verbatim user instruction and the current revision.
use crate::{Error, Result, nonempty};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_security::{FileEffect, FileScope, PathTarget, WriteAllowance};

#[derive(Debug, Clone, Copy, Eq, PartialEq, PartialOrd, Ord, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TargetKind {
    File,
    Subtree,
}

#[derive(Debug, Clone, Eq, PartialEq, PartialOrd, Ord, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Target {
    pub kind: TargetKind,
    pub path: String,
}

pub fn leaf(path: &str) -> Result<PathTarget> {
    let target = PathTarget::file(path).map_err(|_| Error::Path)?;
    if path.chars().any(|c| c.is_control())
        || path.contains(['"', '<', '>', '|'])
        || path.split('/').any(|part| {
            let lower = part.to_lowercase();
            let stem = lower.split('.').next().unwrap_or_default().trim_end();
            matches!(
                lower.as_str(),
                ".zeek" | ".aws" | ".ssh" | ".gnupg" | ".azure" | ".env"
            ) || matches!(stem, "nul" | "con" | "aux" | "prn" | "conout$" | "conin$")
                || (["lpt", "com"].into_iter().any(|prefix| {
                    stem.strip_prefix(prefix)
                        .is_some_and(|s| s.len() == 1 && s.as_bytes()[0].is_ascii_digit())
                }))
        })
    {
        return Err(Error::Path);
    }
    Ok(target)
}

impl Target {
    pub fn admitted(&self) -> Result<PathTarget> {
        let file = leaf(&self.path)?;
        match self.kind {
            TargetKind::File => Ok(file),
            TargetKind::Subtree => PathTarget::subtree(&self.path).map_err(|_| Error::Path),
        }
    }

    pub fn matches(&self, path: &str) -> bool {
        self.path == path
            || self.kind == TargetKind::Subtree
                && path
                    .strip_prefix(&self.path)
                    .is_some_and(|s| s.starts_with('/'))
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq, PartialOrd, Ord)]
#[serde(rename_all = "snake_case")]
pub enum Change {
    Create,
    Write,
    Delete,
}

impl From<Change> for FileEffect {
    fn from(c: Change) -> Self {
        match c {
            Change::Create => Self::Create,
            Change::Write => Self::Write,
            Change::Delete => Self::Delete,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Allow {
    pub kind: TargetKind,
    pub path: String,
    pub operations: Vec<Change>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct WriteScope {
    pub allow: Vec<Allow>,
    pub deny: Vec<Target>,
}

impl WriteScope {
    pub fn restrict(&self, scope: FileScope) -> Result<FileScope> {
        if self.allow.len() > 256 || self.deny.len() > 256 {
            return Err(Error::Path);
        }
        let mut allowed = Vec::new();
        for rule in &self.allow {
            if rule.operations.is_empty()
                || rule.operations.len() > 3
                || rule.operations.iter().collect::<BTreeSet<_>>().len() != rule.operations.len()
            {
                return Err(Error::Path);
            }
            let target = Target {
                path: rule.path.clone(),
                kind: rule.kind,
            }
            .admitted()?;
            allowed.push(WriteAllowance {
                target,
                operations: rule.operations.iter().copied().map(Into::into).collect(),
            });
        }
        let deny = self
            .deny
            .iter()
            .map(Target::admitted)
            .collect::<Result<Vec<_>>>()?;
        Ok(scope.restrict_write(allowed, deny))
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Restriction {
    pub id: u64,
    pub source_ids: Vec<String>,
    pub evidence: String,
    pub write_scope: WriteScope,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum SourceKind {
    Turn,
    Input,
    UserExcerpt,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Source {
    pub kind: SourceKind,
    pub id: String,
    pub run_id: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Constraints {
    pub scope_id: String,
    #[serde(default)]
    pub revision: u64,
    #[serde(default)]
    pub sequence: u64,
    #[serde(default)]
    pub processed: u64,
    #[serde(default)]
    pub inputs: Vec<Source>,
    #[serde(default)]
    pub restrictions: Vec<Restriction>,
    #[serde(default)]
    pub question: String,
    #[serde(default)]
    pub question_sequence: u64,
    #[serde(default)]
    pub question_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub steering: Option<Value>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub steering_tasks: BTreeMap<String, u64>,
    #[serde(default)]
    pub acceptance_revision: u64,
}

impl Constraints {
    pub fn new(id: &str) -> Result<Self> {
        if !nonempty(id, 256) {
            return Err(Error::Identity);
        }
        Ok(Self {
            scope_id: id.into(),
            revision: 0,
            sequence: 0,
            processed: 0,
            inputs: vec![],
            restrictions: vec![],
            question: String::new(),
            question_sequence: 0,
            question_id: String::new(),
            steering: None,
            steering_tasks: BTreeMap::new(),
            acceptance_revision: 0,
        })
    }

    pub fn pending(&self) -> bool {
        self.processed != self.sequence || !self.question.is_empty()
    }

    pub fn validate(&self) -> Result<()> {
        let mut keys = BTreeSet::new();
        if !nonempty(&self.scope_id, 256)
            || self.processed > self.sequence
            || self.question_sequence > self.sequence
            || self
                .inputs
                .iter()
                .any(|s| !nonempty(&s.id, 256) || !nonempty(&s.run_id, 256))
            || self.restrictions.iter().any(|r| {
                r.id == 0
                    || !keys.insert(r.id)
                    || r.source_ids.is_empty()
                    || !nonempty(&r.evidence, 4096)
                    || r.write_scope.restrict(FileScope::default()).is_err()
            })
        {
            return Err(Error::Contract);
        }
        Ok(())
    }

    pub fn restrict(&self, mut inherited: FileScope) -> Result<FileScope> {
        self.validate()?;
        if self.pending() {
            return Ok(inherited.restrict_write(Vec::new(), Vec::new()));
        }
        for layer in &self.restrictions {
            inherited = layer.write_scope.restrict(inherited)?;
        }
        Ok(inherited)
    }

    pub fn append(&mut self, input: Source) -> Result<()> {
        self.validate()?;
        if self.inputs.iter().any(|v| v.id == input.id)
            || !nonempty(&input.id, 256)
            || !nonempty(&input.run_id, 256)
        {
            return Err(Error::Identity);
        }
        let next = self.sequence.checked_add(1).ok_or(Error::Limit)?;
        self.revision = self.revision.checked_add(1).ok_or(Error::Limit)?;
        self.sequence = next;
        self.inputs.push(input);
        Ok(())
    }

    pub fn apply(
        &self,
        revision: u64,
        sources: &BTreeMap<String, String>,
        decision: ScopeDecision,
    ) -> Result<Self> {
        self.validate()?;
        if self.revision != revision
            || self.processed == self.sequence
            || (!self.question.is_empty() && self.question_sequence == self.sequence)
        {
            return Err(Error::Stale);
        }
        let mut next = self.clone();
        let pending = self.sequence - self.processed;
        let start = self
            .inputs
            .len()
            .checked_sub(pending.try_into().map_err(|_| Error::Limit)?)
            .ok_or(Error::Stale)?;
        let changing = matches!(
            decision.action,
            ScopeAction::Restrict | ScopeAction::Release
        );
        let evidence = decision.evidence.trim();
        let ids = self.inputs[start..]
            .iter()
            .filter_map(|s| {
                sources
                    .get(&s.id)
                    .is_some_and(|value| value.contains(evidence))
                    .then_some(s.id.clone())
            })
            .collect::<Vec<_>>();
        if changing && (!nonempty(evidence, 4096) || ids.is_empty())
            || !changing && decision.write_scope.is_some()
            || decision.action != ScopeAction::Release && !decision.release_ids.is_empty()
        {
            return Err(Error::Contract);
        }
        let unresolved = self.question_sequence > self.processed && !self.question.is_empty();
        next.question.clear();
        next.question_id.clear();
        if decision.action == ScopeAction::Release {
            let released = decision
                .release_ids
                .iter()
                .copied()
                .collect::<BTreeSet<_>>();
            if (released.is_empty() && !unresolved)
                || released.len() > 256
                || released.len() != decision.release_ids.len()
                || !released
                    .iter()
                    .all(|id| self.restrictions.iter().any(|r| r.id == *id))
            {
                return Err(Error::Stale);
            }
            next.restrictions.retain(|r| !released.contains(&r.id));
        }
        if decision.action == ScopeAction::Keep && unresolved {
            next.question = self.question.clone();
            next.question_sequence = self.sequence;
        } else if decision.action == ScopeAction::Clarify {
            if !nonempty(&decision.question, 4000) {
                return Err(Error::Contract);
            }
            next.question = decision.question;
            next.question_sequence = self.sequence;
        }
        if let Some(write_scope) = decision.write_scope {
            write_scope.restrict(FileScope::default())?;
            next.restrictions.push(Restriction {
                id: next.revision.checked_add(1).ok_or(Error::Limit)?,
                source_ids: ids,
                evidence: evidence.into(),
                write_scope,
            });
        } else if decision.action == ScopeAction::Restrict {
            return Err(Error::Contract);
        }
        if next.question.is_empty() {
            next.processed = self.sequence;
        }
        next.revision = next.revision.checked_add(1).ok_or(Error::Limit)?;
        next.validate()?;
        Ok(next)
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum ScopeAction {
    Keep,
    Restrict,
    Release,
    Clarify,
}
#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ScopeDecision {
    pub action: ScopeAction,
    pub evidence: String,
    pub write_scope: Option<WriteScope>,
    pub release_ids: Vec<u64>,
    pub question: String,
}
