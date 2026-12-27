use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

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
    /// Older decisions could only refer to the combination check. Keep their
    /// serialized shape intact when loading and saving an existing cursor.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub coverage_id: Option<String>,
}

impl TestSupplement {
    pub fn rule(&self) -> Option<&'static crate::Coverage> {
        if !crate::path(&self.path)
            || !crate::regression::test_source(&self.path)
            || !crate::hex_id(&self.digest, "sha256:")
        {
            return None;
        }
        crate::Requirements::test_rule(
            self.coverage_id
                .as_deref()
                .unwrap_or("independent_composition"),
        )
    }

    pub fn covered_by(&self, root: &str) -> bool {
        (root == "." || crate::path(root)) && crate::covers(root, &self.path)
    }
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

/// No file or assertion can be supplied by the response. The only accepted
/// value identifies a complete, previously checked scenario in this report.
pub struct SharedCheck {
    report: Value,
    position: usize,
    sources: BTreeMap<String, usize>,
    path: String,
}

impl SharedCheck {
    pub fn path(&self) -> &str {
        &self.path
    }

    pub fn offer(&self) -> Value {
        let rows = &self.report["acceptance_items"];
        let gap = &rows[self.position];
        let verified: BTreeMap<_, _> = self
            .sources
            .iter()
            .map(|(id, index)| (id, &rows[*index]["scenario"]["assertions"][0]["test_name"]))
            .collect();
        json!({"missing":gap["coverage_id"],"requirement":gap["requirement"],
            "observation":gap["evidence"],"verified":verified})
    }

    /// Keep the original blocked verdict and all other claims unchanged.
    /// The caller must assess this proposal again on the current snapshot.
    pub fn identify(mut self, source: &str) -> Option<Value> {
        let index = *self.sources.get(source)?;
        let rows = &mut self.report["acceptance_items"];
        rows[self.position]["scenario"] = rows[index]["scenario"].clone();
        Some(self.report)
    }
}

enum Supplement {
    Ready(TestSupplement),
    Missing(SharedCheck),
}

// The blocked row is only a selector. A different, accepted row must have
// established the named method on exactly these inputs in this process.
fn supplement(plan: &Plan, result: &Assessment) -> Option<Supplement> {
    let mut pending = result
        .items
        .iter()
        .enumerate()
        .filter(|(_, v)| v.status != Status::Passed);
    let (position, gap) = pending.next()?;
    let coverage = crate::Requirements::test_rule(gap.coverage_id.as_deref()?)?;
    let raw = result.original_report["acceptance_items"].as_array()?;
    let blocked = raw.get(position)?;
    let [process] = gap.process_ids.as_slice() else {
        return None;
    };
    if pending.next().is_some()
        || gap.status != Status::Blocked
        || blocked["status"] != "blocked"
        || blocked["evidence_kind"] == "inspection"
        || gap.criterion_id.is_some()
        || gap.obligation_id.is_some()
        || !gap.removed_paths.is_empty()
        || coverage.requirement != gap.requirement
        || !plan.coverage.contains(coverage)
        || gap
            .dependency_paths
            .iter()
            .any(|file| !plan.readable.contains(file) || !plan.snapshot.manifest.contains(file))
        || result.original_report["status"] != "blocked"
        || !result.original_report["findings"].as_array()?.is_empty()
    {
        return None;
    }
    let mut eligible = BTreeMap::<&str, BTreeSet<&str>>::new();
    for (item, raw) in result.items.iter().zip(raw) {
        if item.status != Status::Passed || !item.process_ids.contains(process) {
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
                                && r["process_id"] == *process
                        })
                    })
            {
                eligible.entry(path).or_default().insert(name);
            }
        }
    }
    if eligible.len() != 1 {
        return None;
    }
    let (&path, methods) = eligible.first_key_value()?;
    // An optional dimension may legitimately be inapplicable. With no
    // specific execution evidence it must not create a new write occasion.
    if coverage.inspection_allowed && blocked.get("scenario").is_none() {
        let mut sources = BTreeMap::new();
        let inputs = gap.dependency_paths.iter().collect::<BTreeSet<_>>();
        for (index, (item, row)) in result.items.iter().zip(raw).enumerate() {
            let Some(id) = &item.coverage_id else {
                continue;
            };
            if item.status != Status::Passed
                || item.process_ids != gap.process_ids
                || item.dependency_paths.iter().collect::<BTreeSet<_>>() != inputs
                || !plan
                    .coverage
                    .iter()
                    .any(|c| c.id == *id && !c.browser_required)
            {
                continue;
            }
            let Some([reference]) = row["scenario"]["assertions"].as_array().map(Vec::as_slice)
            else {
                continue;
            };
            if reference["process_id"] != *process
                || reference["test_path"] != path
                || !reference["browser_step"].is_null()
                || reference["test_name"]
                    .as_str()
                    .is_none_or(|name| !methods.contains(name))
                || !item.assertions.iter().any(|w| {
                    matches!(w, Witness::Method {path: p, name}
                    if p == path && reference["test_name"] == *name)
                })
            {
                continue;
            }
            if sources.insert(id.clone(), index).is_some() {
                return None;
            }
        }
        return (!sources.is_empty()).then(|| {
            Supplement::Missing(SharedCheck {
                report: result.original_report.clone(),
                position,
                sources,
                path: path.into(),
            })
        });
    }
    if coverage.inspection_allowed || !blocked["scenario"].is_null() {
        let references = blocked["scenario"]["assertions"].as_array()?;
        if references.is_empty()
            || references.iter().any(|reference| {
                reference["process_id"] != *process
                    || reference["test_path"] != path
                    || reference["test_name"]
                        .as_str()
                        .is_none_or(|name| !methods.contains(name))
                    || !reference["browser_step"].is_null()
            })
        {
            return None;
        }
    }
    let target = TestSupplement {
        path: path.to_owned(),
        digest: plan.snapshot.manifest.files.get(path)?.digest.clone(),
        coverage_id: Some(coverage.id.clone()),
    };
    target.rule()?;
    Some(Supplement::Ready(target))
}

fn goal_gap(plan: &Plan, result: &Assessment, history: &ReviewHistory) -> Option<Supplement> {
    if plan.observer.role != Role::Reviewer
        || plan.strategy != Strategy::Goal
        || !plan.isolated
        || !plan.automatic
        || !history.attempts.is_empty()
        || history.repairs >= plan.max_repairs
        || plan.developer.read_only
        || plan.scope.development_id.is_none()
        || !plan.requires_process
        || result.status != Status::Blocked
        || result.reasons() != BTreeSet::from([Issue::Blocked])
    {
        return None;
    }
    supplement(plan, result)
}

/// Only the first independent Goal review can identify a shared check. The
/// missing link alone never yields a repair authorization or a passing item.
pub fn shared_check(
    plan: &Plan,
    result: &Assessment,
    history: &ReviewHistory,
) -> Option<SharedCheck> {
    if !result.matches(plan) {
        return None;
    }
    match goal_gap(plan, result, history)? {
        Supplement::Missing(offer) => Some(offer),
        Supplement::Ready(_) => None,
    }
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
            if let Some(Supplement::Ready(target)) = goal_gap(plan, result, history) {
                // Collection of the developer's report may already have used
                // this snapshot. Only this separate, bounded repair is new.
                // Preserve the original idempotency key. Naming a dimension
                // never grants a second repair for the same tested file.
                let key = digest(&json!(["test-supplement/1", identity, {
                    "path":target.path, "digest":target.digest
                }]));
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
