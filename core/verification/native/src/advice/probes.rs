//! Bounded examples for conversions, error handling and decoded data flow.
//! The only values derived from project text are numeric limits and field widths.
use super::{
    Probe,
    shapes::{Bindings, Flow},
};
use crate::cli::{literal, name};
use rustpython_ast::{
    self as ast, CmpOp as Op, Constant, Expr, ExprContext, Ranged, Stmt, UnaryOp, Visitor,
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

fn tail(expr: &Expr) -> Option<&str> {
    match expr {
        Expr::Attribute(a) => Some(a.attr.as_str()),
        _ => name(expr),
    }
}

fn integer(n: &Expr) -> Option<i64> {
    let (n, sign) = match n {
        Expr::UnaryOp(v) if v.op == UnaryOp::USub => (&*v.operand, -1),
        other => (other, 1),
    };
    let Expr::Constant(c) = n else { return None };
    let Constant::Int(value) = &c.value else {
        return None;
    };
    if value.bits() >= 54 {
        return None;
    }
    i64::try_from(value).ok().map(|i| sign * i)
}

fn edges(c: &ast::ExprCompare) -> Option<BTreeSet<i64>> {
    let [middle, right] = c.comparators.as_slice() else {
        return None;
    };
    name(middle)?;
    let (low, high, first, last) = match c.ops.as_slice() {
        [a @ (Op::Lt | Op::LtE), b @ (Op::Lt | Op::LtE)] => {
            (integer(&c.left)?, integer(right)?, a, b)
        }
        [a @ (Op::Gt | Op::GtE), b @ (Op::Gt | Op::GtE)] => {
            (integer(right)?, integer(&c.left)?, b, a)
        }
        _ => return None,
    };
    let low = low + i64::from(matches!(first, Op::Lt | Op::Gt));
    let high = high - i64::from(matches!(last, Op::Lt | Op::Gt));
    (low <= high).then(|| BTreeSet::from([low - 1, low, high, high + 1]))
}

// Recognize only flat numeric fields. Never compile project regexes.
fn digits(text: &str) -> Option<Value> {
    if text.len() > 128 {
        return None;
    }
    let text = text.strip_prefix('^').unwrap_or(text);
    let mut rest = text.strip_suffix('$').unwrap_or(text);
    let mut token = String::new();
    while !rest.is_empty() {
        if let Some(field) = rest.strip_prefix(r"\d") {
            let count = if let Some(field) = field.strip_prefix('{') {
                let (count, tail) = field.split_once('}')?;
                if count.len() > 2 || !count.bytes().all(|c| c.is_ascii_digit()) {
                    return None;
                }
                rest = tail;
                count.parse::<usize>().ok()?
            } else {
                rest = field.strip_prefix(['+', '*']).unwrap_or(field);
                1
            };
            token.extend(std::iter::repeat_n('1', count));
        } else {
            let next = rest.chars().next()?;
            if !" T:/_-".contains(next) {
                return None;
            }
            token.push(next);
            rest = &rest[1..];
        }
        if token.len() > 48 {
            return None;
        }
    }
    token
        .contains('1')
        .then(|| json!([token, token.replacen('1', "\u{ff11}", 1)]))
}

fn dynamic(value: &Expr) -> bool {
    match value {
        Expr::Name(_) | Expr::Subscript(_) | Expr::Attribute(_) => true,
        Expr::Call(call) => {
            call.args.iter().any(dynamic)
                || matches!(&*call.func, Expr::Attribute(method) if dynamic(&method.value))
        }
        _ => false,
    }
}

// Expose pairs of distinct inputs, not a verdict on whether the caller wants to quantize them.
fn precision_pair(call: &ast::ExprCall, bindings: &Bindings) -> Option<Value> {
    if !call.keywords.is_empty() {
        return None;
    }
    let external = |value: &Expr| dynamic(value) && !bindings.internal(value);
    match (&*call.func, call.args.as_slice()) {
        (Expr::Attribute(a), [x]) if a.attr.as_str() == "fromisoformat" && external(x) => {
            match tail(&a.value) {
                Some("datetime") => Some(json!([
                    "2000-01-01T00:00:00.1234561+00:00",
                    "2000-01-01T00:00:00.1234569+00:00"
                ])),
                Some("time") => Some(json!(["00:00:00.1234561", "00:00:00.1234569"])),
                _ => None,
            }
        }
        (Expr::Name(f), [Expr::Call(inner)])
            if f.id.as_str() == "int"
                && name(&inner.func) == Some("float")
                && matches!(inner.args.as_slice(),[x] if external(x)) =>
        {
            Some(json!(["9007199254740992", "9007199254740993"]))
        }
        (Expr::Name(f), [value, digits]) if f.id.as_str() == "round" && external(value) => {
            let digits = integer(digits).filter(|n| (0..=9).contains(n))?;
            let zeros = "0".repeat(digits as usize);
            Some(json!([format!("1.{zeros}1"), format!("1.{zeros}2")]))
        }
        _ => None,
    }
}

pub(super) fn decoded(expr: &Expr) -> bool {
    matches!(expr, Expr::Call(c) if c.keywords.is_empty() && matches!(&*c.func,Expr::Attribute(a)
        if name(&a.value)==Some("json") && matches!(a.attr.as_str(),"load"|"loads")))
}

#[derive(Default, Clone, Copy)]
struct Caught {
    overflow: bool,
    missing: bool,
    wrong_type: bool,
    attribute: bool,
}

impl Caught {
    fn include(&mut self, kind: &Expr) {
        if let Expr::Tuple(t) = kind {
            for item in &t.elts {
                self.include(item)
            }
        } else {
            match name(kind) {
                Some("Exception" | "BaseException") => *self = Self::all(),
                Some("ArithmeticError" | "OverflowError") => self.overflow = true,
                Some("KeyError" | "LookupError") => self.missing = true,
                Some("TypeError") => self.wrong_type = true,
                Some("AttributeError") => self.attribute = true,
                _ => {}
            }
        }
    }
    fn all() -> Self {
        Self {
            overflow: true,
            missing: true,
            wrong_type: true,
            attribute: true,
        }
    }
}

struct Rethrow<'a> {
    error: Option<&'a str>,
    found: bool,
}

