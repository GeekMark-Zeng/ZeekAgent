//! Detect missing recovery checks and CLI relaunches before the first review.
//! A syntactic match can only suppress a reminder. It can never supply a
//! witness, determine correctness or remove any independent obligation.
use crate::{
    ExecutionOutput, Facts, Kind, Plan, Strategy, cli, command, javascript, measurement,
    receipts::{Index, Proof},
};
use regex::Regex;
use rustpython_ast::{CmpOp, Constant, Expr, Stmt, UnaryOp};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReadinessGap {
    Transition,
    CliRetries,
    Both,
    DistinctChecks {
        transition: bool,
        cli_retries: bool,
    },
    ExecutionChecks {
        transition: bool,
        cli_retries: bool,
        distinct: bool,
        measurement: bool,
        boundaries: bool,
        restart: bool,
    },
}

/// A readiness round can change test files. Carry the original required
/// CLI entry through the developer checkpoint without carrying any grant,
/// launch count, test result or assertion. Fresh receipts are always checked.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReadinessEntry {
    path: String,
    assignment: String,
}

impl ReadinessEntry {
    pub fn path(&self) -> &str {
        &self.path
    }

    pub fn valid(&self) -> bool {
        crate::path(&self.path)
            && suite_language(&self.path)
            && crate::hex_id(&self.assignment, "sha256:")
    }
}

impl Plan {
    /// If the launcher is not yet identified, ask for missing checks only
    /// when every candidate script is visible to the same developer.
    pub fn cli_check_readable(&self, allowed: impl Fn(&str) -> bool) -> bool {
        let current = |path: &str| {
            self.readable.contains(path)
                && self.snapshot.manifest.files.contains_key(path)
                && allowed(path)
        };
        match self.cli_entry.as_deref() {
            Some(path) => current(path),
            None => {
                self.permits_cli_inference()
                    && self
                        .cli_sources()
                        .iter()
                        .filter(|p| suite_language(p))
                        .all(|p| current(p))
            }
        }
    }

    pub fn readiness_entry(&self) -> Option<ReadinessEntry> {
        let path = self.cli_entry.as_ref()?;
        if !self.readable.contains(path) || !self.snapshot.manifest.files.contains_key(path) {
            return None;
        }
        let scope = &self.scope;
        let assignment = crate::digest(&serde_json::json!([
            "readiness-entry/1",
            scope.workspace_id,
            scope.session_id,
            scope.working_copy_id,
            scope.development_id,
            scope.run_id,
            scope.generation,
            self.developer,
            self.original,
            path
        ]));
        Some(ReadinessEntry {
            path: path.clone(),
            assignment,
        })
    }
}

#[derive(Default)]
pub struct MissingEvidence {
    pub transition: BTreeSet<String>,
    pub cli_retries: BTreeSet<String>,
    pub cli_restart: BTreeSet<String>,
    pub distinct_checks: BTreeSet<String>,
    pub measurements: BTreeSet<String>,
    pub cli_boundaries: BTreeSet<String>,
}

