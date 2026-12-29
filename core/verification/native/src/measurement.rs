//! Refer back to one dedicated benchmark in the owning development invocation.
//! A reference never supplies a new receipt, assertion or independent execution.
use crate::{
    ExecutionOutput, Facts, Manifest, Plan, ProcessReceipt, Role, Strategy, TestIndex,
    bytes_digest, cli, command::python_arguments, javascript, receipts::binding,
};
use regex::Regex;
use rustpython_ast::{self as ast, Expr, ExprContext, Visitor};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeSet;
use std::sync::LazyLock;

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Measurement {
    pub process_id: String,
    pub validation_snapshot_digest: String,
    pub reused_measurement: bool,
    pub new_process_started: bool,
}

pub fn named_measurement(request: &Value) -> bool {
    selectors(request).is_some() || script_path(request).is_some() || node_suite(request).is_some()
}

/// A dedicated test process may only be reused by the original developer.
/// Disallow whole-project discovery, filters, mixed suites and opaque flags.
fn node_suite(request: &Value) -> Option<String> {
    if request["program"] != "node"
        || request.as_object()?.keys().any(|k| {
            !matches!(
                k.as_str(),
                "program" | "argv" | "cwd" | "input_paths" | "timeout_seconds"
            )
        })
        || !(1..=3600).contains(&request["timeout_seconds"].as_u64()?)
    {
        return None;
    }
    let [test, file] = request["argv"].as_array()?.as_slice() else {
        return None;
    };
    let file = file.as_str()?;
    if test != "--test" || file.starts_with('-') || !crate::path(file) || !javascript::script(file)
    {
        return None;
    }
    let name = file
        .rsplit('/')
        .next()?
        .rsplit_once('.')?
        .0
        .strip_suffix(".test")?;
    if !benchmark_name(name) {
        return None;
    }
    let path = match request.get("cwd") {
        None => file.into(),
        Some(v) if v == "." => file.into(),
        Some(v) => format!("{}/{file}", v.as_str()?),
    };
    (crate::path(&path)
        && request["input_paths"].as_array()?.iter().any(|root| {
            root.as_str()
                .is_some_and(|base| crate::contract::covers(base, &path))
        }))
    .then_some(path)
}

pub fn benchmark_name(name: &str) -> bool {
    static MEASURE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)(?:^|_)(?:bench(?:mark)?s?|throughput|load_test|performance)(?:_|$)")
            .unwrap()
    });
    MEASURE.is_match(name)
}

fn selectors(request: &Value) -> Option<Vec<&str>> {
    if !matches!(request["program"].as_str(), Some("python" | "python3"))
        || !request["command"].is_null()
    {
        return None;
    }
    let args = request["argv"]
        .as_array()?
        .iter()
        .map(Value::as_str)
        .collect::<Option<Vec<_>>>()?;
    let args = args.strip_prefix(&["-B"]).unwrap_or(&args);
    let args = args.strip_prefix(&["-m", "unittest"])?;
    if !matches!(args.first(), Some(&"-v" | &"--verbose")) || !(2..=129).contains(&args.len()) {
        return None;
    }
    let selected = &args[1..];
    if selected.iter().any(|key| {
        !key.split('.').all(|part| {
            part.chars()
                .next()
                .is_some_and(|first| first == '_' || first.is_alphabetic())
                && part.chars().all(|ch| ch == '_' || ch.is_alphanumeric())
        }) || !benchmark_name(key.rsplit('.').next().unwrap_or_default())
    }) {
        return None;
    }
    Some(selected.to_vec())
}

