//! Restriction proposals only tighten authority. Releasing a stored layer
//! requires a fresh verbatim user instruction and the current revision.
use crate::{Error, Result, nonempty};
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;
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

// A workspace-wide selector is deliberately less expressive than a path.
// Recognize only an explicit, leading workspace instruction. Other text,
// competing path limits and ambiguous excerpts stay on the clarification path.
fn workspace_directive(text: &str, quote: &str, rule: &Allow, deny: &[Target]) -> bool {
    static DIRECTIVE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^(?:please\s+)?(?<directive>(?:(?<verb>work|run|execute|create|write|edit|delete)\s+)?",
            r"only\s+(?:in|within|inside)\s+(?:this|the (?:current|assigned)) workspace|",
            r"(?:\u8bf7)?(?:\u4ec5|\u53ea)(?:\u5728|\u9650)(?:\u8fd9\u4e2a|\u5f53\u524d|\u672c)",
            r"\u5de5\u4f5c\u533a(?:\u5185)?(?:\u6267\u884c|\u5de5\u4f5c)?)",
            r"(?:[\s.,;:!\u3002\uff0c\uff1b\uff1a\uff01]|$)"
        ))
        .unwrap()
    });
    static CONFLICT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)[/\\]|\b(?:only|avoid|except|skip|never|not|no|don['\u2019]t|without|read[ -]?only|",
            r"restrict\w*|limit(?:ed)? to|directories|directory|folders?|subtrees?|exclude\w*)\b|",
            r"\u4ec5|\u53ea(?:\u5728|\u80fd|\u8bb8|\u5141\u8bb8|\u8bfb|\u6539|\u4fee|\u5199|\u5220|\u9650)|",
            r"\u76ee\u5f55|\u6587\u4ef6\u5939|\u9650\u4e8e|\u4e0d(?:\u5f97|\u8981|\u5141\u8bb8|\u8bb8|\u51c6|\u80fd)|",
            r"\u4e0d(?:\u53ef)?(?:\u4fee|\u66f4|\u5199|\u5220|\u521b|\u79fb|\u64cd\u4f5c)|",
            r"\u7981\u6b62|\u6392\u9664|\u4e25\u7981"
        )).unwrap()
    });
    let text = text.trim_start();
    let Some(found) = DIRECTIVE.captures(text) else {
        return false;
    };
    let directive = found.name("directive").unwrap();
    let end = directive.end();
    let quote = quote.trim_end_matches(['.', '!', '\u{3002}', '\u{ff01}', ',', '\u{ff0c}']);
    if quote != directive.as_str() && quote != &text[..end] {
        return false;
    }
    let operation = match found
        .name("verb")
        .map(|m| m.as_str().to_ascii_lowercase())
        .as_deref()
    {
        Some("create") => Some(Change::Create),
        Some("write" | "edit") => Some(Change::Write),
        Some("delete") => Some(Change::Delete),
        _ => None,
    };
    if operation.is_some_and(|op| rule.operations.as_slice() != [op]) {
        return false;
    }
    let rest = text[end..].trim();
    static EXCLUSION: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)^(?:and )?(?:avoid|except|exclude|excluding|skip)\s+([\w.-]+?)\.?$")
            .unwrap()
    });
    if let Some(exclusion) = EXCLUSION.captures(rest) {
        return deny
            .iter()
            .any(|t| t.kind == TargetKind::Subtree && t.path == exclusion[1]);
    }
    // Inspect each clause once. Multiple limits in one clause or an
    // unfamiliar construction need an explicit, narrower interpretation.
    rest.split(['\n', '\r', '\u{ff0c}', '\u{3002}', ';', '\u{ff1b}'])
        .all(|clause| {
            let mut limits = CONFLICT.find_iter(clause);
            let Some(token) = limits.next() else {
                return true;
            };
            limits.next().is_none() && product_modifier(clause, token.start())
        })
}