impl MissingEvidence {
    pub fn gap(&self) -> Option<ReadinessGap> {
        if !self.measurements.is_empty()
            || !self.cli_boundaries.is_empty()
            || !self.cli_restart.is_empty()
        {
            return Some(ReadinessGap::ExecutionChecks {
                transition: !self.transition.is_empty(),
                cli_retries: !self.cli_retries.is_empty(),
                distinct: !self.distinct_checks.is_empty(),
                measurement: !self.measurements.is_empty(),
                boundaries: !self.cli_boundaries.is_empty(),
                restart: !self.cli_restart.is_empty(),
            });
        }
        if !self.distinct_checks.is_empty() {
            return Some(ReadinessGap::DistinctChecks {
                transition: !self.transition.is_empty(),
                cli_retries: !self.cli_retries.is_empty(),
            });
        }
        match (self.transition.is_empty(), self.cli_retries.is_empty()) {
            (false, false) => Some(ReadinessGap::Both),
            (false, true) => Some(ReadinessGap::Transition),
            (true, false) => Some(ReadinessGap::CliRetries),
            (true, true) => None,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Check {
    Rejection,
    Observation,
}

fn is_false(expr: &Expr) -> bool {
    matches!(expr, Expr::Constant(c) if c.value == Constant::Bool(false))
}

fn assertion(expr: &Expr) -> Option<Check> {
    let Expr::Call(call) = expr else { return None };
    let Expr::Attribute(attr) = call.func.as_ref() else {
        return None;
    };
    let name = attr.attr.as_str();
    if !name.starts_with("assert") {
        return None;
    }
    if name.starts_with("assertRaises")
        || name == "assertFalse"
        || matches!(name, "assertEqual" | "assertIs") && call.args.iter().take(2).any(is_false)
    {
        Some(Check::Rejection)
    } else {
        Some(Check::Observation)
    }
}

// Recognize only direct exit-code comparisons on a named call result. A
// nonzero status is useful here only if a later invocation is checked for
// success. Diagnostics from the failed command cannot supply that second step.
fn exit_check(stmt: &Stmt) -> Option<(&str, bool)> {
    let (left, right, op) = match stmt {
        Stmt::Assert(a) => {
            let Expr::Compare(c) = a.test.as_ref() else {
                return None;
            };
            let ([op], [value]) = (&c.ops[..], &c.comparators[..]) else {
                return None;
            };
            (c.left.as_ref(), value, *op)
        }
        Stmt::Expr(e) => {
            let Expr::Call(call) = e.value.as_ref() else {
                return None;
            };
            let Expr::Attribute(method) = call.func.as_ref() else {
                return None;
            };
            if cli::name(&method.value) != Some("self") {
                return None;
            }
            let op = match method.attr.as_str() {
                "assertEqual" => CmpOp::Eq,
                "assertNotEqual" => CmpOp::NotEq,
                _ => return None,
            };
            (call.args.first()?, call.args.get(1)?, op)
        }
        _ => return None,
    };
    let (attribute, literal) = match (left, right) {
        (Expr::Attribute(a), Expr::Constant(c)) | (Expr::Constant(c), Expr::Attribute(a)) => (a, c),
        _ => return None,
    };
    let Constant::Int(number) = &literal.value else {
        return None;
    };
    if attribute.attr.as_str() != "returncode" {
        return None;
    }
    let success = match (op, u32::try_from(number).ok()?) {
        (CmpOp::Eq, code) => code == 0,
        (CmpOp::NotEq, 0) => false,
        _ => return None,
    };
    Some((cli::name(&attribute.value)?, success))
}

#[derive(Default)]
struct ExitSequence<'a> {
    calls: BTreeSet<&'a str>,
    rejected: bool,
}

impl<'a> ExitSequence<'a> {
    fn followed(&mut self, stmt: &'a Stmt) -> bool {
        match stmt {
            Stmt::Assign(a) => {
                if let [Expr::Name(target)] = &a.targets[..] {
                    let name = target.id.as_str();
                    self.calls.remove(name);
                    if matches!(a.value.as_ref(), Expr::Call(_)) {
                        self.calls.insert(name);
                    }
                } else {
                    self.calls.clear();
                }
            }
            Stmt::Assert(_) | Stmt::Expr(_) => {
                if let Some((name, success)) = exit_check(stmt)
                    && self.calls.contains(name)
                {
                    if success {
                        return self.rejected;
                    }
                    self.rejected = true;
                    self.calls.clear();
                }
            }
            // No conclusions about aliases, control flow or nested scopes.
            _ => *self = Self::default(),
        }
        false
    }
}

#[derive(Default)]
struct Shape {
    observed: bool,
    rejected: bool,
    followed: bool,
}

impl Shape {
    fn inspect(&mut self, body: &[Stmt]) {
        let mut exits = ExitSequence::default();
        for stmt in body {
            self.followed |= exits.followed(stmt);
            let check = match stmt {
                Stmt::Return(_) | Stmt::Raise(_) | Stmt::Break(_) | Stmt::Continue(_) => break,
                Stmt::Expr(e) => assertion(&e.value),
                Stmt::Assert(a) => Some(
                    if matches!(a.test.as_ref(),Expr::UnaryOp(e) if e.op==UnaryOp::Not) {
                        Check::Rejection
                    } else {
                        Check::Observation
                    },
                ),
                Stmt::With(w) => {
                    if w.items
                        .iter()
                        .any(|item| assertion(&item.context_expr) == Some(Check::Rejection))
                    {
                        // An assertion inside assertRaises is not a later observation.
                        Some(Check::Rejection)
                    } else {
                        self.inspect(&w.body);
                        None
                    }
                }
                // Never join a rejection in one branch to a check in another.
                Stmt::If(branch) => {
                    self.nested(&branch.body);
                    self.nested(&branch.orelse);
                    None
                }
                Stmt::For(loop_) => {
                    self.nested(&loop_.body);
                    None
                }
                _ => None,
            };
            if let Some(check) = check {
                self.observed = true;
                self.followed |= self.rejected && check == Check::Observation;
                self.rejected |= check == Check::Rejection;
            }
        }
    }

    fn nested(&mut self, body: &[Stmt]) {
        let mut inner = Self {
            rejected: self.rejected,
            ..Default::default()
        };
        inner.inspect(body);
        self.followed |= inner.followed;
        self.observed |= inner.observed;
    }
}

fn recovery(plan: &Plan) -> bool {
    static RECOVERY: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?i)\brecovery\b|\u6062\u590d").unwrap());
    plan.coverage.iter().any(|c| c.id == "failure_recovery")
        || plan.requires_independent
            && plan
                .passages
                .iter()
                .any(|p| p.requires_execution && RECOVERY.is_match(&p.text))
}

/// Return changed test files with observed assertions only when none of the
/// current executed tests contains both parts. A missing, stale, excessively
/// large or unsupported test record is not a reason to start another turn.
pub fn missing_transition(plan: &Plan, facts: &Facts) -> BTreeSet<String> {
    missing_evidence(plan, facts).transition
}

pub fn suite_language(path: &str) -> bool {
    matches!(
        path.rsplit_once('.'),
        Some((_, "py" | "mjs" | "cjs" | "js"))
    )
}

// Conditional dimensions can also be supported by source inspection.
// Browser assertions are counted by the formal reviewer on its own snapshot.
fn required_names(plan: &Plan, facts: &Facts) -> usize {
    if !plan.requires_independent
        || plan.coverage.iter().any(|item| item.browser_required)
        || facts
            .processes
            .iter()
            .any(|p| matches!(p.output, ExecutionOutput::Browser { .. }))
    {
        return 0;
    }
    plan.coverage
        .iter()
        .filter(|item| !item.inspection_allowed)
        .count()
}

/// Inspect the same authenticated, current command proofs used by assessment.
/// Only changed suites and measurement scripts can be proposed for further work.
pub fn missing_evidence(plan: &Plan, facts: &Facts) -> MissingEvidence {
    let mut missing = MissingEvidence::default();
    if !plan.automatic
        || plan.max_repairs == 0
        || !plan.isolated
        || !plan.requires_process
        || plan.observer != plan.developer
        || plan.developer.read_only
        || !plan.changed_paths.iter().any(|p| suite_language(p))
        || !facts.unresolved_failures.is_empty()
        || plan.validate().is_err()
    {
        return missing;
    }
    let required = required_names(plan, facts);
    let transition = recovery(plan);
    let relaunches = if !plan.requires_independent || !plan.cli_check_readable(|_| true) {
        0
    } else if !plan.keyed_retries().is_empty() {
        2
    } else if !plan.cli_restart_criteria().is_empty() {
        1
    } else {
        0
    };
    let relaunch_paths = if relaunches == 2 {
        &mut missing.cli_retries
    } else {
        &mut missing.cli_restart
    };
    let goal = plan.strategy == Strategy::Goal && plan.requires_independent;
    let measured = goal
        && plan
            .passages
            .iter()
            .any(|p| p.requires_execution && crate::Requirements::requests_measurement(&p.text));
    let boundaries = goal
        && plan.cli_entry.as_deref().is_some_and(javascript::script)
        && plan.criteria.iter().any(|c| c.kind == Kind::DataSemantics)
        && plan.cli_check_readable(|_| true);
    if !transition && relaunches == 0 && required < 2 && !measured && !boundaries {
        return missing;
    }
    let mut ids = Vec::new();
    let mut remaining = 4 * 1024 * 1024usize;
    for process in &facts.processes {
        let ExecutionOutput::Command {
            stderr,
            stdout,
            complete: true,
            ..
        } = &process.output
        else {
            continue;
        };
        if !process.successful()
            || (command::python_arguments(process).is_none()
                && command::NodeRunner::parse(process).is_none()
                && (required < 2 || command::NodeRunner::explicit_suite(process).is_none())
                && !(measured
                    && process.arguments["program"] == "node"
                    && measurement::script_path(&process.arguments).is_some()))
        {
            continue;
        }
        // Bound aggregate work across repeated validations. Do not inspect a
        // prefix of an oversized set, since a later receipt may fill the gap.
        if ids.len() == 16 || stdout.len() + stderr.len() > remaining {
            return missing;
        }
        remaining -= stdout.len() + stderr.len();
        if let Some(manifest) = plan.snapshot.manifest.project(&process.input_paths) {
            for path in manifest.files.keys().filter(|s| suite_language(s)) {
                let size = facts.sources.get(path).map_or(0, String::len);
                if size > remaining {
                    return missing;
                }
                remaining -= size;
            }
        }
        ids.push(process.process_id.as_str());
    }
    if ids.is_empty() {
        return missing;
    }
    let index = Index::build(plan, facts, &ids);
    let mut methods = BTreeMap::<&str, BTreeSet<(&str, &str)>>::new();
    let mut followed = false;
    let mut distinct = BTreeSet::new();
    let mut relaunched = BTreeSet::new();
    let mut cli_checks = BTreeSet::new();
    let mut covered_measurements = BTreeSet::new();
    for process in &facts.processes {
        let Ok(record) = index.get(&process.process_id) else {
            continue;
        };
        let Proof::Command(tests) = &record.proof else {
            continue;
        };
        // A measured script is evidence of timing, never a named test by
        // itself. Only a current authenticated observation can trigger advice.
        if measured
            && process.actor == plan.developer
            && let Some(path) = measurement::script_path(&process.arguments)
            && javascript::script(&path)
            && plan.changed_paths.contains(&path)
            && plan.cli_entry.as_ref() != Some(&path)
            && measurement::recorded_script(&record.inputs, facts, process, &path).is_some()
        {
            missing.measurements.insert(path);
        }
        // With zero recognized tests there is no source in TestIndex to
        // select. Use only the developer's explicit, verified suite input to
        // offer the existing one-shot reminder. Never grant a witness for it.
        if required >= 2
            && process.actor == plan.developer
            && tests.sources().next().is_none()
            && let Some(path) = command::NodeRunner::explicit_suite(process)
            && plan.cli_entry.as_ref() != Some(&path)
            && plan.changed_paths.contains(&path)
            && let Some(file) = record.inputs.files.get(&path)
            && facts
                .sources
                .get(&path)
                .is_some_and(|s| file.matches(s.as_bytes()))
        {
            missing.distinct_checks.insert(path);
        }
        for (path, canonical) in tests.sources() {
            if measured {
                covered_measurements.insert(path);
            }
            if boundaries
                && process.actor == plan.developer
                && javascript::script(path)
                && plan.changed_paths.contains(path)
                && plan.cli_entry.as_deref() != Some(path)
                && let Some(test) = tests.get(path, canonical)
            {
                missing.cli_boundaries.insert(path.to_owned());
                if test.launches > 0 {
                    cli_checks.insert((path, tests.witness_name(test)));
                }
            }
            // A different discovery root or a repeated run never creates
            // a second method. Two separate single launches do not add up.
            if (relaunched.len() < relaunches || distinct.len() < required)
                && let Some(test) = tests.get(path, canonical)
            {
                let key = (path, tests.witness_name(test));
                if relaunches > 0 && test.launches >= 2 {
                    relaunched.insert(key);
                }
                if required >= 2 && distinct.len() < required {
                    distinct.insert(key);
                    if plan.changed_paths.contains(path) && plan.readable.contains(path) {
                        missing.distinct_checks.insert(path.to_owned());
                    }
                }
            }
            if !suite_language(path) || !plan.changed_paths.contains(path) {
                continue;
            }
            if relaunches > 0 && process.actor == plan.developer {
                relaunch_paths.insert(path.to_owned());
            }
            if !transition {
                continue;
            }
            if let Some((checked, complete)) = tests.node_check(path, canonical) {
                followed |= complete;
                if checked {
                    missing.transition.insert(path.to_owned());
                }
                continue;
            }
            let mut parts = canonical.rsplit('.');
            if let (Some(method), Some(class)) = (parts.next(), parts.next()) {
                methods.entry(path).or_default().insert((class, method));
            }
        }
    }
    missing
        .measurements
        .retain(|path| !covered_measurements.contains(path.as_str()));
    if cli_checks.len() >= 2 {
        missing.cli_boundaries.clear();
    }
    if distinct.len() >= required {
        missing.distinct_checks.clear();
    }
    if relaunched.len() >= relaunches {
        relaunch_paths.clear();
    }
    // A newly written document changes the closed directory digest. A
    // preceding suite may still reveal a missing check, never satisfy one.
    // Re-bind through the normal index so no receipt, output or permission
    // checks are bypassed. Only inspect a wholly unchanged earlier tree.
    if relaunched.len() < relaunches && relaunch_paths.is_empty() {
        remind_after_documentation(plan, facts, &index, &ids, relaunch_paths);
    }
    if followed {
        missing.transition.clear();
        return missing;
    }
    for (path, selected) in methods {
        let Some(suite) = facts.sources.get(path).and_then(|s| cli::parse(s)) else {
            continue;
        };
        for stmt in &suite {
            let Stmt::ClassDef(class) = stmt else {
                continue;
            };
            for member in &class.body {
                let Stmt::FunctionDef(f) = member else {
                    continue;
                };
                if !selected.contains(&(class.name.as_str(), f.name.as_str())) {
                    continue;
                }
                let mut shape = Shape::default();
                shape.inspect(&f.body);
                if shape.followed {
                    missing.transition.clear();
                    return missing;
                }
                if shape.observed {
                    missing.transition.insert(path.to_owned());
                }
            }
        }
    }
    missing
}

fn remind_after_documentation(
    plan: &Plan,
    facts: &Facts,
    index: &Index<'_>,
    ids: &[&str],
    relaunch_paths: &mut BTreeSet<String>,
) {
    let stale: Vec<_> = facts
        .processes
        .iter()
        .filter(|p| {
            p.actor == plan.developer
                && ids.contains(&p.process_id.as_str())
                && matches!(index.get(&p.process_id), Err(crate::Issue::Inputs))
        })
        .map(|p| p.process_id.as_str())
        .collect();
    if stale.is_empty() {
        return;
    }
    let mut earlier = plan.clone();
    earlier.snapshot.manifest.files.retain(|path, _| {
        !path.ends_with(".md")
            || !plan.changed_paths.contains(path)
            || plan.previous_versions.contains_key(path)
            || !plan.readable.contains(path)
    });
    if earlier.snapshot.manifest.files.len() == plan.snapshot.manifest.files.len() {
        return;
    }
    let previous = Index::build(&earlier, facts, &stale);
    for id in stale {
        let Ok(record) = previous.get(id) else {
            continue;
        };
        if let Proof::Command(tests) = &record.proof {
            for (path, _) in tests.sources() {
                if suite_language(path) && plan.changed_paths.contains(path) {
                    relaunch_paths.insert(path.to_owned());
                }
            }
        }
    }
}
