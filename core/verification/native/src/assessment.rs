//! Validate externally proposed conclusions against server-observed facts.
//! Coverage replay has a separate return type and can never sign an acceptance.
use crate::{
    Citation, Criterion, ExecutionOutput, Facts, Kind, Plan, Result, Role, SourceBinding, Viewport,
    digest,
    inspection::{Pages, handwritten, observations},
    receipts::{Index, Proof},
    report::normalize,
};
use regex::Regex;
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;
mod configured;
mod dependencies;
pub use configured::ProjectCommand;

#[derive(Debug, Clone, Copy, Eq, PartialEq, Ord, PartialOrd, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Passed,
    Blocked,
    Stale,
    Failed,
}

#[derive(Debug, Clone, Copy, Eq, PartialEq, Ord, PartialOrd, Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Issue {
    Original,
    Owner,
    Permission,
    MissingRequirement,
    RenamedRequirement,
    Read,
    Receipt,
    Assertion,
    Duplicate,
    Inputs,
    Environment,
    Execution,
    Launch,
    Browser,
    Recovery,
    UncoveredChange,
    Regression,
    RegressionLimit,
    RemovalLimit,
    Independent,
    Blocked,
    Failure,
    Unknown,
}

impl Issue {
    fn level(self) -> Status {
        match self {
            Self::Failure => Status::Failed,
            Self::Permission | Self::Inputs | Self::Environment | Self::Owner => Status::Stale,
            _ => Status::Blocked,
        }
    }
}

#[derive(Clone, Debug, Serialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Witness {
    Method { path: String, name: String },
    Browser { process_id: String, step: usize },
}

#[derive(Clone, Debug, Serialize)]
pub struct Item {
    pub status: Status,
    pub requirement: String,
    pub criterion_id: Option<String>,
    pub coverage_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub obligation_id: Option<String>,
    #[serde(skip_serializing_if = "BTreeSet::is_empty")]
    pub removed_paths: BTreeSet<String>,
    pub evidence: String,
    pub dependency_paths: Vec<String>,
    pub process_ids: Vec<String>,
    pub assertions: BTreeSet<Witness>,
    pub citations: Vec<Citation>,
    pub issues: BTreeSet<Issue>,
}

impl Item {
    fn proposed(value: &Value) -> Self {
        let state = match value["status"].as_str() {
            Some("passed") => Status::Passed,
            Some("failed") => Status::Failed,
            _ => Status::Blocked,
        };
        let mut row = Self {
            status: state,
            requirement: value["requirement"].as_str().unwrap_or_default().into(),
            criterion_id: value["criterion_id"].as_str().map(String::from),
            coverage_id: value["coverage_id"].as_str().map(String::from),
            obligation_id: value["obligation_id"].as_str().map(String::from),
            removed_paths: BTreeSet::new(),
            evidence: value["evidence"].as_str().unwrap_or_default().into(),
            dependency_paths: words(&value["dependency_paths"]),
            process_ids: words(&value["process_ids"]),
            assertions: BTreeSet::new(),
            citations: Vec::new(),
            issues: BTreeSet::new(),
        };
        if state == Status::Failed {
            row.issue(Issue::Failure);
        }
        if state == Status::Blocked {
            row.issue(Issue::Blocked);
        }
        row
    }

    pub(crate) fn issue(&mut self, why: Issue) {
        self.status = self.status.max(why.level());
        self.issues.insert(why);
    }
}

fn words(value: &Value) -> Vec<String> {
    value
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|s| s.as_str().map(String::from))
        .collect()
}

#[derive(Clone, Debug, Serialize)]
pub struct CoverageReview {
    pub items: Vec<Item>,
    pub issues: BTreeSet<Issue>,
}

impl CoverageReview {
    pub fn passed(&self) -> usize {
        self.items
            .iter()
            .filter(|i| i.status == Status::Passed)
            .count()
    }
}