fn product_modifier(clause: &str, at: usize) -> bool {
    static RESOURCE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)[/\\*\x60]|\u6587\u4ef6|\u76ee\u5f55|\u5de5\u4f5c\u533a|\u8def\u5f84|\u6743\u9650|\u5b50\u6811|\u4ed3\u5e93|\u9879\u76ee\u6839|\u53ea\u8bfb|",
            r"\u521b\u5efa|\u65b0\u5efa|\u4fee\u6539|\u66f4\u6539|\u6539\u52a8|\u7f16\u8f91|\u66f4\u65b0|\u53d8\u66f4|\u79fb\u9664|\u5220\u9664|\u79fb\u52a8|",
            r"\u91cd\u547d\u540d|\u6539\u540d|\u5199\u5165|\u8bfb\u5199|\u8bfb\u53d6|\u8ffd\u52a0|\u6392\u9664|\u4fdd\u7559\u539f|",
            r"\b(?:files?|paths?|workspace|read|write|edit|modify|create|move|delete|rename|remove)\b"
        )).unwrap()
    });
    // Scope markers like "only" also qualify dependencies, cardinalities
    // and outcome predicates. Require a complete predicate, not a prefix.
    static PROPERTY: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"^(?:\u4ec5\u4ece\p{Han}{1,48}(?:\u8ba1\u7b97|\u6784\u9020|\u751f\u6210|\u91cd\u5efa|\u63a8\u5bfc)\p{Han}{0,24}|",
            r"(?:\u53ea\u80fd|\u4e0d\u80fd)(?:\u540c\u65f6|\u90e8\u5206|\u5168\u90e8|\u91cd\u590d|\u5171\u540c|",
            r"[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u53410-9]{1,8}(?:\u65b9|\u4e2a|\u6b21|\u79cd))?",
            r"(?:\u6210\u529f|\u5931\u8d25|\u751f\u6548|\u6210\u7acb))$"
        )).unwrap()
    });
    static QUALIFIED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"^(?:\u53ea\u80fd(?:\u7528|\u4f7f\u7528)\p{Han}{2,24}|",
            r"\u4ec5[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u53410-9]{1,8}(?:\u884c|\u5217|\u6761|\u6b21)(?:[ \t]*\w{1,20})?)$"
        )).unwrap()
    });
    static LIBRARIES: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"^(?:\u4ec5\u7528|\u4ec5\u4f7f\u7528|\u53ea\u80fd\u7528|\u53ea\u80fd\u4f7f\u7528)[ \t]*(?:[A-Za-z0-9.+_-]+[ \t]*)?",
            r"(?:\u6807\u51c6\u5e93|\u5185\u7f6e\u5e93|\u5185\u7f6e\u6a21\u5757|\u6807\u51c6\u63a5\u53e3)",
            r"(?:(?:\u548c|\u53ca)\u5185\u7f6e(?:\u6a21\u5757|\u5e93)?[ \t]+[A-Za-z0-9_:-]+)?$"
        )).unwrap()
    });
    let predicate = clause[at..].trim_end();
    if predicate.len() > 512 || RESOURCE.is_match(clause) || predicate.contains("\u{8986}\u{76d6}")
    {
        return false;
    }
    LIBRARIES.is_match(predicate)
        || !clause.contains('.')
            && (PROPERTY.is_match(predicate)
                || !clause[..at].trim().is_empty() && QUALIFIED.is_match(predicate))
}

