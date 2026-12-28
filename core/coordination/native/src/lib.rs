//! Pure host policy for proposed work. A provider cannot create an identity,
//! approve a workspace, or declare a task verified through a plan.
#![forbid(unsafe_code)]

use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use zeekagent_verification::{portions, substantive};

pub mod adoption;
mod cohort;
pub mod conversation;
pub mod directory;
mod independent;
pub mod registration;
mod single_order;
pub use cohort::contribution;
pub use single_order::file_instructions;
pub mod inquiry;
pub mod synthesis;

/// Negative authority is monotonic. A planner paraphrase cannot upgrade the
/// access specified in the original passage, even with a writable default.
pub fn requires_read_only(source: &str) -> bool {
    static RESTRICTION: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(concat!(
            r"(?i)\b(?:read[- ]?only|without (?:any )?(?:writing|modifying|editing|changes)|",
            r"(?:do not|don't|never|must not|no) (?:write|edit|modify|change|modifications?|writes?)|",
            r"(?:require[sd]?|pending|wait for) (?:(?:my|explicit|user|prior|manual) )*approval)\b|",
            r"\x{53ea}\x{8bfb}|(?:\x{4e0d}\x{8981}?|\x{7981}\x{6b62}|\x{4e0d}\x{5f97})",
            r"(?:\x{4fee}\x{6539}|\x{5199}\x{5165}|\x{6539}\x{52a8})"
        )).expect("static access restrictions")
    });
    RESTRICTION.is_match(source)
}