/// A standalone script has one literal entry inside a declared input scope.
/// No module dispatch, directory launches, flags or user arguments.
pub(super) fn script_path(request: &Value) -> Option<String> {
    let node = request["program"] == "node";
    if !node && !matches!(request["program"].as_str(), Some("python" | "python3"))
        || request.as_object()?.keys().any(|key| {
            !matches!(
                key.as_str(),
                "program" | "argv" | "cwd" | "input_paths" | "timeout_seconds"
            )
        })
        || !(1..=3600).contains(&request["timeout_seconds"].as_u64()?)
    {
        return None;
    }
    let arg = match request["argv"].as_array()?.as_slice() {
        [file] => file.as_str()?,
        [flag, file] if !node && flag == "-B" => file.as_str()?,
        _ => return None,
    };
    let basename = arg.rsplit('/').next()?;
    let stem = if node {
        if !javascript::script(arg) || crate::regression::test_source(arg) {
            return None;
        }
        basename.rsplit_once('.')?.0
    } else {
        basename.strip_suffix(".py")?
    };
    if arg.starts_with('-')
        || !crate::path(arg)
        || stem.starts_with("test_")
        || stem.ends_with("_test") && !stem.ends_with("load_test")
        || !benchmark_name(&stem.replace('-', "_"))
    {
        return None;
    }
    let path = match request.get("cwd") {
        None => arg.to_owned(),
        Some(cwd) if cwd == "." => arg.to_owned(),
        Some(cwd) => format!("{}/{arg}", cwd.as_str()?),
    };
    let paths = request["input_paths"].as_array()?;
    (crate::path(&path)
        && paths.iter().any(|input| {
            input
                .as_str()
                .is_some_and(|root| crate::contract::covers(root, &path))
        })
        && paths
            .iter()
            .all(|file| file.as_str().is_some_and(crate::path)))
    .then_some(path)
}

/// These syntax checks distinguish a measurement entry from an ordinary
/// application or test runner. They are not proof of output or correctness.
#[derive(Default)]
struct Script {
    clocks: usize,
    printing: usize,
    reports: usize,
    mixed: bool,
    json: usize,
    time: usize,
}

fn member(expr: &Expr, module: &str, field: &str) -> bool {
    matches!(expr, Expr::Attribute(a) if cli::name(&a.value) == Some(module) && a.attr.as_str() == field)
}

// Two clock reads in the same file do not make a constant JSON fixture a
// measurement. Require a runtime value in the reported expression.
fn computed(expr: &Expr) -> bool {
    match expr {
        Expr::Dict(map) => map.values.iter().any(computed),
        Expr::Call(call) if cli::name(&call.func) == Some("dict") => {
            call.args.iter().any(computed) || call.keywords.iter().any(|arg| computed(&arg.value))
        }
        Expr::BinOp(op) => computed(&op.left) || computed(&op.right),
        Expr::UnaryOp(op) => computed(&op.operand),
        Expr::Name(_) | Expr::Call(_) | Expr::Subscript(_) | Expr::Attribute(_) => true,
        _ => false,
    }
}

impl Visitor for Script {
    fn visit_alias(&mut self, alias: ast::Alias) {
        let module = alias.name.as_str();
        self.mixed |= matches!(
            module.split('.').next(),
            Some("unittest" | "pytest" | "doctest" | "subprocess")
        );
        if alias.asname.is_none() {
            self.json += usize::from(module == "json");
            self.time += usize::from(module == "time");
        }
        self.mixed |= alias
            .asname
            .as_ref()
            .is_some_and(|n| matches!(n.as_str(), "time" | "json" | "print"));
    }
    fn visit_stmt_import_from(&mut self, stmt: ast::StmtImportFrom) {
        self.mixed |= stmt.module.as_ref().is_some_and(|id| {
            matches!(
                id.as_str().split('.').next(),
                Some("unittest" | "pytest" | "doctest" | "subprocess")
            )
        });
        self.mixed |= stmt
            .names
            .iter()
            .any(|a| matches!(a.name.as_str(), "*" | "time" | "json" | "print"));
        self.generic_visit_stmt_import_from(stmt);
    }
    fn visit_expr_name(&mut self, n: ast::ExprName) {
        self.mixed |=
            n.ctx != ExprContext::Load && matches!(n.id.as_str(), "time" | "json" | "print");
    }
    fn visit_stmt_function_def(&mut self, node: ast::StmtFunctionDef) {
        self.mixed |= node.name.as_str().starts_with("test_")
            || matches!(node.name.as_str(), "print" | "time" | "json");
        self.generic_visit_stmt_function_def(node);
    }
    fn visit_expr_call(&mut self, call: ast::ExprCall) {
        if cli::name(&call.func) == Some("print") {
            self.printing += 1;
            if matches!(call.args.as_slice(), [Expr::Call(json)] if member(&json.func, "json", "dumps")
                && json.args.len() == 1 && computed(&json.args[0]))
            {
                self.reports += 1;
            }
        }
        if call.args.is_empty()
            && call.keywords.is_empty()
            && [
                "perf_counter",
                "perf_counter_ns",
                "monotonic",
                "monotonic_ns",
                "process_time",
                "process_time_ns",
            ]
            .iter()
            .any(|name| member(&call.func, "time", name))
        {
            self.clocks += 1;
        }
        self.mixed |= matches!(cli::name(&call.func), Some("eval" | "exec" | "__import__"));
        self.generic_visit_expr_call(call);
    }
}