// Releasing a layer can expand effective writes. Require an affirmative
// instruction, not the same words inside a negation, data or an older turn.
fn explicit_release(text: &str, quote: &str) -> bool {
    static RELEASE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^(?:(?:please +)?(?:release|lift|remove|clear|drop|revoke) +",
            r"(?:(?:the|this|that|all|previous|earlier|prior|current|existing|file|write|editing|path|scope) +)*",
            r"(?:scope|limits?|constraints?|restrictions?)(?: +and +continue)?|",
            r"(?:\u8bf7)?(?:\u89e3\u9664|\u53d6\u6d88|\u79fb\u9664|\u64a4\u9500|\u653e\u5f00)",
            r"(?:\u5148\u524d|\u4e4b\u524d|\u5f53\u524d|\u521a\u624d|\u539f\u6709|\u6240\u6709|\u5168\u90e8)?",
            r"\u7684?(?:\u6587\u4ef6|\u8def\u5f84|\u7f16\u8f91|\u5199\u5165|\u53ea\u8bfb|\u8303\u56f4)*",
            r"(?:\u9650\u5236|\u7ea6\u675f)(?:\u5e76\u7ee7\u7eed)?)$"
        )).unwrap()
    });
    let instruction = text
        .trim()
        .trim_end_matches(['.', '!', '\u{3002}', '\u{ff01}']);
    instruction == quote.trim_end_matches(['.', '!', '\u{3002}', '\u{ff01}'])
        && RELEASE.is_match(instruction)
}

impl WriteScope {
    pub fn restrict(&self, scope: FileScope) -> Result<FileScope> {
        self.intersect(scope, false)
    }

    fn workspace_selector(&self) -> Option<&Allow> {
        match self.allow.as_slice() {
            [rule] if rule.kind == TargetKind::Subtree && rule.path == "." => Some(rule),
            _ => None,
        }
    }

    fn intersect(&self, scope: FileScope, task_layer: bool) -> Result<FileScope> {
        if self.allow.len() > 256 || self.deny.len() > 256 {
            return Err(Error::Path);
        }
        let deny = self
            .deny
            .iter()
            .map(Target::admitted)
            .collect::<Result<Vec<_>>>()?;
        let mut allowed = Vec::new();
        for rule in &self.allow {
            if rule.operations.is_empty()
                || rule.operations.len() > 3
                || rule.operations.iter().collect::<BTreeSet<_>>().len() != rule.operations.len()
            {
                return Err(Error::Path);
            }
            let operations = rule.operations.iter().copied().map(Into::into).collect();
            // Only this whole-scope selector has a root spelling. Mixing it
            // with another allow rule could shadow a narrower path.
            if task_layer && self.workspace_selector().is_some() {
                return Ok(scope.restrict_workspace_operations(operations, deny));
            }
            let target = Target {
                path: rule.path.clone(),
                kind: rule.kind,
            }
            .admitted()?;
            allowed.push(WriteAllowance { target, operations });
        }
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
                    || r.write_scope.intersect(FileScope::default(), true).is_err()
                    || r.write_scope.workspace_selector().is_some_and(|rule| {
                        r.source_ids.len() != 1
                            || !self.inputs.iter().any(|s| s.id == r.source_ids[0])
                            || !workspace_directive(
                                &r.evidence,
                                &r.evidence,
                                rule,
                                &r.write_scope.deny,
                            )
                    })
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
            inherited = layer.write_scope.intersect(inherited, true)?;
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
        // A question keeps the earlier instructions pending for context. Only
        // subsequent input can answer it or release an existing restriction.
        let unresolved = self.question_sequence > self.processed && !self.question.is_empty();
        let pending = self.sequence
            - if unresolved {
                self.question_sequence
            } else {
                self.processed
            };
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
        next.question.clear();
        next.question_id.clear();
        if decision.action == ScopeAction::Release {
            let [source] = &self.inputs[start..] else {
                return Err(Error::Contract);
            };
            if !sources
                .get(&source.id)
                .is_some_and(|text| explicit_release(text, evidence))
            {
                return Err(Error::Contract);
            }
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
                return Err(Error::Contract);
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
            if let Some(rule) = write_scope.workspace_selector() {
                let [source] = &self.inputs[start..] else {
                    return Err(Error::Contract);
                };
                if decision.action != ScopeAction::Restrict
                    || !sources.get(&source.id).is_some_and(|text| {
                        workspace_directive(text, evidence, rule, &write_scope.deny)
                    })
                {
                    return Err(Error::Contract);
                }
            }
            write_scope.intersect(FileScope::default(), true)?;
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
