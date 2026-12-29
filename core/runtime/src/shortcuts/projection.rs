use super::{
    Binding, Offers,
    feedback::{Execution, Feedback},
    suffix,
};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, VecDeque},
    sync::Arc,
};
use zeekagent_context::estimate;
use zeekagent_model_api::{Content, Message, ModelRequest, ToolCall};
use zeekagent_verification::{
    FileAdvice, bytes_digest, javascript_probes, passing_unittests, python_advice,
};

const SOURCE_LIMIT: usize = 256 * 1024;
const ACTIVE_FILES: usize = 64;
// Cap work on an already selected history independently of model capacity.
// Expiring a suggestion never removes the caller's original observations.
const MAX_INSPECTED_BYTES: usize = 4 * 1024 * 1024;

#[cfg(test)]
mod tests;

#[derive(Clone, Copy)]
pub(super) enum Audience<'a> {
    Compact(&'a str),
    Standard,
    Reviewer,
}

fn script(path: &str) -> bool {
    matches!(path.rsplit_once('.'), Some((_, "js" | "cjs" | "mjs")))
}

fn node_validation(request: &ModelRequest) -> bool {
    request.tools.iter().any(|tool| {
        if !matches!(tool.name.as_str(), "run" | "run_validation") {
            return false;
        }
        let Some(properties) = tool.parameters.get("properties") else {
            return false;
        };
        (tool.name == "run_validation"
            || tool.name == "run"
                && properties["target"]["enum"]
                    .as_array()
                    .is_some_and(|a| a.iter().any(|v| v == "validation")))
            && properties["program"]["enum"]
                .as_array()
                .is_none_or(|a| a.iter().any(|v| v == "node"))
    })
}

// Skip allocating a worker for ordinary conversations, quick checks and unrelated files.
pub(super) fn candidate(request: &ModelRequest, reviewer: bool) -> bool {
    node_validation(request)
        && request
            .messages
            .iter()
            .rev()
            .take(2 * ACTIVE_FILES)
            .any(|m| {
                matches!(m, Message::Assistant { calls, .. } if calls.iter().any(|c| {
                    let tracked = if reviewer { c.name == "read_file" } else {
                        matches!(c.name.as_str(), "write_file" | "edit_file")
                    };
                    tracked && path(c).is_some_and(script) && request.tools.iter().any(|t| t.name == c.name)
                }))
            })
}

/// Scoped to one running invocation. Caching analysis never proves visibility,
/// consumes a new read, stores a file body or survives a restart.
#[derive(Default)]
pub struct AdviceCache {
    entries: BTreeMap<(String, String), Arc<FileAdvice>>,
}

impl AdviceCache {
    fn analyze(&mut self, path: &str, hash: &str, source: &str) -> Arc<FileAdvice> {
        let key = (path.to_owned(), hash.to_owned());
        if let Some(record) = self.entries.get(&key) {
            return record.clone();
        }
        if self.entries.len() >= ACTIVE_FILES {
            self.entries.pop_first();
        }
        let found = Arc::new(if script(path) {
            FileAdvice {
                probes: javascript_probes(path, source),
                groups: None,
            }
        } else {
            python_advice(path, source)
        });
        self.entries.insert(key, found.clone());
        found
    }