pub(super) fn recorded_script(
    closed: &Manifest,
    facts: &Facts,
    record: &ProcessReceipt,
    path: &str,
) -> Option<()> {
    // binding() expanded the exact input list, checked every current grant
    // and matched the digest including all directory members. Never use a
    // path prefix alone as evidence that the script was actually captured.
    if facts.current_views.get(&record.operation_id) != Some(&record.capture_digest)
        || !javascript::script(path)
            && closed
                .files
                .keys()
                .any(|p| matches!(p.rsplit('/').next(), Some("json.py" | "time.py")))
    {
        return None;
    }
    let source = facts.sources.get(path)?;
    if !closed.files.get(path)?.matches(source.as_bytes()) {
        return None;
    }
    let ExecutionOutput::Command {
        stdout,
        stderr,
        stdout_digest,
        stderr_digest,
        complete: true,
        launch_refs,
    } = &record.output
    else {
        return None;
    };
    if !stderr.is_empty()
        || !launch_refs.is_empty()
        || stdout.len() > 16 * 1024
        || stdout.lines().count() != 1
        || bytes_digest(stdout.as_bytes()) != *stdout_digest
        || bytes_digest(stderr.as_bytes()) != *stderr_digest
    {
        return None;
    }
    let report = zeekagent_domain::strict_json(stdout).ok()?;
    let node = javascript::script(path);
    if node {
        javascript::recorded(source, &report)?;
    } else {
        let mut script = Script::default();
        for stmt in cli::parse(source)? {
            script.visit_stmt(stmt);
        }
        if script.mixed
            || script.time != 1
            || script.json != 1
            || script.clocks < 2
            || script.printing != 1
            || script.reports != 1
        {
            return None;
        }
    }
    let fields = report.as_object()?;
    let mut numbers = 0;
    for (key, value) in fields {
        if key.trim().is_empty() {
            return None;
        }
        match value {
            Value::Number(n) if n.as_f64()?.is_finite() => numbers += 1,
            Value::String(_) | Value::Bool(_) => (),
            // A timed Node script can also report counts by operation.
            // These are descriptive only. They cannot establish a timing,
            // satisfy the top-level metrics minimum or supply an assertion.
            Value::Object(counts)
                if node
                    && !counts.is_empty()
                    && counts
                        .iter()
                        .all(|(label, count)| !label.trim().is_empty() && count.is_u64()) => {}
            _ => return None,
        }
    }
    (numbers >= 2).then_some(())
}

// Only the declared roots form a set. Never rewrite a receipt or reorder
// command arguments, and never replace a file list with a covering directory.
fn script_roots(args: &Value) -> Option<BTreeSet<&str>> {
    let roots = args["input_paths"].as_array()?;
    let set = roots
        .iter()
        .map(Value::as_str)
        .collect::<Option<BTreeSet<_>>>()?;
    (set.len() == roots.len() && !set.is_empty()).then_some(set)
}

fn same_command(issued: &Value, requested: &Value) -> bool {
    if issued == requested {
        return true;
    }
    let (Some(_), Some(_)) = (
        issued["timeout_seconds"].as_u64(),
        requested["timeout_seconds"].as_u64(),
    ) else {
        return false;
    };
    let mut replay = issued.clone();
    replay["timeout_seconds"] = requested["timeout_seconds"].clone();
    if issued["input_paths"] != requested["input_paths"]
        && script_path(requested).is_some()
        && let Some(roots) = script_roots(requested)
        && script_roots(issued).as_ref() == Some(&roots)
    {
        replay["input_paths"] = requested["input_paths"].clone();
    }
    replay == *requested
}