impl Visitor for Rethrow<'_> {
    fn visit_stmt_raise(&mut self, n: ast::StmtRaise) {
        self.found |= n.exc.is_none()
            || (self.error.is_some() && n.exc.as_deref().and_then(name) == self.error);
    }
}

enum Condition {
    Always,
    NotClosed(Option<String>),
    NotAscii(String),
    Integer(String),
    NonFinite,
    DateLimit,
    RawInput(String),
    Decoded(String),
}

#[derive(Default)]
struct Scope {
    bindings: Bindings,
    assigned: BTreeMap<String, u32>,
    decoded: BTreeMap<String, usize>,
    guarded: BTreeSet<String>,
    closed: BTreeSet<String>,
    returned: BTreeSet<String>,
    ascii: BTreeSet<String>,
    excludes_bool: BTreeSet<String>,
    methods: BTreeSet<String>,
    comparisons: bool,
    protected: Caught,
    arithmetic: BTreeSet<usize>,
    candidates: Vec<(Condition, Probe)>,
}

impl Scope {
    fn matches(&self, what: &Condition, line: usize) -> bool {
        match what {
            Condition::Always => true,
            Condition::NotClosed(v) => v.as_ref().is_none_or(|id| !self.closed.contains(id)),
            Condition::NotAscii(v) => !self.ascii.contains(v),
            Condition::Integer(v) => !self.excludes_bool.contains(v),
            Condition::NonFinite => self.comparisons && !self.methods.contains("isfinite"),
            Condition::DateLimit => ["date", "datetime", "fromisoformat", "strptime"]
                .iter()
                .any(|s| self.methods.contains(*s)),
            Condition::RawInput(v) => {
                self.returned.contains(v)
                    && !["isoformat", "fullmatch", "strftime"]
                        .iter()
                        .any(|s| self.methods.contains(*s))
            }
            Condition::Decoded(v) => {
                self.assigned.get(v) == Some(&1)
                    && !self.guarded.contains(v)
                    && self.decoded.get(v).is_some_and(|at| *at < line)
            }
        }
    }
}

struct Walk {
    flow: Flow,
    lines: Vec<usize>,
    tests: bool,
    scope: Scope,
    probes: Vec<Probe>,
}