    pub(super) fn project(
        &mut self,
        audience: Audience<'_>,
        request: &mut ModelRequest,
        spare: &mut u64,
        autonomous: bool,
    ) -> Offers {
        let run = request.tools.iter().find(|t| t.name == "run");
        let validation = run.is_some_and(|t| {
            t.parameters["properties"]["target"]["enum"]
                .as_array()
                .is_some_and(|modes| modes.iter().any(|mode| mode == "validation"))
        });
        let suites = run.is_some_and(|t| t.parameters["properties"].get("test_set").is_some());
        let mut visible = Projection {
            node: node_validation(request),
            feedback: (validation && autonomous).then(Feedback::default),
            ..Default::default()
        };
        let mut next = [].iter();
        let mut start = 0;
        let mut examined = 0;
        for (i, message) in request.messages.iter().enumerate().rev() {
            if let Message::Assistant { calls, .. } = message {
                examined += calls.len();
                if examined > ACTIVE_FILES {
                    start = i + 1;
                    while start < request.messages.len()
                        && matches!(request.messages[start], Message::Tool { .. })
                    {
                        start += 1;
                    }
                    break;
                }
            }
        }
        for message in &mut request.messages[start..] {
            match message {
                Message::Assistant { calls, .. } => next = calls.iter(),
                Message::Tool {
                    call_id,
                    content,
                    failed,
                } => {
                    let Some(call) = next.next().filter(|c| &c.call_id == call_id) else {
                        return Offers::default();
                    };
                    // An argument rejection ran no tool. Retain the previous offer only
                    // for that local refusal. A real edit failure can signal a stale file.
                    if *failed
                        && matches!(call.name.as_str(), "edit" | "write")
                        && let [Content::Text(text)] = content.as_slice()
                        && let Ok(error) = serde_json::from_str::<Value>(text)
                        && error["failure_kind"] == "invalid_arguments"
                        && error["error"].is_string()
                        && error.get("operation_id").is_none()
                    {
                        continue;
                    }
                    match (call.name.as_str(), content.as_mut_slice()) {
                        ("read" | "write" | "edit", [Content::Text(result)])
                            if !*failed && matches!(audience, Audience::Compact(_)) =>
                        {
                            visible.file(self, audience, call, result, suites, spare);
                        }
                        ("read_file" | "write_file" | "edit_file", [Content::Text(result)])
                            if !*failed
                                && !matches!(audience, Audience::Compact(_))
                                && path(call).is_some_and(script)
                                && request.tools.iter().any(|t| t.name == call.name) =>
                        {
                            visible.file(self, audience, call, result, false, spare);
                        }
                        ("run", [Content::Text(result)])
                            if call
                                .arguments
                                .get("target")
                                .is_none_or(|s| s == "validation") =>
                        {
                            visible.tested(call, result, *failed, spare);
                        }
                        (
                            "delete_file" | "delete_directory" | "write" | "edit" | "write_file"
                            | "edit_file",
                            _,
                        ) => {
                            if let Some(path) = path(call) {
                                visible.drop_tree(path);
                            } else {
                                visible.invalidate();
                            }
                        }
                        ("run" | "run_shell" | "git_pull" | "run_workflow", _) => {
                            visible.invalidate()
                        }
                        (name, _) if name.starts_with("mcp_tool_") => visible.invalidate(),
                        _ => {}
                    }
                }
                _ => next = [].iter(),
            }
        }
        visible.offers
    }
}

pub(super) struct Source {
    pub text: String,
    pub advice: Arc<FileAdvice>,
    pub written: bool,
}

struct ObservedInputs {
    id: String,
    paths: Vec<String>,
    named_test: bool,
}

#[derive(Default)]
struct Projection {
    node: bool,
    inspected: usize,
    offers: Offers,
    bodies: BTreeMap<String, Source>,
    feedback: Option<Feedback>,
    validated: VecDeque<ObservedInputs>,
}

fn path(call: &ToolCall) -> Option<&str> {
    let path = call.arguments.get("path")?.as_str()?;
    (path.len() <= 4096
        && path.split('/').all(|s| !matches!(s, "" | "." | ".."))
        && !path.contains(['\\', ':', '*', '?', '[', ']', '\0']))
    .then_some(path)
}

pub(super) fn below(parent: &str, path: &str) -> bool {
    parent == "."
        || parent == path
        || path
            .strip_prefix(parent)
            .is_some_and(|s| s.starts_with('/'))
}

fn body(previous: Option<&str>, call: &ToolCall, row: &Value) -> Option<String> {
    let args = &call.arguments;
    if args.get("encoding").is_some_and(|s| s != "utf-8") {
        return None;
    }
    let text = match call.name.as_str() {
        "write" | "write_file" => args
            .get("content")?
            .as_str()
            .filter(|s| s.len() <= SOURCE_LIMIT)?
            .to_owned(),
        "read" | "read_file"
            if row["start_line"] == 1 && row["next_line"].is_null() && row["truncated"] != true =>
        {
            row["text"]
                .as_str()
                .filter(|s| s.len() <= SOURCE_LIMIT)?
                .to_owned()
        }
        "edit" | "edit_file" => {
            let mut text = previous?.to_owned();
            if row["before_digest"] != bytes_digest(text.as_bytes()) {
                return None;
            }
            let edits = args.get("edits")?.as_array()?;
            if edits.is_empty() || edits.len() > 64 {
                return None;
            }
            for edit in edits {
                let old = edit["old_text"].as_str().filter(|v| !v.is_empty())?;
                let new = edit["new_text"].as_str()?;
                let count = text.matches(old).count();
                if count == 0
                    || count != 1 && edit["replace_all"] != true
                    || (text.len() - count * old.len())
                        .checked_add(new.len().checked_mul(count)?)?
                        > SOURCE_LIMIT
                {
                    return None;
                }
                text = text.replace(old, new);
            }
            text
        }
        _ => return None,
    };
    (text.len() <= SOURCE_LIMIT && bytes_digest(text.as_bytes()) == row["digest"]).then_some(text)
}