// A bare prohibition can qualify a business identifier in the preceding
// clause. Only exclude that predicate. Requests about measured results and
// separate instructions to execute again must still win.
fn identifier_constraint(before: &str, matched: &str) -> bool {
    static PROHIBITION: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"^(?:\u4e0d(?:\u53ef|\u5f97|\u8bb8|\u80fd|\u51c6|\u8981)|\u7981\u6b62)\u590d\u7528$",
        )
        .unwrap()
    });
    static SUBJECT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)(?:\p{Han}+\u53f7|\u6807\u8bc6\u7b26?|\u4e3b\u952e|(?:^|[^a-z0-9_])(?:id|uuid))\s*",
            r"(?:(?:\u4e00\u7ecf|\u4e00\u65e6|\u5df2)?(?:\u6210\u529f)?",
            r"(?:\u4f7f\u7528|\u5206\u914d|\u53d1\u653e|\u6ce8\u518c|\u521b\u5efa|\u7ed1\u5b9a)",
            r"(?:\u540e|\u8fc7)?)?\s*$"
        ))
        .unwrap()
    });
    static MEASUREMENT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\u6d4b\u91cf|\u6027\u80fd|\u57fa\u51c6|\u7ed3\u679c|\u811a\u672c|\u6d4b\u8bd5|",
            r"\u8dd1\u5206|\u8fdb\u7a0b|\u8ba1\u65f6|benchmark|timing|measurement|result"
        ))
        .unwrap()
    });
    let ends = ['\u{3002}', '\u{ff0c}', '\u{ff1b}', '\n'];
    if !PROHIBITION.is_match(matched.trim_end_matches(ends)) {
        return false;
    }
    let clause = before.rsplit(ends).next().unwrap_or_default();
    SUBJECT.is_match(clause) && !MEASUREMENT.is_match(clause)
}

// The structured remeasurement parameter is authoritative. Also decline
// reuse if the source assignment itself calls for another actual execution.
fn fresh_execution(plan: &Plan) -> bool {
    static FRESH: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\bre[- ]?(?:measure|run|execute|test|benchmark)(?:ment|s|d|ing)?\b|",
            r"\b(?:measure|run|execute|benchmark|test)\b[^.;\n]{0,64}\b(?:again|afresh|twice|thrice|",
            r"(?:two|three|four|five|several|multiple|\d+)\s+times|repeatedly)\b|",
            r"\b(?:fresh|new|repeat(?:ed)?|multiple|independent|separate)\s+(?:the\s+)?",
            r"(?:performance\s+tests?|benchmarks?|measurements?|timings?)\b|",
            r"\b(?:each|every|any|all)\s+(?:independent\s+)?(?:review(?:er)?s?|verifiers?)\b",
            r"[^.;\n]{0,64}\b(?:run|measure|execute|benchmark|test|perform)\b|",
            r"\b(?:do not|don't|never|must not|no)\s+(?:reuse|cach(?:e|ing))\b",
            r"(?:[.;\n]|$|[^.;\n]{0,32}\b(?:measurements?|results?|benchmarks?|runs?|output)\b)|",
            r"\u91cd\u6d4b|\u91cd\u8dd1|\u590d\u6d4b|(?:\u91cd\u65b0|\u518d\u6b21|",
            r"\u91cd\u590d|\u591a\u6b21|\u591a\u8f6e|\u81ea\u884c|\u81ea\u5df1).{0,6}",
            r"(?:\u6267\u884c|\u8fd0\u884c|\u6d4b\u91cf|\u6d4b\u8bd5|\u8dd1\u5206|\u6d4b\u901f|\u8dd1\u57fa\u51c6)|",
            r"(?:\u9a8c\u8bc1|\u6838\u5bf9|\u590d\u6838|\u9a8c\u6536|",
            r"\u5ba1\u67e5).{0,12}(?:\u4eb2\u81ea|\u72ec\u81ea|\u5355\u72ec|\u72ec\u7acb|\u81ea\u5df1|\u81ea\u884c)",
            r".{0,5}(?:\u8dd1|\u6267\u884c|\u8fd0\u884c|\u6d4b)|",
            r"(?:\u6d4b|\u8dd1)\s*(?:\u4e24|\u4e8c|\u4e09|\u591a|[2-9])\s*(?:\u6b21|\u8f6e|\u904d)|",
            r"(?:\u6027\u80fd\u6d4b\u8bd5|\u57fa\u51c6\u6d4b\u8bd5|\u8dd1\u5206|",
            r"\u6d4b\u91cf).{0,10}(?:\u4e24|\u4e8c|\u4e09|\u591a|\d+)(?:\u6b21|\u8f6e|\u904d)|",
            r"(?:\u4e0d\u8981|\u4e0d\u8bb8|\u4e0d\u53ef|\u4e0d\u5f97|\u7981\u6b62|",
            r"\u4e0d\u80fd|\u4e0d\u51c6|\u4e0d).{0,4}(?:\u590d\u7528|\u6cbf\u7528|\u7f13\u5b58)",
            r"(?:[\u3002\uff0c\uff1b\n]|$|.{0,12}(?:\u6d4b\u91cf|\u6027\u80fd|",
            r"\u57fa\u51c6|\u7ed3\u679c|\u811a\u672c|\u8dd1\u5206))"
        )).expect("valid explicit execution policy")
    });
    // Reproducibility describes the requested artifact. Mask only the
    // attributive modifier, then check the entire remaining instruction:
    // a request for another measurement in the same clause still wins.
    static REPEATABLE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"\u53ef\u91cd\u590d(?:\u6267\u884c|\u8fd0\u884c)?\u7684").unwrap()
    });
    plan.original.values().any(|source| {
        let text = REPEATABLE.replace_all(source, " ");
        FRESH
            .find_iter(&text)
            .any(|m| !identifier_constraint(&text[..m.start()], m.as_str()))
    })
}