/// Only the live checker can produce this type. Imported JSON is read as
/// historical data, never deserialized into an authorized final judgement.
#[derive(Clone, Debug, Serialize)]
pub struct Assessment {
    pub status: Status,
    pub version: String,
    pub evidence_version: String,
    pub items: Vec<Item>,
    pub issues: BTreeSet<Issue>,
    pub source_bindings: Vec<SourceBinding>,
    pub harness_only: bool,
    pub original_report: Value,
    plan_id: String,
}

impl Assessment {
    pub fn matches(&self, plan: &Plan) -> bool {
        self.plan_id == digest(&json!(plan)) && self.version == self.calculate()
    }

    fn calculate(&self) -> String {
        digest(&json!([
            "assessment/1",
            self.plan_id,
            self.evidence_version,
            self.status,
            self.issues,
            self.items,
            self.source_bindings,
            self.original_report,
            self.harness_only
        ]))
    }

    pub fn reasons(&self) -> BTreeSet<Issue> {
        self.issues
            .iter()
            .copied()
            .chain(self.items.iter().flat_map(|i| i.issues.iter().copied()))
            .collect()
    }

    pub fn passed(&self) -> usize {
        self.items
            .iter()
            .filter(|i| i.status == Status::Passed)
            .count()
    }
}

fn grouped<'a>(
    plan: &Plan,
    index: &Index<'a>,
    row: &mut Item,
    value: &Value,
) -> (BTreeMap<String, BTreeSet<usize>>, BTreeMap<Witness, u8>) {
    let mut browser = BTreeMap::<String, BTreeSet<usize>>::new();
    let mut launches = BTreeMap::new();
    // A process reference may point to a directly labelled assertion. It is
    // usable only if the issued call and the authenticated, successful step
    // agree on one unique original passage. Never fill a supplied scenario.
    if value["scenario"].is_null()
        && plan
            .passages
            .iter()
            .filter(|p| p.text == row.requirement)
            .count()
            == 1
    {
        let mut matching = Vec::new();
        for id in &row.process_ids {
            if let Ok(execution) = index.get(id)
                && let Proof::Browser(proof) = &execution.proof
            {
                for step in proof.matching_steps(&row.requirement) {
                    matching.push((id.clone(), step));
                }
            }
        }
        if let [(id, step)] = matching.as_slice() {
            browser.entry(id.clone()).or_default().insert(*step);
            row.assertions.insert(Witness::Browser {
                process_id: id.clone(),
                step: *step,
            });
        }
    }
    for reference in value["scenario"]["assertions"]
        .as_array()
        .into_iter()
        .flatten()
    {
        let id = reference["process_id"].as_str().unwrap_or_default();
        let Ok(executed) = index.get(id) else {
            continue;
        };
        if let Some(step) = reference["browser_step"]
            .as_u64()
            .and_then(|n| usize::try_from(n).ok())
        {
            if let Proof::Browser(proof) = &executed.proof
                && proof.assertion(step)
            {
                browser.entry(id.into()).or_default().insert(step);
                row.assertions.insert(Witness::Browser {
                    process_id: id.into(),
                    step,
                });
            } else {
                row.issue(Issue::Assertion);
            }
            continue;
        }
        let path = reference["test_path"].as_str().unwrap_or_default();
        let name = reference["test_name"].as_str().unwrap_or_default();
        if let Proof::Command(proof) = &executed.proof
            && row.dependency_paths.iter().any(|p| p == path)
            && executed.inputs.files.contains_key(path)
            && let Some(test) = proof.get(path, name)
        {
            let witness = Witness::Method {
                path: path.into(),
                name: proof.witness_name(test).into(),
            };
            row.assertions.insert(witness.clone());
            let count = launches.entry(witness).or_insert(0u8);
            *count = (*count).max(test.launches);
        } else {
            row.issue(Issue::Assertion);
        }
    }
    (browser, launches)
}