fn publish(result: &mut String, row: &Value, spare: &mut u64) -> bool {
    let expanded = row.to_string();
    let size = |text: &str| {
        estimate(&Message::Tool {
            call_id: String::new(),
            content: vec![text.into()],
            failed: false,
        })
    };
    let extra = size(&expanded).saturating_sub(size(result));
    if extra > *spare {
        return false;
    }
    *spare -= extra;
    *result = expanded;
    true
}

impl Projection {
    fn invalidate(&mut self) {
        self.offers = Offers::default();
        self.bodies.clear();
        self.validated.clear();
    }
    fn drop_tree(&mut self, path: &str) {
        self.offers.files.retain(|p, _| !below(path, p));
        self.offers
            .suites
            .retain(|_, v| !matches!(v, Binding::Suite{path:p,..} if below(path,p)));
        self.bodies.retain(|p, _| !below(path, p));
    }

    fn tested(&mut self, call: &ToolCall, result: &mut String, failed: bool, spare: &mut u64) {
        let Ok(mut row) = serde_json::from_str::<Value>(result) else {
            return;
        };
        let Some(id) = row["process_id"].as_str() else {
            return;
        };
        if row["termination"] != "completed" || (failed && row["exit_code"] == 0) {
            return;
        }
        let inputs: Vec<String> =
            if let Some(paths) = call.arguments.get("input_paths").and_then(Value::as_array) {
                paths
                    .iter()
                    .filter_map(Value::as_str)
                    .map(str::to_owned)
                    .collect()
            } else if let Some(dir) = zeekagent_tools::inferred_unittest_root(&call.arguments) {
                vec![dir.to_owned()]
            } else if let Some(Binding::Suite { path, .. }) = call
                .arguments
                .get("test_set")
                .and_then(Value::as_str)
                .and_then(|code| self.offers.suites.get(code))
            {
                path.rsplit_once('/')
                    .map(|(dir, _)| vec![dir.into()])
                    .unwrap_or_default()
            } else {
                return;
            };
        // "changed inputs" invalidates an earlier observation. It conveys
        // no assertion that a process executed tests or satisfied a requirement.
        let named_test = row["stderr_preview_truncated"] == false
            && row["stderr_truncated"] == false
            && (call.arguments.contains_key("test_set")
                || call
                    .arguments
                    .get("program")
                    .is_some_and(|v| v == "python" || v == "python3"))
            && row["stderr"]
                .as_str()
                .is_some_and(|s| !passing_unittests(s).is_empty());
        let passed = !failed
            && row["exit_code"] == 0
            && !inputs.is_empty()
            && row["new_process_started"] == true
            && row["reused_measurement"] != true
            && (self.feedback.is_some() || named_test);
        let feedback = self.feedback.as_mut().and_then(|notes| {
            notes.observe(Execution {
                call,
                result: &row,
                inputs: &inputs,
                sources: &self.bodies,
            })
        });
        if passed {
            if self.validated.len() >= ACTIVE_FILES {
                self.validated.pop_front();
            }
            self.validated.push_back(ObservedInputs {
                id: id.to_owned(),
                paths: inputs,
                named_test,
            });
        }
        if let Some(info) = feedback {
            row["execution_feedback"] = info;
            publish(result, &row, spare);
        }
    }