pub fn reuse_measurement(
    plan: &Plan,
    facts: &Facts,
    request: &Value,
    inputs: &[String],
    environment: &str,
    remeasure: Option<&str>,
) -> Option<Measurement> {
    select(plan, facts, request, inputs, environment, remeasure, false)
}

/// Reference-only on the Windows validation host, which disables bytecode
/// writes for all isolated Python commands. The caller must verify that both
/// admissions were ordinary collection, then disclose the original argv.
pub fn collected_script(
    plan: &Plan,
    facts: &Facts,
    request: &Value,
    inputs: &[String],
) -> Option<Measurement> {
    if plan.observer.role != Role::Reviewer {
        return None;
    }
    script_path(request)?;
    select(
        plan,
        facts,
        request,
        inputs,
        &plan.snapshot.environment_digest,
        None,
        true,
    )
}

/// The collector may see bounded scalar measurements from a validated
/// script. Do not publish arbitrary JSON keys, text, arguments or logs.
pub(crate) fn review_summary(plan: &Plan, facts: &Facts, row: &ProcessReceipt) -> Option<Value> {
    let original = collected_script(plan, facts, &row.arguments, &row.input_paths)?;
    if original.process_id != row.process_id || row.actor != plan.developer {
        return None;
    }
    let ExecutionOutput::Command { stdout, .. } = &row.output else {
        return None;
    };
    let data = zeekagent_domain::strict_json(stdout).ok()?;
    let mut metrics = serde_json::Map::new();
    for key in [
        "seed",
        "count",
        "total",
        "iterations",
        "operations",
        "requests",
        "accepted",
        "rejected",
        "success",
        "failed",
        "elapsed_ms",
        "ms",
        "seconds",
        "latency",
        "rate",
        "throughput",
        "perSecond",
        "opsPerSecond",
        "writesPerSecond",
        "requestsPerSecond",
        "ops_per_second",
        "writes_per_second",
        "requests_per_second",
    ] {
        if data[key].is_number() {
            metrics.insert(key.to_owned(), data[key].clone());
        }
    }
    Some(
        serde_json::json!({"source":"developer","process_elapsed_ms":row.elapsed_ms?,"metrics":metrics}),
    )
}

fn same_script(a: &Value, b: &Value) -> bool {
    if script_path(a).is_none() {
        return false;
    }
    let mut issued = a.clone();
    // script_path admits no other interpreter flags or script arguments.
    if a["argv"].as_array().and_then(|v| v.last()) != b["argv"].as_array().and_then(|v| v.last()) {
        return false;
    }
    issued["argv"] = b["argv"].clone();
    same_command(&issued, b)
}

