//! Reuse the verifier's rejection codes on a follow-up. A previous model's
//! report is never a source of task instructions, evidence or quoted text.
use super::{FrozenReview, field};
use crate::Result;
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_verification::{Coverage, Issue, Passage, Role};

type Codes = BTreeSet<Issue>;

#[derive(Default)]
pub(super) struct Gaps {
    issues: Codes,
    dimensions: BTreeMap<String, Codes>,
    unbound: BTreeSet<String>,
}

fn codes(value: &Value) -> impl Iterator<Item = Issue> + '_ {
    value
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|code| serde_json::from_value::<Issue>(code.clone()).ok())
}

impl Gaps {
    fn read(receipt: &Value) -> Self {
        let mut gaps = Self::default();
        gaps.issues.extend(codes(&receipt["issues"]));
        for row in receipt["items"].as_array().into_iter().flatten() {
            let issues = codes(&row["issues"]).collect::<Codes>();
            if issues.is_empty() {
                continue;
            }
            gaps.issues.extend(&issues);
            if let Some(key) = row["coverage_id"].as_str() {
                gaps.dimensions
                    .entry(key.into())
                    .or_default()
                    .extend(issues);
            }
        }
        for row in receipt["source_bindings"].as_array().into_iter().flatten() {
            if row["observations"].as_array().is_some_and(Vec::is_empty)
                && let Some(id) = row["criterion_id"].as_str()
            {
                gaps.unbound.insert(id.into());
            }
        }
        gaps
    }

    pub(super) fn describe(&self, coverage: &[Coverage], passages: &[Passage]) -> Value {
        let dimensions = coverage
            .iter()
            .filter_map(|d| self.dimensions.get(&d.id).map(|codes| (&d.id, codes)))
            .collect::<BTreeMap<_, _>>();
        let unbound = passages
            .iter()
            .enumerate()
            .filter(|(_, p)| self.unbound.contains(&p.criterion_id()))
            .map(|(i, _)| format!("p{}", i + 1))
            .collect::<Vec<_>>();
        let mut value = json!({
            "issues": self.issues, "coverage": dimensions, "unbound_labels": unbound,
            "scope": "Binding diagnostics only. Verify the full assignment independently on the current inputs."
        });
        if self.issues.contains(&Issue::Duplicate) {
            value["duplicate"] = json!(concat!(
                "Match each affected dimension to a different observed assertion. ",
                "A repeated run of one test is one assertion."
            ));
        }
        value
    }
}

pub(super) enum FollowUp {
    Review(Gaps),
    CollectDeveloperReferences,
}

pub(super) fn admitted(
    db: &Connection,
    review: &FrozenReview,
    source: &Value,
) -> Result<Option<FollowUp>> {
    let action = &source["decision"]["next"];
    let collecting =
        action == "collect_references" && source["observed_by"] == json!(review.developer);
    if review.observer.role != Role::Reviewer
        || !review.observer.read_only
        || review.project.fingerprint.is_some()
        || (!collecting && source["observed_by"]["role"] != "reviewer")
        || source["status"] != "blocked"
        || !matches!(
            action.as_str(),
            Some("collect_references" | "check_missing")
        )
        || source["parent"] != json!(review.developer)
        || source["attempt"]["scope"] != json!(review.scope)
        || source["attempt"]["policy_digest"] != review.request.policy_digest
        || source["attempt"]["capture_digest"] != review.request.capture_digest
        || source["environment_digest"] != review.request.environment_digest
        || source["changes_revision"] != review.changes["revision"]
        || source["snapshot_digest"] != review.metadata["manifest"]["digest"]
    {
        return Ok(None);
    }
    let allowed = db
        .prepare_cached(
            "SELECT 1 FROM zeek_verification_admissions WHERE run_id=? AND generation=?
         AND input_revision=? AND source_id=? AND invocation_id=? AND action=? AND operation_key=?",
        )?
        .exists(params![
            review.scope.run_id,
            review.scope.generation,
            review.input_revision,
            field(source, "id")?,
            review.observer.invocation_id,
            action.as_str(),
            field(&source["decision"], "operation_key")?
        ])?;
    Ok(allowed.then(|| {
        if collecting {
            FollowUp::CollectDeveloperReferences
        } else {
            FollowUp::Review(Gaps::read(&source["receipt"]))
        }
    }))
}

#[test]
fn duplicate_feedback_is_restricted_to_known_issue_codes_and_current_dimensions() {
    let gaps = Gaps::read(&json!({
        "issues": ["private diagnosis", {"unknown": true}],
        "items": [
            {"coverage_id": "accepted_transition", "issues": ["duplicate"], "evidence": "private result"},
            {"coverage_id": "private dimension", "issues": ["duplicate"]},
            {"coverage_id": "input_types", "issues": []}
        ]
    }));
    let visible = [Coverage {
        id: "accepted_transition".into(),
        requirement: "A dependent action succeeds".into(),
        inspection_allowed: false,
        browser_required: false,
    }];
    let feedback = gaps.describe(&visible, &[]);
    assert_eq!(feedback["issues"], json!(["duplicate"]));
    assert_eq!(
        feedback["coverage"],
        json!({"accepted_transition": ["duplicate"]})
    );
    assert!(!feedback.to_string().contains("private"));
}