    fn file(
        &mut self,
        cache: &mut AdviceCache,
        audience: Audience<'_>,
        call: &ToolCall,
        result: &mut String,
        validation: bool,
        spare: &mut u64,
    ) {
        let Some(path) = path(call) else { return };
        let prior = self.bodies.remove(path);
        self.drop_tree(path);
        if *spare == 0 || self.offers.files.len() >= ACTIVE_FILES {
            return;
        }
        let Ok(mut row) = serde_json::from_str::<Value>(result) else {
            return;
        };
        let writing = !matches!(call.name.as_str(), "read" | "read_file");
        if matches!(audience, Audience::Reviewer) && (writing || !row["operation_id"].is_string()) {
            return;
        }
        if row["path"] != path
            || row.get("revision_ref").is_some()
            || row.get("input_probes").is_some()
            || row.get("error").is_some()
            || writing
                && (!matches!(row["status"].as_str(), Some("created" | "updated"))
                    || !row["operation_id"].is_string())
        {
            return;
        }
        let Some(hash) = row["digest"]
            .as_str()
            .filter(|v| {
                v.strip_prefix("sha256:")
                    .is_some_and(|s| s.len() == 64 && s.bytes().all(|c| c.is_ascii_hexdigit()))
            })
            .map(str::to_owned)
        else {
            return;
        };
        let short = if let Audience::Compact(scope) = audience {
            let short = suffix(scope, path, &hash);
            row["revision_ref"] = json!(format!("rev:{short}"));
            Some(short)
        } else {
            None
        };
        let changed = writing && row["before_digest"] != hash;
        if changed && (validation || self.feedback.is_some()) {
            let mut checks = Vec::new();
            let mut commands = Vec::new();
            self.validated.retain(|prior| {
                let affected = prior.paths.iter().any(|root| below(root, path));
                if affected {
                    let ids = if prior.named_test {
                        &mut checks
                    } else {
                        &mut commands
                    };
                    ids.push(prior.id.clone());
                }
                !affected
            });
            for (field, ids) in [
                ("check_changed_inputs", checks),
                ("command_inputs_changed", commands),
            ] {
                if !ids.is_empty() {
                    row[field] = json!(&ids[ids.len().saturating_sub(4)..]);
                }
            }
        }
        let mut selections = Vec::new();
        if (validation && path.ends_with(".py") || self.node && script(path))
            && self.inspected < MAX_INSPECTED_BYTES
            && let Some(source) = body(prior.as_ref().map(|p| p.text.as_str()), call, &row)
            && source.len() <= MAX_INSPECTED_BYTES - self.inspected
        {
            self.inspected += source.len();
            let advice = cache.analyze(path, &hash, &source);
            if changed || matches!(audience, Audience::Reviewer) {
                let new = advice
                    .probes
                    .iter()
                    .filter(|probe| {
                        prior.as_ref().is_none_or(|a| {
                            !a.advice
                                .probes
                                .iter()
                                .any(|old| old.kind == probe.kind && old.inputs == probe.inputs)
                        })
                    })
                    .collect::<Vec<_>>();
                if !new.is_empty() {
                    row["input_probes"] = json!(new);
                }
            }
            if let (Some(short), Some(groups)) = (&short, &advice.groups) {
                let quick = format!("quick:{short}");
                let bench = format!("benchmark:{short}");
                row["test_sets"] = json!({"quick":quick,"benchmark":bench,
                    "quick_count":groups.quick.len(),"deferred_in_quick":groups.benchmark});
                for (key, methods, benchmark) in [
                    (quick, &groups.quick, false),
                    (bench, &groups.benchmark, true),
                ] {
                    selections.push((
                        key,
                        Binding::Suite {
                            path: path.into(),
                            digest: hash.clone(),
                            selectors: methods.clone(),
                            benchmark,
                        },
                    ));
                }
            }
            let written = changed
                || prior
                    .as_ref()
                    .is_some_and(|p| p.written && p.text == source);
            self.bodies.insert(
                path.into(),
                Source {
                    text: source,
                    advice,
                    written,
                },
            );
        }
        if short.is_none() {
            if row.get("input_probes").is_some() {
                publish(result, &row, spare);
            }
            return;
        }
        if !publish(result, &row, spare) {
            self.bodies.remove(path);
            return;
        }
        self.offers.files.insert(path.into(), hash);
        for (key, selection) in selections {
            if self.offers.suites.insert(key, selection).is_some() {
                self.offers.suites.clear();
                break;
            }
        }
    }
}