impl Walk {
    fn line(&self, node: &impl Ranged) -> usize {
        let start = usize::from(node.start());
        self.lines.partition_point(|&offset| offset < start) + 1
    }
    fn push(
        &mut self,
        condition: Condition,
        line: usize,
        kind: &'static str,
        inputs: Value,
        check: &'static str,
    ) {
        if self.scope.candidates.len() < 256 {
            self.scope.candidates.push((
                condition,
                Probe {
                    kind,
                    line,
                    inputs,
                    check,
                },
            ));
        }
    }
    fn suite(&mut self, body: Vec<Stmt>) {
        for node in body {
            self.visit_stmt(node)
        }
    }
    fn nested(&mut self, body: Vec<Stmt>, bindings: Bindings) {
        let outer = std::mem::take(&mut self.scope);
        self.scope.bindings = bindings;
        self.suite(body);
        self.finish();
        self.scope = outer;
    }
    fn finish(&mut self) {
        for (condition, probe) in std::mem::take(&mut self.scope.candidates) {
            if self.scope.matches(&condition, probe.line) && self.probes.len() < 256 {
                self.probes.push(probe);
            }
        }
    }
}

pub(super) fn inspect(source: &str, body: Vec<Stmt>, tests: bool) -> Vec<Probe> {
    let mut scan = Walk {
        flow: if tests {
            Flow::default()
        } else {
            Flow::index(&body)
        },
        lines: source
            .strip_prefix('\u{feff}')
            .unwrap_or(source)
            .match_indices('\n')
            .map(|(i, _)| i)
            .collect(),
        tests,
        scope: Scope::default(),
        probes: vec![],
    };
    scan.suite(body);
    scan.finish();
    if let Some(line) = scan.flow.first_access() {
        scan.probes.push(Probe {
            kind: "mapping_shape",
            line,
            inputs: json!([null, [], 0, ""]),
            check: concat!(
                "In valid JSON, replace one nested object at a time, including adjacent fields. ",
                "Check a clean rejection, unchanged state and a subsequent valid call."
            ),
        });
    }
    scan.probes.sort_by_key(|p| (!p.high_priority(), p.line));
    let mut kinds = BTreeSet::new();
    scan.probes
        .into_iter()
        .filter(|p| kinds.insert(p.kind))
        .take(4)
        .collect()
}

