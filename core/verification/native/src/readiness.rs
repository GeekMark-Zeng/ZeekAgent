//! Detect a missing rejection/observation pair before the first review.
//! A syntactic match can only suppress a reminder. It can never supply a
//! witness, determine correctness or remove any independent obligation.
use crate::{
    ExecutionOutput, Facts, Plan, cli, command,
    receipts::{Index, Proof},
};
use regex::Regex;
use rustpython_ast::{Constant, Expr, Stmt, UnaryOp};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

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

#[derive(Default)]
struct Shape {
    observed: bool,
    rejected: bool,
    followed: bool,
}

impl Shape {
    fn inspect(&mut self, body: &[Stmt]) {
        for stmt in body {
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

fn relevant(plan: &Plan) -> bool {
    static RECOVERY: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?i)\brecovery\b|\u6062\u590d").unwrap());
    plan.automatic
        && plan.max_repairs > 0
        && plan.isolated
        && plan.requires_process
        && plan.observer == plan.developer
        && !plan.developer.read_only
        && plan.changed_paths.iter().any(|p| p.ends_with(".py"))
        && (plan.coverage.iter().any(|c| c.id == "failure_recovery")
            || plan.requires_independent
                && plan
                    .passages
                    .iter()
                    .any(|p| p.requires_execution && RECOVERY.is_match(&p.text)))
}

/// Return changed test files with observed assertions only when none of the
/// current executed tests contains both parts. A missing, stale, excessively
/// large or unsupported test record is not a reason to start another turn.
pub fn missing_transition(plan: &Plan, facts: &Facts) -> BTreeSet<String> {
    if !relevant(plan) || !facts.unresolved_failures.is_empty() || plan.validate().is_err() {
        return BTreeSet::new();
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
        if !process.successful() || command::python_arguments(process).is_none() {
            continue;
        }
        // Bound aggregate work across repeated validations. Do not inspect a
        // prefix of an oversized set, since a later receipt may fill the gap.
        if ids.len() == 16 || stdout.len() + stderr.len() > remaining {
            return BTreeSet::new();
        }
        remaining -= stdout.len() + stderr.len();
        if let Some(manifest) = plan.snapshot.manifest.project(&process.input_paths) {
            for path in manifest.files.keys().filter(|s| s.ends_with(".py")) {
                let size = facts.sources.get(path).map_or(0, String::len);
                if size > remaining {
                    return BTreeSet::new();
                }
                remaining -= size;
            }
        }
        ids.push(process.process_id.as_str());
    }
    if ids.is_empty() {
        return BTreeSet::new();
    }
    let index = Index::build(plan, facts, &ids);
    let mut methods = BTreeMap::<&str, BTreeSet<(&str, &str)>>::new();
    for id in ids {
        let Ok(record) = index.get(id) else { continue };
        let Proof::Command(tests) = &record.proof else {
            continue;
        };
        for (path, canonical) in tests.sources() {
            if !path.ends_with(".py") || !plan.changed_paths.contains(path) {
                continue;
            }
            let mut parts = canonical.rsplit('.');
            if let (Some(method), Some(class)) = (parts.next(), parts.next()) {
                methods.entry(path).or_default().insert((class, method));
            }
        }
    }
    let mut files = BTreeSet::new();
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
                    return BTreeSet::new();
                }
                if shape.observed {
                    files.insert(path.to_owned());
                }
            }
        }
    }
    files
}