fn touch(c: &Criterion) -> bool {
    static TOUCH: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)\btouch[- ]?screen\b|\btouch (?:input|interaction|controls?|gestures?|taps?|support)\b",
        r"|\b(?:by|via|using|with) touch\b|\bsupports? touch(?:\s|[.,;:!?]|$)|\u89e6(?:\u5c4f|\u63a7|\u6478)"
    )).unwrap()
    });
    static EXCLUDED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
        r"(?i)\b(?:no|without|not(?: require| support)?)\s+$|(?:\u65e0\u9700|\u4e0d(?:\u9700\u8981|\u8981\u6c42|\u652f\u6301))\s*$"
    ).unwrap()
    });
    c.kind == Kind::Touch
        || c.kind == Kind::Behavior
            && TOUCH
                .find_iter(&c.requirement)
                .any(|found| !EXCLUDED.is_match(&c.requirement[..found.start()]))
}

fn restart(c: &Criterion) -> bool {
    static HINT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)\u91cd\u542f\u540e|\u8de8\u8fdb\u7a0b\u91cd\u542f",
        r"|\b(?:after|across|survives?)\s+(?:an? |the )?(?:(?:process|CLI|application) )?restarts?\b"
    )).unwrap()
    });
    c.kind == Kind::Behavior
        && c.viewport == Viewport::Any
        && c.persistent
        && !touch(c)
        && HINT.is_match(&c.requirement)
}

fn needs_two_assertions(c: &Criterion, repeated: bool) -> bool {
    c.kind == Kind::DataSemantics
        || repeated
        || c.persistent && (touch(c) || c.viewport != Viewport::Any)
}

impl Plan {
    /// A persistent CLI scenario needs two launches in the same named test.
    /// Use the formal predicate for both advance notices and review metadata.
    pub fn cli_restart_criteria(&self) -> BTreeSet<&str> {
        if !self.requires_cli_launch() {
            return BTreeSet::new();
        }
        self.criteria
            .iter()
            .filter(|c| restart(c))
            .map(|c| c.id.as_str())
            .collect()
    }

    /// Disclose exceptions to the single-witness rule without modifying the
    /// sealed criteria or granting credit for an unexamined reference.
    pub fn assertion_minima(&self) -> BTreeMap<&str, usize> {
        let retries = self.keyed_retries();
        self.criteria
            .iter()
            .filter(|c| needs_two_assertions(c, retries.contains(&c.id)))
            .map(|c| (c.id.as_str(), 2))
            .collect()
    }
}

struct Evidence<'a, 'b> {
    plan: &'a Plan,
    index: &'a Index<'b>,
    keyed_retries: BTreeSet<String>,
    cli_required: bool,
    pages: Option<&'a Pages<'b>>,
}