impl Visitor for Walk {
    fn visit_stmt_class_def(&mut self, n: ast::StmtClassDef) {
        self.nested(n.body, Bindings::default())
    }
    fn visit_stmt_function_def(&mut self, n: ast::StmtFunctionDef) {
        let bindings = self.flow.bindings(n.start().into(), &n.args);
        self.nested(n.body, bindings)
    }
    fn visit_stmt_async_function_def(&mut self, n: ast::StmtAsyncFunctionDef) {
        let bindings = Bindings::function(n.start().into(), &n.args);
        self.nested(n.body, bindings)
    }
    fn visit_expr_lambda(&mut self, n: ast::ExprLambda) {
        let outer = std::mem::take(&mut self.scope);
        self.visit_expr(*n.body);
        self.finish();
        self.scope = outer;
    }
    fn visit_stmt_assign(&mut self, n: ast::StmtAssign) {
        if decoded(&n.value) {
            for field in &n.targets {
                if let Some(id) = name(field) {
                    self.scope.decoded.insert(id.into(), self.line(&n));
                }
            }
        }
        let updates = self.scope.bindings.assignments(&n.targets, &n.value);
        self.visit_expr(*n.value);
        for target in n.targets {
            self.visit_expr(target);
        }
        self.scope.bindings.apply(updates);
    }
    fn visit_stmt_ann_assign(&mut self, n: ast::StmtAnnAssign) {
        let updates = n.value.as_ref().map(|v| {
            self.scope
                .bindings
                .assignments(std::slice::from_ref(&n.target), v)
        });
        if let Some(value) = n.value {
            self.visit_expr(*value);
        }
        self.visit_expr(*n.target);
        if let Some(updates) = updates {
            self.scope.bindings.apply(updates);
        }
    }
    fn visit_stmt_for(&mut self, n: ast::StmtFor) {
        let update = self.scope.bindings.iteration(&n.target, &n.iter);
        self.visit_expr(*n.iter);
        self.visit_expr(*n.target);
        self.scope.bindings.apply(update);
        self.suite(n.body);
        self.suite(n.orelse);
    }
    fn visit_withitem(&mut self, n: ast::WithItem) {
        self.visit_expr(n.context_expr);
        if let Some(target) = n.optional_vars {
            self.visit_expr(*target);
        }
    }
    fn visit_expr_name(&mut self, n: ast::ExprName) {
        if matches!(n.ctx, ExprContext::Store | ExprContext::Del) {
            self.scope.bindings.store(n.id.as_str());
            *self.scope.assigned.entry(n.id.to_string()).or_default() += 1;
        }
    }
    fn visit_expr_subscript(&mut self, n: ast::ExprSubscript) {
        if !self.tests
            && n.ctx == ExprContext::Load
            && literal(&n.slice).is_some()
            && !(self.scope.protected.missing && self.scope.protected.wrong_type)
        {
            let check = if decoded(&n.value) {
                Some(Condition::Always)
            } else {
                name(&n.value).map(|v| Condition::Decoded(v.into()))
            };
            if let Some(only) = check {
                self.push(only,self.line(&n),"decoded_shape",json!([{},[],null]),
                    "Try missing fields and other valid JSON shapes. Check rollback on rejection and the next valid call.");
            }
        }
        self.generic_visit_expr_subscript(n);
    }
    fn visit_stmt_return(&mut self, n: ast::StmtReturn) {
        if let Some(id) = n.value.as_deref().and_then(name) {
            self.scope.returned.insert(id.into());
        }
        self.generic_visit_stmt_return(n);
    }
    fn visit_stmt_try(&mut self, n: ast::StmtTry) {
        let prior = self.scope.protected;
        for ast::ExceptHandler::ExceptHandler(h) in &n.handlers {
            let mut rethrow = Rethrow {
                error: h.name.as_deref(),
                found: false,
            };
            for statement in &h.body {
                rethrow.visit_stmt(statement.clone())
            }
            if !rethrow.found {
                match &h.type_ {
                    None => self.scope.protected = Caught::all(),
                    Some(ty) => self.scope.protected.include(ty),
                }
            }
        }
        self.suite(n.body);
        self.scope.protected = prior;
        for ast::ExceptHandler::ExceptHandler(h) in n.handlers {
            self.suite(h.body);
        }
        self.suite(n.orelse);
        for stmt in n.finalbody {
            if !self.tests
                && let Stmt::Expr(expr) = &stmt
                && let Expr::Call(c) = &*expr.value
                && matches!(&*c.func,Expr::Attribute(a) if a.attr.as_str()=="commit")
            {
                self.push(Condition::Always,self.line(&stmt),"commit_on_error",Value::Null,
                "Finally also runs on failure. Interrupt a write, reopen and compare prior state before retrying.");
            }
            self.visit_stmt(stmt);
        }
    }
    fn visit_stmt_with(&mut self, n: ast::StmtWith) {
        for item in &n.items {
            if let Expr::Call(c) = &item.context_expr
                && let Expr::Attribute(a) = &*c.func
                && a.attr.as_str() == "connect"
                && tail(&a.value) == Some("sqlite3")
            {
                let handle = item
                    .optional_vars
                    .as_deref()
                    .and_then(name)
                    .map(str::to_owned);
                self.push(Condition::NotClosed(handle),self.line(c),"open_connection",Value::Null,
                "A sqlite3 connection context ends the transaction but leaves the file open. Close before cleanup.");
            }
        }
        self.generic_visit_stmt_with(n);
    }
    fn visit_expr_compare(&mut self, n: ast::ExprCompare) {
        self.scope.comparisons = true;
        if !self.tests
            && let Some(inputs) = edges(&n)
        {
            self.push(Condition::Always,self.line(&n),"range_edges",json!(inputs),
            "Try the integer neighbors of both limits at entry. Check the next operation after rejection.");
        }
        for (op, right) in n.ops.iter().zip(&n.comparators) {
            if matches!(op, Op::In | Op::NotIn)
                && let Some(id) = name(right)
            {
                self.scope.guarded.insert(id.into());
            }
        }
        self.generic_visit_expr_compare(n);
    }
    fn visit_expr_bin_op(&mut self, n: ast::ExprBinOp) {
        for (expr, base) in [(&*n.left, &*n.right), (&*n.right, &*n.left)] {
            if let Expr::Call(c) = expr
                && !self.scope.bindings.internal(base)
            {
                self.scope.arithmetic.insert(c.start().into());
            }
        }
        self.generic_visit_expr_bin_op(n);
    }
    fn visit_expr_call(&mut self, n: ast::ExprCall) {
        let fun = tail(&n.func).unwrap_or_default();
        let receiver = match &*n.func {
            Expr::Attribute(attr) => tail(&attr.value),
            _ => None,
        };
        if fun == "close"
            && let Some(id) = receiver
        {
            self.scope.closed.insert(id.into());
        }
        if !self.tests {
            if !self.scope.bindings.internal_call(&n) {
                self.scope.methods.insert(fun.into());
            }
            let line = self.line(&n);
            self.flow.call(
                &self.scope.bindings,
                &n,
                line,
                self.scope.protected.attribute,
            );
            if let Some(pair) = precision_pair(&n, &self.scope.bindings) {
                self.push(
                    Condition::Always,
                    line,
                    "precision_loss",
                    pair,
                    concat!(
                        "These can collapse during conversion. Compare both at the public entry. ",
                        "If exact identity matters, reject excess precision before mutation or preserve the distinction."
                    ),
                );
            }
            let args = n.args.as_slice();
            match fun {
                "isascii" => {
                    if let Some(id) = receiver {
                        self.scope.ascii.insert(id.into());
                    }
                }
                "isinstance" => {
                    if let [first, ty] = args
                        && let Some(id) = name(first)
                    {
                        match tail(ty) {
                            Some("int") => self.push(
                                Condition::Integer(id.into()),
                                line,
                                "boolean_integer",
                                json!([true, 1]),
                                "Both satisfy isinstance(value, int). Check the external type contract.",
                            ),
                            Some("bool") => {
                                self.scope.excludes_bool.insert(id.into());
                            }
                            Some("dict" | "Mapping") => self.scope.bindings.known_map(id),
                            _ => {}
                        }
                    }
                }
                "fromisoformat" => {
                    if let [first] = args
                        && let Some(id) = name(first)
                    {
                        let pair = match receiver {
                            Some("date") => Some(json!(["2024-01-02", "20240102"])),
                            Some("datetime") => {
                                Some(json!(["2024-01-02T03:04", "2024-01-02 03:04"]))
                            }
                            _ => None,
                        };
                        if let Some(values) = pair {
                            self.push(Condition::RawInput(id.into()),line,"raw_identity",values,
                            "Both parse to the same value. Compare equality, ordering and storage of the original text.");
                        }
                    }
                }
                "float"
                    if args
                        .first()
                        .is_some_and(|arg| !matches!(arg, Expr::Constant(_))) =>
                {
                    self.push(Condition::NonFinite,line,"nonfinite_range",json!(["NaN","1e999"]),
                        "Non-finite values can pass range checks. Verify rejection before mutation.");
                }
                "timedelta"
                    if !self.scope.protected.overflow
                        && self.scope.arithmetic.contains(&n.start().into()) =>
                {
                    self.push(Condition::DateLimit,line,"date_limit",json!(["0001-01-01","9999-12-31"]),
                        "Date arithmetic may overflow after valid parsing. Try the limits and a subsequent valid call.");
                }
                _ => {}
            }
            let numeric = match fun {
                "isdigit" | "isdecimal" | "isnumeric" if matches!(&*n.func, Expr::Attribute(_)) => {
                    Some((receiver, json!(["1", "\u{ff11}"])))
                }
                "compile" | "match" | "fullmatch"
                    if receiver == Some("re")
                        && n.keywords.is_empty()
                        && args.len() == if fun == "compile" { 1 } else { 2 } =>
                {
                    literal(&args[0])
                        .and_then(digits)
                        .map(|pair| (args.get(1).and_then(tail), pair))
                }
                _ => None,
            };
            if let Some((target, pair)) = numeric {
                let guard = target.map_or(Condition::Always, |id| Condition::NotAscii(id.into()));
                self.push(guard,line,"digit_identity",pair,
                    "Unicode decimal digits can sort differently as text. Test both spellings against the input contract.");
            }
        }
        self.generic_visit_expr_call(n);
    }
}
