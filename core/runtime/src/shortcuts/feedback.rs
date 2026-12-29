//! Interpret existing process previews for the current developer only. These
//! observations never become commands, verification evidence or cursor events.
use super::projection::{Source, below};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_model_api::ToolCall;

#[derive(Default)]
pub(super) struct Feedback {
    offered: BTreeSet<(String, &'static str)>,
}

pub(super) struct Execution<'a> {
    pub call: &'a ToolCall,
    pub result: &'a Value,
    pub inputs: &'a [String],
    pub sources: &'a BTreeMap<String, Source>,
}

impl Execution<'_> {
    fn in_scope(&self, path: &str) -> bool {
        path.len() <= 256
            && !path.chars().any(char::is_control)
            && self.inputs.iter().any(|root| below(root, path))
    }

    fn unittest(&self) -> bool {
        let args = &self.call.arguments;
        if args.contains_key("test_set") {
            return true;
        }
        let Some(argv) = args.get("argv").and_then(Value::as_array) else {
            return false;
        };
        let start = usize::from(argv.first().is_some_and(|v| v == "-B"));
        matches!(&argv[start..], [module, name,..] if module=="-m" && name=="unittest")
    }

    // Never copy exception messages, absolute paths or source excerpts from stderr.
    // A sandbox trace can contain a host-dependent prefix. Match whole components only.
    fn frame<'a>(&'a self, text: &str) -> Option<(&'a str, usize)> {
        let (location, rest) = text.strip_prefix("  File \"")?.split_once("\", line ")?;
        let line = rest
            .split(',')
            .next()?
            .parse::<usize>()
            .ok()
            .filter(|n| *n > 0)?;
        let location = location.replace('\\', "/");
        if location.split('/').any(|s| s == "..") {
            return None;
        }
        let cwd = self.call.arguments.get("cwd").and_then(Value::as_str);
        let mut matches = self.sources.iter().filter(|(path, _)| {
            self.in_scope(path)
                && (location == path.as_str()
                    || location
                        .strip_suffix(path.as_str())
                        .is_some_and(|p| p.ends_with('/'))
                    || cwd.is_some_and(|dir| {
                        path.strip_prefix(dir).and_then(|p| p.strip_prefix('/'))
                            == Some(location.as_str())
                    }))
        });
        let (path, source) = matches.next()?;
        (matches.next().is_none() && source.text.lines().nth(line - 1).is_some())
            .then_some((path, line))
    }

    fn failure(&self, stderr: &str) -> Option<Value> {
        let mut frames = None;
        let mut tracing = false;
        for text in stderr.lines().take(512) {
            if text == "Traceback (most recent call last):" {
                tracing = true;
                frames = None;
                continue;
            }
            if !tracing {
                continue;
            }
            if text.starts_with("  File ") {
                if let Some(frame) = self.frame(text) {
                    frames = Some(frame);
                }
            } else if !text.starts_with(char::is_whitespace) && !text.is_empty() {
                tracing = false;
                let error = text.split(':').next()?;
                let focus = match error {
                    "AttributeError" | "TypeError" | "KeyError" | "IndexError"
                    | "JSONDecodeError" => {
                        "Check the input shape at this operation. Compare rejection, prior state and the next valid call."
                    }
                    "ValueError" | "UnicodeDecodeError" | "OverflowError" | "ZeroDivisionError"
                    | "ArithmeticError" => {
                        "Check a nearby valid value and the conversion or range that rejected this one."
                    }
                    "AssertionError" => {
                        "Compare the failing expectation with the contract and the observed result."
                    }
                    "PermissionError" | "FileNotFoundError" | "OSError" => {
                        "Check the requested resource and cleanup on failure within the current permissions."
                    }
                    _ => continue,
                };
                if let Some((path, line)) = frames {
                    return Some(json!({"exception":error,"path":path,"line":line,"focus":focus}));
                }
            }
        }
        None
    }
}

