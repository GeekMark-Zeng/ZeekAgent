//! Preserve explicit per-workspace checks when a planner proposes implementation
//! and local validation as separate phases of the same deliverable.
use super::{local_check, mentioned, normalized};
use crate::{Claim, Invalid, Plan, Proposal, adoption, single_order};
use regex::Regex;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

fn generic(text: &str) -> bool {
    static ONLY_CHECK: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^(?:(?:(?:please|run|add|complete|perform|regression|tests?|and|verify|validate|check|",
            r"acceptance|each|workspace|project|separately|individually|independently|the|its|work)\b[\s,]*)+|",
            r"(?:(?:\u8bf7|\u5206\u522b|\u5404\u81ea|\u5de5\u4f5c\u533a|\u9879\u76ee|\u8865\u9f50|",
            r"\u6dfb\u52a0|\u6267\u884c|\u8fdb\u884c|\u5b8c\u6210|\u5b9e\u9645|\u56de\u5f52|",
            r"\u6d4b\u8bd5|\u9a8c\u6536|\u9a8c\u8bc1|\u6838\u9a8c|\u5e76|\u4e14|\u548c)\s*)+)$"
        )).unwrap()
    });
    let text = text.trim_matches([
        ' ', '\t', '\r', '\n', '.', ',', '!', '\u{ff0c}', '\u{3002}', '\u{ff01}',
    ]);
    local_check_candidate(text) && local_check(text) && ONLY_CHECK.is_match(text)
}

fn separate_stage(text: &str) -> bool {
    static STAGE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:agents?|reviewers?|approval|handoffs?|sessions?|tickets?|work orders?|",
            r"separate(?:ly)?|independent(?:ly)?|tasks?|stages?|phases?)\b|",
            r"\u4f1a\u8bdd|\u5de5\u5355|\u5ba1\u6279|\u72ec\u7acb|\u5206\u9636\u6bb5|\u4ea4\u63a5|",
            r"\u5206\u5f00|\u590d\u6838|\u4efb\u52a1|\u667a\u80fd\u4f53|\u53e6\u5f00"
        ))
        .unwrap()
    });
    STAGE.is_match(text)
}

fn owned(quote: &str, index: usize) -> Claim {
    Claim {
        input_revision: 1,
        quote: quote.to_owned(),
        occurrence: None,
        owner_index: Some(index),
        participant_indices: vec![index],
    }
}

impl Plan {
    /// Only the unmodified first user input without file transfers is eligible.
    /// No quoted examples, qualified instructions or unassigned extra work.
    pub fn bind_local_checks(&mut self, text: &str) -> Result<(), Invalid> {
        let Some(claims) = self.source_assignments.as_ref() else {
            return Ok(());
        };
        if self.proposals.len() < 2 || claims.is_empty() || !local_check_candidate(text) {
            return Ok(());
        }
        let sentences = single_order::sentences(text);
        let mut checks = sentences
            .iter()
            .map(|s| text[s.clone()].trim())
            .filter(|s| generic(s));
        let Some(check) = checks.next() else {
            return Ok(());
        };
        if checks.next().is_some()
            || text.matches(check).nth(1).is_some()
            || single_order::NEW_TASK.is_match(text)
            || adoption::existing(text)
            || !adoption::references(text).is_empty()
        {
            return Ok(());
        }
        self.validate()?;
        let Some(names) = self
            .proposals
            .iter()
            .map(|p| p.workspace_reference.as_deref())
            .collect::<Option<Vec<_>>>()
        else {
            return Ok(());
        };
        let distinct: BTreeSet<_> = names.iter().copied().collect();
        let labels: BTreeSet<_> = distinct.iter().map(|n| normalized(n)).collect();
        if distinct.len() < 2 || distinct.len() != labels.len() || labels.contains("") {
            return Ok(());
        }

        let mut roots: BTreeSet<_> = (0..names.len()).collect();
        let mut ends = roots.clone();
        for edge in &self.dependencies {
            if names[edge.upstream_index] != names[edge.downstream_index] {
                return Ok(());
            }
            roots.remove(&edge.downstream_index);
            ends.remove(&edge.upstream_index);
        }
        let single_stage = |indices: &BTreeSet<usize>| {
            indices.len() == distinct.len()
                && indices.iter().map(|i| names[*i]).collect::<BTreeSet<_>>() == distinct
        };
        if !single_stage(&roots) || !single_stage(&ends) {
            return Ok(());
        }

        let rows = self.assignments(&BTreeMap::from([(1, text.to_owned())]))?;
        let Some(local) = rows.iter().find(|row| row.text == check) else {
            return Ok(());
        };
        if local.separate_acceptance {
            if local.participants.iter().copied().collect::<BTreeSet<_>>() != ends {
                return Ok(());
            }
        } else if local.owner.is_some()
            || !local.participants.is_empty()
            || claims.iter().any(|c| c.quote == check)
        {
            return Ok(());
        }

        // Every receiver must have a different, unambiguous anchor in the user
        // text. Never use model-written outcomes to select or infer receivers.
        let mut anchors = Vec::new();
        let normalized_check = normalized(check);
        let mut seen = BTreeSet::new();
        for row in rows.iter().filter(|r| r.text != check) {
            let Some(owner) = row.owner else {
                return Ok(());
            };
            let name = names[owner];
            let key = normalized(name);
            let clause = normalized(&row.text);
            if row.participants != [owner]
                || !roots.contains(&owner)
                || separate_stage(&row.text)
                || !seen.insert(name)
                || mentioned(&normalized_check, &key)
                || !mentioned(&clause, &key)
                || labels
                    .iter()
                    .any(|other| *other != key && mentioned(&clause, other))
            {
                return Ok(());
            }
            anchors.push((name, row.text.as_str()));
        }
        if seen != distinct {
            return Ok(());
        }

        if self.dependencies.is_empty() {
            if !local.separate_acceptance
                && let Some(bound) = &mut self.source_assignments
            {
                bound.extend(ends.into_iter().map(|owner| owned(check, owner)));
            }
            return Ok(());
        }
        let mut proposals = Vec::new();
        let mut assignments = Vec::new();
        for (index, (name, anchor)) in anchors.into_iter().enumerate() {
            proposals.push(Proposal {
                workspace_reference: Some(name.to_owned()),
                outcome: format!("{anchor}\n{check}"),
            });
            assignments.push(owned(anchor, index));
            assignments.push(owned(check, index));
        }
        self.proposals = proposals;
        self.dependencies.clear();
        self.source_assignments = Some(assignments);
        Ok(())
    }
}

fn local_check_candidate(text: &str) -> bool {
    static EACH: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)\beach (?:workspace|project)\b|\u5206\u522b|\u5404\u81ea").unwrap()
    });
    EACH.is_match(text)
}
