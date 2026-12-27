use serde::{Deserialize, Serialize};
use serde_json::json;
use std::collections::BTreeSet;

use crate::{Actor, Assessment, Issue, Plan, Role, RunScope, Status, Strategy, Witness, digest};

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Attempt {
    pub actor: Actor,
    pub scope: RunScope,
    pub snapshot_digest: String,
    pub policy_digest: String,
    pub capture_digest: String,
    pub evidence_version: String,
}

#[derive(Default, Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewHistory {
    #[serde(default)]
    pub attempts: Vec<Attempt>,
    #[serde(default)]
    pub read_only_followups: BTreeSet<String>,
    pub repairs: u8,
}

#[derive(Debug, Clone, Copy, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Next {
    Complete,
    RepairProduct,
    CorrectHarness,
    CollectReferences,
    CheckMissing,
    IndependentReview,
    FinalReadOnlyReview,
    Preserve,
}

#[derive(Debug, Clone, Eq, PartialEq, Serialize, Deserialize)]
pub struct Decision {
    pub next: Next,
    pub operation_key: String,
    pub read_only: bool,
    pub consumes_repair: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub test_only: Option<TestSupplement>,
}

/// This limits one repair to a test observed by the reviewer. It does not
/// give the developer access to anything outside the current file scope.
#[derive(Debug, Clone, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TestSupplement {
    pub path: String,
    pub digest: String,
}

impl Decision {
    fn create(action: Next, key: String) -> Self {
        Self {
            next: action,
            operation_key: key,
            read_only: action != Next::RepairProduct,
            consumes_repair: action == Next::RepairProduct,
            test_only: None,
        }
    }

    pub fn preserve(&mut self) {
        self.next = Next::Preserve;
        self.test_only = None;
        self.read_only = true;
        self.consumes_repair = false;
    }
}

// A missing independent expectation can be repaired in an existing, passing
// test. A path named by a blocked item alone is never evidence for that file.
fn supplement(plan: &Plan, result: &Assessment) -> Option<TestSupplement> {
    let mut pending = result.items.iter().filter(|v| v.status != Status::Passed);
    let gap = pending.next()?;
    if pending.next().is_some()
        || gap.criterion_id.is_some()
        || gap.obligation_id.is_some()
        || gap.coverage_id.as_deref() != Some("independent_composition")
        || !plan.coverage.iter().any(|c| {
            c.id == "independent_composition"
                && c.requirement == gap.requirement
                && !c.browser_required
        })
        || result.original_report["status"] != "blocked"
        || !result.original_report["findings"].as_array()?.is_empty()
    {
        return None;
    }
    let mut eligible = BTreeSet::new();
    for (item, raw) in result
        .items
        .iter()
        .zip(result.original_report["acceptance_items"].as_array()?)
    {
        if item.status != Status::Passed {
            continue;
        }
        for witness in &item.assertions {
            let Witness::Method { path, name } = witness else {
                continue;
            };
            if plan.changed_paths.contains(path)
                && plan.readable.contains(path)
                && plan.cli_entry.as_ref() != Some(path)
                && crate::regression::test_source(path)
                && gap.dependency_paths.contains(path)
                && item.dependency_paths.contains(path)
                && raw["scenario"]["assertions"]
                    .as_array()
                    .is_some_and(|refs| {
                        refs.iter().any(|r| {
                            r["test_path"] == *path
                                && r["test_name"] == *name
                                && gap.process_ids.iter().any(|id| r["process_id"] == *id)
                        })
                    })
            {
                eligible.insert(path);
            }
        }
    }
    if eligible.len() != 1 {
        return None;
    }
    let path = eligible.first()?;
    Some(TestSupplement {
        path: (*path).clone(),
        digest: plan.snapshot.manifest.files.get(*path)?.digest.clone(),
    })
}