fn summary(stderr: &str) -> Option<usize> {
    let mut last = stderr
        .lines()
        .rev()
        .map(str::trim_end)
        .filter(|s| !s.is_empty());
    let end = last.next()?;
    if end != "OK" && !(end.starts_with("OK (") && end.ends_with(')')) {
        return None;
    }
    let (n, time) = last.next()?.strip_prefix("Ran ")?.split_once(' ')?;
    let seconds = time
        .strip_prefix("test in ")
        .or_else(|| time.strip_prefix("tests in "))?
        .strip_suffix('s')?;
    let elapsed = seconds.parse::<f64>().ok()?;
    if !elapsed.is_finite() || elapsed < 0.0 {
        return None;
    }
    n.parse().ok()
}

// These runner-reported totals are hints only. Evidence uses the immutable
// streams and separately bound assertions, never a printed test summary.
fn node_observation(run: &Execution<'_>) -> Option<Value> {
    let row = run.result;
    if row["stdout_truncated"] != false
        || row["stdout_preview_truncated"] != false
        || run.call.arguments.get("argv")?.as_array()?.first()? != "--test"
    {
        return None;
    }
    let stdout = row["stdout"].as_str()?;
    let mut counts = BTreeMap::new();
    for line in stdout.lines().rev().take(20) {
        let Some((field, count)) = line
            .strip_prefix("# ")
            .or_else(|| line.strip_prefix("\u{2139} "))
            .and_then(|line| line.split_once(' '))
        else {
            continue;
        };
        if matches!(field, "tests" | "pass" | "fail")
            && counts
                .insert(field, count.trim().parse::<u64>().ok()?)
                .is_some()
        {
            return None;
        }
    }
    let tests = *counts.get("tests")?;
    let passed = *counts.get("pass")?;
    let failed = *counts.get("fail")?;
    if passed.checked_add(failed)? > tests {
        return None;
    }
    let mut note =
        json!({"source":"runner_output","tests_run":tests,"passed":passed,"failed":failed});
    if tests == 0 {
        note["focus"] = json!("No cases reported. Check test discovery.");
    }
    Some(note)
}

impl Feedback {
    pub fn observe(&mut self, run: Execution<'_>) -> Option<Value> {
        let row = run.result;
        if run.inputs.is_empty()
            || row["termination"] != "completed"
            || row["new_process_started"] != true
            || row["reused_measurement"] == true
            || row["stderr_truncated"] != false
            || row["stderr_preview_truncated"] != false
            || row.get("execution_feedback").is_some()
            || !row["operation_id"].is_string()
            || !row["process_id"].is_string()
        {
            return None;
        }
        let args = &run.call.arguments;
        if args.get("program").is_some_and(|name| name == "node") {
            return node_observation(&run);
        }
        if !args.contains_key("test_set")
            && !matches!(args.get("program")?.as_str()?, "python" | "python3")
        {
            return None;
        }
        let stderr = row["stderr"].as_str().filter(|s| s.len() <= 16 * 1024)?;
        if row["exit_code"].as_i64()? != 0 {
            return run.failure(stderr);
        }
        if !run.unittest() {
            return None;
        }
        let count = summary(stderr)?;
        if count == 0 {
            return Some(json!({
                "tests_run":0,
                "focus":"The test runner reported zero cases. Check discovery or select the intended test."
            }));
        }
        // A count never supplies test identities. Sample distinct risks across
        // changed sources once, even if the developer repeats the same suite.
        let mut choices = BTreeMap::new();
        for (path, source) in run.sources {
            if !source.written || !run.in_scope(path) {
                continue;
            }
            for p in &source.advice.probes {
                if p.inputs.is_array() && self.offered.insert((path.clone(), p.kind)) {
                    choices
                        .entry((!p.high_priority(), p.kind))
                        .or_insert((path, p));
                }
            }
        }
        let cases = choices
            .into_values()
            .take(2)
            .map(|(path, p)| {
                json!({
                    "path":path, "line":p.line, "kind":p.kind, "inputs":p.inputs
                })
            })
            .collect::<Vec<_>>();
        (!cases.is_empty()).then(|| json!({"tests_run":count,"optional_cases":cases}))
    }
}