impl Evidence<'_, '_> {
    fn examine(&self, row: &mut Item, value: &Value, criterion: Option<&Criterion>) {
        if row.status != Status::Passed {
            return;
        }
        let plan = self.plan;
        let inspection = value["evidence_kind"] == "inspection";
        let policy = plan
            .coverage
            .iter()
            .find(|c| Some(&c.id) == row.coverage_id.as_ref());
        if row.coverage_id.is_some() && policy.is_none() {
            row.issue(Issue::MissingRequirement);
        }
        if row.dependency_paths.is_empty() {
            row.issue(Issue::Read);
        }
        for path in row.dependency_paths.clone() {
            if !plan.snapshot.manifest.contains(&path) {
                row.issue(Issue::Inputs);
            } else if !plan.readable.contains(&path) {
                row.issue(Issue::Permission);
            } else if inspection
                && let Some(pages) = self.pages
                && !pages.observed(&path)
            {
                row.issue(if pages.stale(&path) {
                    Issue::Inputs
                } else {
                    Issue::Read
                });
            }
        }
        if inspection {
            if criterion.is_some_and(|c| c.kind != Kind::Documentation)
                || policy.is_some_and(|c| !c.inspection_allowed || c.id == "saved_backup_recovery")
                || value["scenario"].is_object()
                || !row.process_ids.is_empty()
                || (self.pages.is_some()
                    && row.citations.is_empty()
                    && (handwritten(&row.evidence)
                        || plan.observer.read_only
                            && !plan.requires_process
                            && !plan.passages.is_empty()))
            {
                row.issue(Issue::Read);
            }
            return;
        }
        if row.process_ids.is_empty()
            && (plan.requires_process || criterion.is_some() || policy.is_some())
        {
            row.issue(Issue::Execution);
        }
        let mut proved = BTreeSet::new();
        for id in row.process_ids.clone() {
            match self.index.get(&id) {
                Err(reason) => row.issue(reason),
                Ok(proof) => {
                    if proof
                        .inputs
                        .files
                        .keys()
                        .all(|p| !row.dependency_paths.iter().any(|d| crate::covers(d, p)))
                    {
                        row.issue(Issue::Inputs);
                    }
                    proved.extend(
                        row.dependency_paths
                            .iter()
                            .filter(|p| proof.inputs.contains(p))
                            .cloned(),
                    );
                }
            }
        }
        // Top-level paths and report text are not witnesses. A file outside
        // the frozen process inputs needs its own confirmed read.
        if let Some(pages) = self.pages
            && row
                .dependency_paths
                .iter()
                .any(|p| !proved.contains(p) && !pages.observed(p))
        {
            row.issue(Issue::Read);
        }
        let (browser, launches) = grouped(plan, self.index, row, value);
        if row.assertions.is_empty()
            && (criterion.is_some()
                || policy.is_some()
                || value["scenario"].is_object()
                || value["obligation_id"].is_string())
        {
            row.issue(Issue::Assertion);
        }
        if let Some(needed) = policy
            && needed.browser_required
        {
            if needed.id == "saved_backup_recovery" {
                if !browser.iter().any(|(id,steps)| matches!(self.index.get(id),
                    Ok(record) if matches!(&record.proof,Proof::Browser(proof) if proof.recovery(steps)))) {
                    row.issue(Issue::Recovery);
                }
            } else if !launches.is_empty()
                || browser.is_empty()
                || browser.iter().any(|(id, steps)| {
                    !matches!(self.index.get(id),Ok(record) if matches!(&record.proof,
                    Proof::Browser(proof) if steps.iter().all(|&i|proof.transition(i))))
                })
            {
                row.issue(Issue::Browser);
            }
        }
        let Some(c) = criterion else {
            return;
        };
        if c.kind == Kind::Documentation {
            row.issue(Issue::Read);
            return;
        }
        let tapped = touch(c);
        let repeated = self.keyed_retries.contains(&c.id);
        if row.assertions.len() < 2 && needs_two_assertions(c, repeated) {
            row.issue(Issue::Duplicate);
        }
        let cli = plan
            .cli_entry
            .as_ref()
            .is_some_and(|entry| row.dependency_paths.contains(entry));
        let minimum = if c.persistent || repeated { 2 } else { 1 };
        let launched = launches.values().filter(|&&count| count >= minimum).count();
        if repeated && self.cli_required && (!cli || launched < 2) {
            row.issue(Issue::Launch);
        }
        if restart(c) && self.cli_required {
            if !cli || launched == 0 {
                row.issue(Issue::Launch);
            }
            return;
        }
        if cli
            && c.viewport == Viewport::Any
            && matches!(c.kind, Kind::Editing | Kind::Transaction)
            && launched > 0
        {
            return;
        }
        if (tapped
            || c.viewport != Viewport::Any
            || matches!(
                c.kind,
                Kind::Rendered
                    | Kind::Keyboard
                    | Kind::Navigation
                    | Kind::Editing
                    | Kind::Transaction
                    | Kind::Appearance
                    | Kind::BackupRestore
            ))
            && !browser.iter().any(|(id, steps)| {
                matches!(self.index.get(id),Ok(record)
                if matches!(&record.proof,Proof::Browser(proof)
                    if proof.meets(c,steps,tapped,plan.post_recovery_write.contains(&c.id))))
            })
        {
            row.issue(if cli && browser.is_empty() {
                Issue::Launch
            } else {
                Issue::Browser
            });
        }
    }
}

