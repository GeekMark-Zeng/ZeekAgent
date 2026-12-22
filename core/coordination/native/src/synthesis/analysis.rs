//! Bind every delivered sentence to the frozen result passages selected in a
//! separate, read-only request. Neither response supplies file or report IDs.
use super::passages;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

pub const MISSING: &str = "synthesis_claim_bindings_incomplete";
pub const CITATION: &str = "invalid_synthesis_citation";
type Check<T> = Result<T, &'static str>;

#[derive(Clone, Copy, Deserialize, Serialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(deny_unknown_fields)]
struct Citation {
    source_number: usize,
    passage_number: usize,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Advice {
    status: String,
    summary: String,
    next_steps: Vec<String>,
    source_numbers: Vec<usize>,
    citations: Vec<Citation>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Support {
    claim_number: usize,
    citations: Vec<Citation>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Analysis {
    supported: bool,
    assessment: String,
    #[serde(default)]
    support: Vec<Support>,
    issue: Option<String>,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Outcome {
    Verified(Value),
    Bind(Value),
    Revise(String),
}

fn valid(s: &str) -> bool {
    !s.trim().is_empty() && !s.contains('\0') && s.chars().count() <= 16000
}

fn check(
    receipts: &[Value],
    positions: impl Iterator<Item = Citation>,
    require_all: bool,
) -> Check<()> {
    let mut covered = BTreeSet::new();
    for pos in positions {
        let Some(item) = pos
            .source_number
            .checked_sub(1)
            .and_then(|i| receipts.get(i))
        else {
            return Err(CITATION);
        };
        if pos.passage_number == 0
            || item["kind"] != "result"
            || pos.passage_number > passages(item["summary"].as_str().ok_or(CITATION)?).len()
        {
            return Err(CITATION);
        }
        covered.insert(pos.source_number);
    }
    if require_all && (covered.len() != receipts.len() || covered.is_empty()) {
        return Err("missing_decision_source");
    }
    Ok(())
}

pub fn validate(reports: &[Value], draft: &Value) -> Check<Vec<Value>> {
    let parsed: Advice = serde_json::from_value(draft.clone()).map_err(|_| "invalid_synthesis")?;
    if parsed.status != "answered" {
        return Err("insufficient_synthesis_evidence");
    }
    if !valid(&parsed.summary)
        || parsed.next_steps.iter().any(|t| !valid(t))
        || parsed.source_numbers.len() != reports.len()
        || parsed.source_numbers.into_iter().collect::<BTreeSet<_>>()
            != (1..=reports.len()).collect()
    {
        return Err("invalid_report_citation");
    }
    check(reports, parsed.citations.into_iter(), true)?;
    Ok(std::iter::once(parsed.summary)
        .chain(parsed.next_steps)
        .enumerate()
        .map(|(n, s)| json!({"number":n+1,"text":s}))
        .collect())
}

pub fn assess(
    reports: &[Value],
    draft: &Value,
    prior: &Value,
    review: Value,
    requirements: &Value,
    corrected: bool,
) -> Check<Outcome> {
    let claims = validate(reports, draft)?.len();
    let verdict: Analysis =
        serde_json::from_value(review).map_err(|_| "invalid_synthesis_review")?;
    if !valid(&verdict.assessment) {
        return Err("invalid_synthesis_review");
    }
    if !verdict.supported {
        let issue = match verdict.issue.as_deref() {
            None => "unsupported_synthesis_decision",
            Some("incorrect_fact") => "synthesis_incorrect_fact",
            Some("missing_requirement") => "synthesis_missing_requirement",
            Some("citation_mismatch") => "synthesis_unsupported_citation",
            Some("execution_scope") => "synthesis_execution_scope",
            Some("unsupported_action") => "synthesis_unsupported_action",
            _ => return Err("invalid_synthesis_review"),
        };
        if corrected || !prior.is_null() {
            return Err(issue);
        }
        return Ok(Outcome::Revise(verdict.assessment));
    }
    if verdict.issue.is_some() {
        return Err("invalid_synthesis_review");
    }
    let mut support: Vec<Support> = if prior.is_null() {
        vec![]
    } else {
        serde_json::from_value(prior["existing_support"].clone()).map_err(|_| MISSING)?
    };
    support.extend(verdict.support);
    let mut seen = BTreeSet::new();
    let mut refs = BTreeMap::<Citation, BTreeSet<usize>>::new();
    for entry in &support {
        let number = entry.claim_number;
        if number == 0 || number > claims || entry.citations.is_empty() {
            return Err(MISSING);
        }
        seen.insert(number);
        check(reports, entry.citations.iter().copied(), false)?;
        for key in &entry.citations {
            refs.entry(*key).or_default().insert(number);
        }
    }
    if seen.len() != claims {
        if !prior.is_null() {
            return Err(MISSING);
        }
        let missing: Vec<_> = (1..=claims).filter(|n| !seen.contains(n)).collect();
        return Ok(Outcome::Bind(
            json!({"missing_claim_numbers":missing,"existing_support":support}),
        ));
    }
    check(reports, refs.keys().copied(), true)?;
    let mut citations = vec![];
    for (index, numbers) in refs {
        let report = &reports[index.source_number - 1];
        let text = passages(report["summary"].as_str().ok_or(CITATION)?);
        let mut source = json!({});
        for key in [
            "id",
            "kind",
            "version",
            "digest",
            "workspace_id",
            "workspace_name",
            "task_id",
            "session_id",
            "run_id",
            "generation",
        ] {
            source[key] = report.get(key).ok_or(CITATION)?.clone();
        }
        citations.push(
            json!({"source":source,"quote":text[index.passage_number-1],"claim_numbers":numbers}),
        );
    }
    Ok(Outcome::Verified(
        json!({"status":"verified","requirements":requirements,
        "summary":draft["summary"],"next_steps":draft["next_steps"],"citations":citations}),
    ))
}