#[derive(thiserror::Error, Debug, Eq, PartialEq)]
pub enum Invalid {
    #[error("invalid_planning_response")]
    Plan,
    #[error("unavailable_conversation_target")]
    Destination,
    #[error("unconfirmed_conversation_authorization")]
    Authorization,
    #[error("dependency_target_missing")]
    Endpoint,
    #[error("dependency_result_missing")]
    Dependency,
    #[error("duplicate_dependency")]
    Duplicate,
    #[error("dependency_cycle")]
    Cycle,
    #[error("invalid_source_participants")]
    Participants,
    #[error("source_input_missing")]
    Source,
    #[error("source_quote_ambiguous")]
    Ambiguous,
    #[error("source_quote_missing")]
    Missing,
    #[error("source_quote_overlap")]
    Overlap,
    #[error("source_acceptance_owner_missing")]
    Owner,
    #[error("unassigned_proposal")]
    Unassigned,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Proposal {
    pub outcome: String,
    pub workspace_reference: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Edge {
    pub upstream_index: usize,
    pub downstream_index: usize,
    pub required_result: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Claim {
    pub input_revision: u64,
    pub quote: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub occurrence: Option<usize>,
    pub owner_index: Option<usize>,
    pub participant_indices: Vec<usize>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    pub summary: String,
    pub proposals: Vec<Proposal>,
    pub dependencies: Vec<Edge>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub source_assignments: Option<Vec<Claim>>,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
pub struct Assignment {
    pub revision: u64,
    pub start: usize,
    pub end: usize,
    pub text: String,
    pub owner: Option<usize>,
    pub participants: Vec<usize>,
    pub separate_acceptance: bool,
}

fn valid(text: &str) -> bool {
    !text.trim().is_empty() && text.len() <= 1024 * 1024 && !text.contains('\0')
}

impl Claim {
    fn resolve(&self, source: &str, size: usize) -> Result<Assignment, Invalid> {
        if !valid(&self.quote) || !substantive(&self.quote) {
            return Err(Invalid::Missing);
        }
        let actors = self
            .participant_indices
            .iter()
            .copied()
            .collect::<BTreeSet<_>>();
        if actors.len() != self.participant_indices.len()
            || actors.last().is_some_and(|i| *i >= size)
            || self.owner_index.is_some_and(|i| !actors.contains(&i))
        {
            return Err(Invalid::Participants);
        }
        let pos = self.locate(source)?.start;
        let start = source[..pos].chars().count();
        let owner = self.owner_index.or_else(|| {
            if actors.len() == 1 {
                actors.first().copied()
            } else {
                None
            }
        });
        Ok(Assignment {
            revision: self.input_revision,
            start,
            end: start + self.quote.chars().count(),
            text: self.quote.clone(),
            owner,
            participants: self.participant_indices.clone(),
            separate_acceptance: false,
        })
    }

    fn locate(&self, source: &str) -> Result<std::ops::Range<usize>, Invalid> {
        // Progress by one Unicode scalar after a match so an overlapping
        // occurrence cannot silently bind to the wrong bytes.
        let mut cursor = 0;
        let step = self
            .quote
            .chars()
            .next()
            .ok_or(Invalid::Missing)?
            .len_utf8();
        let mut matches = std::iter::from_fn(|| {
            let at = cursor + source[cursor..].find(&self.quote)?;
            cursor = at + step;
            Some(at)
        });
        let which = match self.occurrence {
            None => 0,
            Some(k) => k.checked_sub(1).ok_or(Invalid::Ambiguous)?,
        };
        let pos = matches.nth(which).ok_or(Invalid::Missing)?;
        if self.occurrence.is_none() && matches.next().is_some() {
            return Err(Invalid::Ambiguous);
        }
        Ok(pos..pos + self.quote.len())
    }
}

impl Plan {
    pub fn from_draft(mut draft: serde_json::Value, revision: u64) -> Result<Self, Invalid> {
        if revision == 0 {
            return Err(Invalid::Source);
        }
        if let Some(assigned) = draft["source_assignments"].as_array_mut() {
            for item in assigned {
                if !item.is_object() {
                    return Err(Invalid::Plan);
                }
                if item["input_revision"].is_null() {
                    item["input_revision"] = revision.into();
                }
            }
        }
        serde_json::from_value(draft).map_err(|_| Invalid::Plan)
    }
    pub fn decode(text: &str) -> Result<Self, Invalid> {
        if text.len() > 2 * 1024 * 1024 {
            return Err(Invalid::Plan);
        }
        let obj = zeekagent_domain::strict_json(text).map_err(|_| Invalid::Plan)?;
        serde_json::from_value(obj).map_err(|_| Invalid::Plan)
    }

    /// Validate all edges before even the first admission.
    pub fn validate(&self) -> Result<(), Invalid> {
        let size = self.proposals.len();
        if !valid(&self.summary)
            || !(1..=256).contains(&size)
            || self.dependencies.len() > 65536
            || self.proposals.iter().any(|p| {
                !valid(&p.outcome) || p.workspace_reference.as_ref().is_some_and(|v| !valid(v))
            })
        {
            return Err(Invalid::Plan);
        }
        let mut degrees = vec![0; size];
        let mut children = vec![Vec::new(); size];
        let mut seen = BTreeSet::new();
        for edge in &self.dependencies {
            let (from, to) = (edge.upstream_index, edge.downstream_index);
            if from >= size || to >= size {
                return Err(Invalid::Endpoint);
            }
            if !valid(&edge.required_result) {
                return Err(Invalid::Dependency);
            }
            if !seen.insert((from, to, edge.required_result.trim())) {
                return Err(Invalid::Duplicate);
            }
            degrees[to] += 1;
            children[from].push(to);
        }
        let mut ready = (0..size)
            .filter(|&i| degrees[i] == 0)
            .collect::<VecDeque<_>>();
        let mut visited = 0;
        while let Some(i) = ready.pop_front() {
            visited += 1;
            for &j in &children[i] {
                degrees[j] -= 1;
                if degrees[j] == 0 {
                    ready.push_back(j);
                }
            }
        }
        if visited != size {
            return Err(Invalid::Cycle);
        }
        Ok(())
    }

    /// Character offsets match the v1 service. Missing coverage is explicitly
    /// represented so the dispatcher cannot hide an unassigned requirement.
    pub fn assignments(&self, sources: &BTreeMap<u64, String>) -> Result<Vec<Assignment>, Invalid> {
        self.validate()?;
        if sources.is_empty() {
            return Err(Invalid::Source);
        }
        let size = self.proposals.len();
        let mut claims = BTreeMap::<u64, Vec<Assignment>>::new();
        if let Some(assigned) = &self.source_assignments {
            if assigned.len() > 4096 {
                return Err(Invalid::Plan);
            }
            for item in assigned {
                let source = sources.get(&item.input_revision).ok_or(Invalid::Source)?;
                let row = item.resolve(source, size)?;
                claims.entry(row.revision).or_default().push(row);
            }
        }
        let mut result = vec![];
        for (&revision, source) in sources {
            let mut bound = claims.remove(&revision).unwrap_or_default();
            bound.sort_by_key(|c| (c.start, c.end));
            let chars: Vec<char> = source.chars().collect();
            let mut next = 0;
            let add_gap =
                |start: usize, end: usize, output: &mut Vec<Assignment>| -> Result<(), Invalid> {
                    let remaining = chars[start..end].iter().collect::<String>();
                    if !substantive(&remaining) {
                        return Ok(());
                    }
                    let owner = if size == 1 && self.source_assignments.is_none() {
                        Some(0)
                    } else {
                        None
                    };
                    for (a, b, text) in portions(&remaining).map_err(|_| Invalid::Source)? {
                        output.push(Assignment {
                            revision,
                            start: start + a,
                            end: start + b,
                            text,
                            owner,
                            participants: owner.into_iter().collect(),
                            separate_acceptance: false,
                        });
                    }
                    Ok(())
                };
            for row in independent::combine(self, source, bound)? {
                if row.start < next {
                    return Err(Invalid::Overlap);
                }
                add_gap(next, row.start, &mut result)?;
                next = row.end;
                result.push(row);
            }
            add_gap(next, chars.len(), &mut result)?;
        }
        if result.is_empty() {
            return Err(Invalid::Source);
        }
        Ok(result)
    }

    pub fn authorize(&self, rows: &[Assignment]) -> Result<(), Invalid> {
        if rows.iter().any(|row| row.owner.is_none()) {
            return Err(Invalid::Owner);
        }
        if (0..self.proposals.len()).any(|i| !rows.iter().any(|row| row.participants.contains(&i)))
        {
            return Err(Invalid::Unassigned);
        }
        Ok(())
    }
}