// Assign a different validated assertion to each required coverage dimension.
// Sharing supporting evidence is allowed. Greedy assignment alone can reject a
// report that has a complete matching.
fn assign(
    index: usize,
    items: &[Item],
    seen: &mut BTreeSet<Witness>,
    used: &mut BTreeMap<Witness, usize>,
) -> bool {
    for key in &items[index].assertions {
        if !seen.insert(key.clone()) {
            continue;
        }
        if used
            .get(key)
            .copied()
            .is_none_or(|previous| assign(previous, items, seen, used))
        {
            used.insert(key.clone(), index);
            return true;
        }
    }
    false
}

fn paired(matches: &[usize], criteria: &BTreeMap<usize, &Criterion>) -> bool {
    let [a, b] = matches else {
        return false;
    };
    let (Some(first), Some(second)) = (criteria.get(a), criteria.get(b)) else {
        return false;
    };
    let (desk, phone) = if first.viewport == Viewport::Desktop {
        (first, second)
    } else {
        (second, first)
    };
    desk.viewport == Viewport::Desktop
        && phone.viewport == Viewport::Narrow
        && desk.kind == phone.kind
        && desk.persistent == phone.persistent
        && desk
            .requirement
            .strip_suffix(" [Viewport: desktop, at least 768 CSS px.]")
            .is_some_and(|t| {
                phone
                    .requirement
                    .strip_suffix(" [Viewport: narrow, at most 480 CSS px.]")
                    == Some(t)
            })
}