fn select(
    plan: &Plan,
    facts: &Facts,
    request: &Value,
    inputs: &[String],
    environment: &str,
    remeasure: Option<&str>,
    collection: bool,
) -> Option<Measurement> {
    plan.validate().ok()?;
    let script = script_path(request);
    let suite = node_suite(request);
    let developer = plan.observer.role == Role::Developer && plan.observer == plan.developer;
    if !plan.isolated || plan.snapshot.environment_digest != environment || fresh_execution(plan) {
        return None;
    }
    let selected = if script.is_some() {
        // The caller's resolved list must still match the current request
        // exactly. binding() separately authenticates the original order.
        if request["input_paths"] != serde_json::to_value(inputs).ok()?
            || plan.strategy != Strategy::Standard
            || !plan.automatic
            || remeasure.is_some()
            || !facts.unresolved_failures.is_empty()
            || !developer
                && (plan.observer.role != Role::Reviewer
                    || !plan.observer.independent_of(&plan.developer))
        {
            return None;
        }
        None
    } else if suite.is_some() {
        if !developer
            || plan.strategy != Strategy::Standard
            || !plan.automatic
            || !facts.unresolved_failures.is_empty()
        {
            return None;
        }
        None
    } else {
        if !developer {
            return None;
        }
        Some(selectors(request)?)
    };
    let expected = plan.snapshot.manifest.project(inputs)?.digest();
    let mut rows: Vec<&ProcessReceipt> = facts
        .processes
        .iter()
        .filter(|entry| {
            entry.scope == plan.scope
                && (script.is_some() || entry.actor == plan.observer)
                && entry.input_digest == expected
                && entry.environment_digest == environment
        })
        .collect();
    rows.sort_by_key(|row| std::cmp::Reverse(row.sequence));
    let mut unique = BTreeSet::new();
    if rows.iter().any(|row| !unique.insert(row.sequence)) {
        return None;
    }
    let record = rows.into_iter().take(32).find(|row| {
        same_command(&row.arguments, request) || collection && same_script(&row.arguments, request)
    })?;
    let peer = collection
        && record.actor.role == Role::Reviewer
        && record.actor.independent_of(&plan.developer)
        && record.actor.invocation_id != plan.observer.invocation_id
        && facts.reusable.contains(&record.process_id);
    if !record.successful()
        || remeasure == Some(record.process_id.as_str())
        || (script.is_none() && record.input_paths != inputs)
        || (!peer && (record.actor != plan.developer || !same_command(&record.arguments, request)))
        || facts
            .processes
            .iter()
            .filter(|r| r.operation_id == record.operation_id || r.process_id == record.process_id)
            .count()
            != 1
    {
        return None;
    }
    let elapsed = record.elapsed_ms?;
    if elapsed == 0 {
        return None;
    }
    for candidate in [&record.arguments, request] {
        if let Some(limit) = candidate.get("timeout_seconds").filter(|n| !n.is_null())
            && elapsed >= limit.as_u64()?.checked_mul(1000)?
        {
            return None;
        }
    }
    let closed = binding(plan, facts, record).ok()?;
    if let Some(path) = script {
        recorded_script(&closed, facts, record, &path)?;
        if record.arguments["argv"] != request["argv"] {
            for file in closed.files.keys().filter(|name| name.ends_with(".py")) {
                let code = facts.sources.get(file)?;
                if !closed.files[file].matches(code.as_bytes()) || code.contains("orig_argv") {
                    return None;
                }
            }
        }
    } else if let Some(path) = suite {
        let source = facts.sources.get(&path)?;
        if !closed.files.get(&path)?.matches(source.as_bytes()) {
            return None;
        }
        let methods = javascript::methods(source, &path, "", None)?;
        let observed = TestIndex::observe(record, &closed, facts, None);
        if methods.is_empty()
            || observed.passed().len() != methods.len()
            || methods.iter().any(|(name, method)| {
                !benchmark_name(name)
                    || method.as_ref().is_none_or(|m| m.clocks < 2 || !m.checked)
                    || observed.get(&path, name).is_none()
            })
        {
            return None;
        }
    } else {
        let selected = selected?;
        python_arguments(record)?;
        let observed = TestIndex::observe(record, &closed, facts, None);
        let methods = observed.passed();
        let matches = |prefix: &str, name: &str| {
            name == prefix
                || name
                    .strip_prefix(prefix)
                    .is_some_and(|tail| tail.starts_with('.'))
        };
        if methods.is_empty()
            || !selected
                .iter()
                .all(|prefix| methods.iter().any(|name| matches(prefix, name)))
            || !methods
                .iter()
                .all(|name| selected.iter().any(|prefix| matches(prefix, name)))
        {
            return None;
        }
    }
    Some(Measurement {
        process_id: record.process_id.clone(),
        validation_snapshot_digest: expected,
        reused_measurement: true,
        new_process_started: false,
    })
}