/// Scheduling advice only. The writer must consume the selected operation key
/// atomically with its admission. A second observer cannot extend the allowance.
pub fn decide_review(plan: &Plan, result: &Assessment, history: &ReviewHistory) -> Decision {
    let version = plan.snapshot.manifest.digest();
    let mut distinct = BTreeSet::new();
    let mut closing = false;
    let mut repeated = false;
    let mut independent_current = false;
    for previous in &history.attempts {
        if previous.scope != plan.scope
            || previous.policy_digest != plan.snapshot.policy_digest
            || previous.capture_digest != plan.snapshot.capture_digest
            || !previous.actor.independent_of(&plan.developer)
        {
            continue;
        }
        if previous.actor.role == Role::Reviewer {
            distinct.insert(&previous.actor.invocation_id);
        } else if previous.actor.role == Role::FinalReviewer {
            closing = true;
        }
        if previous.snapshot_digest == version {
            independent_current = true;
            if previous.evidence_version == result.evidence_version {
                repeated = true;
            }
        }
    }
    let reasons = result.reasons();
    let identity = digest(&json!([
        "review-followup/1",
        plan.scope,
        plan.strategy,
        plan.snapshot.capture_digest,
        plan.snapshot.policy_digest,
        plan.snapshot.environment_digest,
        result.evidence_version,
    ]));
    let next = |action| Decision::create(action, identity.clone());
    if result.version.is_empty()
        || !result.matches(plan)
        || result.status == Status::Stale
        || reasons.contains(&Issue::Owner)
        || reasons.contains(&Issue::Permission)
        || reasons.contains(&Issue::Unknown)
        || reasons.contains(&Issue::RegressionLimit)
        || reasons.contains(&Issue::RemovalLimit)
        || (plan.observer.role == Role::FinalReviewer
            && (distinct.len() != 2
                || closing
                || plan.scope.development_id.is_none()
                || distinct.contains(&plan.observer.invocation_id)))
    {
        return next(Next::Preserve);
    }
    if result.status == Status::Passed {
        return next(Next::Complete);
    }
    if closing || plan.observer.role == Role::FinalReviewer {
        return next(Next::Preserve);
    }
    let attempted = history.read_only_followups.contains(&identity);
    if result.status == Status::Failed {
        if result.harness_only {
            return next(if attempted || distinct.len() >= 2 {
                Next::Preserve
            } else {
                Next::CorrectHarness
            });
        }
        if plan.automatic
            && history.repairs < plan.max_repairs
            && !plan.developer.read_only
            && !attempted
        {
            return next(Next::RepairProduct);
        }
        return next(Next::Preserve);
    }
    // Reference collection and missing checks use ordinary reviewers too.
    // An empty delivery report alone never establishes an assigned source gap.
    if distinct.len() >= 2 {
        let unbound = reasons.contains(&Issue::Original)
            && result.source_bindings.iter().any(|binding| {
                (binding.observations.is_empty()
                    && result.original_report["status"] == "passed"
                    && result
                        .items
                        .iter()
                        .any(|item| item.status == Status::Passed))
                    || result.original_report["acceptance_items"]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .any(|item| {
                            item["status"] == "blocked"
                                && item["criterion_id"] == binding.criterion_id
                        })
            });
        let eligible = distinct.len() == 2
            && !repeated
            && !attempted
            && plan.observer.role == Role::Developer
            && plan.strategy == Strategy::Standard
            && plan.isolated
            && plan.automatic
            && plan.scope.development_id.is_some()
            && ((plan.independent_required() && !independent_current) || unbound);
        return next(if eligible {
            Next::FinalReadOnlyReview
        } else {
            Next::Preserve
        });
    }
    let citations = reasons.iter().any(|issue| {
        matches!(
            issue,
            Issue::Original
                | Issue::MissingRequirement
                | Issue::Read
                | Issue::UncoveredChange
                | Issue::Regression
                | Issue::Receipt
        )
    });
    if !attempted && citations {
        return next(Next::CollectReferences);
    }
    if !attempted
        && reasons.iter().any(|issue| {
            matches!(
                issue,
                Issue::Inputs
                    | Issue::Environment
                    | Issue::Execution
                    | Issue::Assertion
                    | Issue::Duplicate
                    | Issue::Browser
                    | Issue::Launch
                    | Issue::Recovery
            )
        })
    {
        return next(Next::CheckMissing);
    }
    if !plan.isolated || !plan.automatic || repeated {
        return next(Next::Preserve);
    }
    if plan.strategy == Strategy::Goal {
        if plan.observer.role == Role::Reviewer {
            if history.attempts.is_empty()
                && history.repairs < plan.max_repairs
                && !plan.developer.read_only
                && plan.scope.development_id.is_some()
                && plan.requires_process
                && reasons == BTreeSet::from([Issue::Blocked])
                && let Some(target) = supplement(plan, result)
            {
                // Collection of the developer's report may already have used
                // this snapshot. Only this separate, bounded repair is new.
                let key = digest(&json!(["test-supplement/1", identity, target]));
                if !history.read_only_followups.contains(&key) {
                    let mut repair = Decision::create(Next::RepairProduct, key);
                    repair.test_only = Some(target);
                    return repair;
                }
            }
            return next(Next::Preserve);
        }
        return next(if !attempted && !independent_current {
            Next::IndependentReview
        } else {
            Next::Preserve
        });
    }
    next(Next::IndependentReview)
}