fn evaluate(
    plan: &Plan,
    facts: &Facts,
    report: &Value,
    pages: Option<&Pages<'_>>,
    mut citations: BTreeMap<usize, Vec<Citation>>,
) -> CoverageReview {
    let ids = report["process_ids"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect::<Vec<_>>();
    let index = Index::build(plan, facts, &ids);
    let gate = Evidence {
        keyed_retries: plan.keyed_retries(),
        cli_required: plan.requires_cli_launch(),
        plan,
        index: &index,
        pages,
    };
    let mut issues = BTreeSet::new();
    let empty = Vec::new();
    let raw = report["acceptance_items"].as_array().unwrap_or(&empty);
    let mut items: Vec<_> = raw.iter().map(Item::proposed).collect();
    let mut criteria = BTreeMap::new();
    for required in &plan.criteria {
        let matches = items
            .iter()
            .enumerate()
            .filter_map(|(i, row)| {
                (row.criterion_id.as_ref() == Some(&required.id)
                    || row.criterion_id.is_none() && row.requirement == required.requirement)
                    .then_some(i)
            })
            .collect::<Vec<_>>();
        if matches.is_empty() {
            issues.insert(Issue::MissingRequirement);
        }
        for &i in &matches {
            if matches.len() != 1
                || items[i].requirement != required.requirement
                || criteria.insert(i, required).is_some()
            {
                items[i].issue(Issue::RenamedRequirement);
            }
        }
    }
    let mut assigned = Vec::new();
    for coverage in &plan.coverage {
        let positions = items
            .iter()
            .enumerate()
            .filter_map(|(i, item)| (item.coverage_id.as_ref() == Some(&coverage.id)).then_some(i))
            .collect::<Vec<_>>();
        if positions.is_empty() {
            issues.insert(Issue::MissingRequirement);
        }
        if positions.len() > 1 && !paired(&positions, &criteria) {
            for &i in &positions {
                items[i].issue(Issue::Duplicate);
            }
        }
        assigned.extend(positions);
    }
    for (i, row) in items.iter_mut().enumerate() {
        row.citations = citations.remove(&i).unwrap_or_default();
        if pages.is_some()
            && !criteria.contains_key(&i)
            && let Some(key) = &row.criterion_id
            && !plan
                .passages
                .iter()
                .any(|p| p.criterion_id() == *key && p.text == row.requirement)
        {
            row.issue(Issue::RenamedRequirement);
        }
        gate.examine(row, &raw[i], criteria.get(&i).copied());
    }
    let mut used = BTreeMap::new();
    for i in assigned {
        if items[i].status == Status::Passed
            && raw[i]["evidence_kind"] != "inspection"
            && !assign(i, &items, &mut BTreeSet::new(), &mut used)
        {
            items[i].issue(Issue::Duplicate);
        }
    }
    if report["status"] == "passed" {
        for id in ids {
            if let Err(reason) = index.get(id) {
                issues.insert(reason);
            }
        }
    }
    crate::regression::enforce(plan, &index, &mut items, &mut issues);
    CoverageReview { items, issues }
}

/// This only recalculates behavior coverage for an archived report. It never
/// authorizes delivery, alters a historical verdict or creates an Assessment.
pub fn replay_coverage(plan: &Plan, facts: &Facts, report: Value) -> Result<CoverageReview> {
    plan.validate()?;
    let (report, _) = normalize(plan, report)?;
    Ok(evaluate(plan, facts, &report, None, BTreeMap::new()))
}

pub fn assess(plan: &Plan, facts: &Facts, mut report: Value) -> Result<Assessment> {
    crate::report::expand_requirements(plan, &mut report)?;
    let needs_index = report["acceptance_items"].as_array().is_some_and(|items| {
        items.len() <= 64
            && items.iter().any(|row| {
                row["scenario"]["assertions"]
                    .as_array()
                    .is_some_and(|refs| {
                        refs.len() <= 32
                            && (row.get("process_ids").is_none()
                                || report.get("process_ids").is_none()
                                || refs.iter().any(|r| {
                                    r.get("process_id").is_none()
                                        || r.get("test_name").is_some()
                                            && r.get("test_path").is_none()
                                }))
                    })
            })
    });
    let mut report = if needs_index {
        let catalog = crate::AssertionCatalog::observe(plan, facts, true);
        let report = if plan.isolated
            && plan.requires_process
            && plan.observer.independent_of(&plan.developer)
        {
            catalog.review_proposal(report)
        } else {
            report
        };
        catalog.expand(report)
    } else {
        report
    };
    dependencies::bind(plan, facts, &mut report);
    assess_explicit(plan, facts, report)
}

/// Assess a full report without resolving shorthand selected by a model.
pub fn assess_explicit(plan: &Plan, facts: &Facts, report: Value) -> Result<Assessment> {
    plan.validate()?;
    if plan.passages.is_empty() && plan.criteria.is_empty() && plan.coverage.is_empty() {
        return Err(crate::Error::Plan);
    }
    let pages = Pages::collect(plan, facts)?;
    let (mut candidate, citations) = if report.get("observations").is_some()
        || report.get("finding").is_some()
        || report.get("citations").is_some()
    {
        observations(plan, &pages, report)?
    } else {
        (report, BTreeMap::new())
    };
    let removals = crate::removals::take(&mut candidate)?;
    let (report, bindings) = normalize(plan, candidate)?;
    let CoverageReview {
        mut items,
        mut issues,
    } = evaluate(plan, facts, &report, Some(&pages), citations);
    if facts
        .processes
        .iter()
        .any(|p| p.scope == plan.scope && !p.completed && !p.reconciled)
    {
        issues.insert(Issue::Unknown);
    }
    let affected = words(&report["affected_paths"])
        .into_iter()
        .collect::<BTreeSet<_>>();
    let ordinary = plan.removed_files();
    let confirmed =
        crate::removals::verify(plan, &ordinary, &bindings, &affected, &mut items, removals);
    let replacements = crate::regression::replaced_deletions(plan, &items);
    if words(&report["dependency_paths"])
        .iter()
        .any(|p| !plan.readable.contains(p))
        || affected.iter().any(|p| {
            !plan.readable.contains(p)
                && !ordinary.contains_key(p.as_str())
                && !replacements.contains(p.as_str())
        })
    {
        issues.insert(Issue::Permission);
    }
    if plan.observer.role == Role::Developer {
        if plan.observer != plan.developer {
            issues.insert(Issue::Owner);
        }
        if plan.independent_required() {
            issues.insert(Issue::Independent);
        }
    } else if !plan.observer.independent_of(&plan.developer)
        || plan.observer.role == Role::FinalReviewer
            && (plan.strategy == crate::Strategy::Goal || !plan.isolated || !plan.automatic)
    {
        issues.insert(Issue::Owner);
    }
    if items.is_empty() {
        issues.insert(Issue::MissingRequirement);
    }
    if !facts.unresolved_failures.is_empty() {
        issues.insert(Issue::Failure);
    }
    if report["status"] == "failed" {
        issues.insert(Issue::Failure);
    } else if report["status"] != "passed" {
        issues.insert(Issue::Blocked);
    }
    let mut witnessed = false;
    for (binding, passage) in bindings.iter().zip(&plan.passages) {
        if binding.observations.is_empty()
            || binding
                .observations
                .iter()
                .any(|&i| items[i].status != Status::Passed)
            || passage.requires_execution
                && !binding
                    .observations
                    .iter()
                    .any(|&i| !items[i].assertions.is_empty())
        {
            issues.insert(Issue::Original);
        }
    }
    for item in &items {
        witnessed |= !item.assertions.is_empty();
    }
    if plan.requires_process && !witnessed {
        issues.insert(Issue::Assertion);
    }
    if plan.changed_paths.iter().any(|p| {
        if !plan.snapshot.manifest.files.contains_key(p) {
            return !affected.contains(p)
                || (!replacements.contains(p.as_str()) && !confirmed.contains(p));
        }
        !items.iter().any(|item| {
            item.status == Status::Passed
                && item.dependency_paths.iter().any(|d| crate::covers(d, p))
        })
    }) {
        issues.insert(Issue::UncoveredChange);
    }
    let status = items
        .iter()
        .map(|i| i.status)
        .chain(issues.iter().map(|i| i.level()))
        .max()
        .unwrap_or(Status::Blocked);
    let failures = report["acceptance_items"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|i| i["status"] == "failed")
        .collect::<Vec<_>>();
    let harness_only = facts.unresolved_failures.is_empty()
        && !failures.is_empty()
        && failures
            .iter()
            .all(|i| i["failure_origin"] == "test_harness");
    let mut observations = facts
        .processes
        .iter()
        .map(|p| {
            let parsed = match &p.output {
                ExecutionOutput::Command {
                    stderr_digest,
                    stdout_digest,
                    ..
                } => json!([stderr_digest, stdout_digest]),
                ExecutionOutput::Browser { report_digest, .. } => json!([report_digest]),
            };
            digest(&json!([
                p.arguments,
                p.input_digest,
                p.environment_digest,
                p.completed,
                p.exit_code,
                parsed
            ]))
        })
        .collect::<BTreeSet<_>>();
    observations.extend(
        facts
            .reads
            .iter()
            .filter(|r| {
                r.paired_success
                    && r.actor == plan.observer
                    && r.scope == plan.scope
                    && facts.authorized.contains(&r.operation_id)
                    && pages.observed(&r.path)
            })
            .map(|r| digest(&json!([r.path, r.digest, r.start_line, r.text]))),
    );
    let evidence_version = plan.evidence_key(&json!([
        plan.scope,
        plan.snapshot.manifest.digest(),
        plan.snapshot.capture_digest,
        plan.snapshot.policy_digest,
        plan.snapshot.environment_digest,
        plan.criteria,
        plan.coverage,
        plan.passages,
        observations
    ]));
    let mut result = Assessment {
        status,
        version: String::new(),
        evidence_version,
        items,
        issues,
        source_bindings: bindings,
        harness_only,
        original_report: report,
        plan_id: digest(&json!(plan)),
    };
    result.version = result.calculate();
    Ok(result)
}
