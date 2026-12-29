//! An offer exists only in the projection that supplied the proposal.
//! The provider's original call stays untouched for signed continuations.
//! Only selected, fully resolved arguments survive a pause, never the catalog.
mod feedback;
mod projection;
use crate::{Cursor, Input, Step, state::signature};
pub use projection::AdviceCache;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_model_api::{ModelProfile, ToolCall};
use zeekagent_tools::{Invalid, Request, Surface};
use zeekagent_verification::{Coverage, TestSupplement, digest};

pub(crate) fn supplement_tool(name: &str) -> bool {
    matches!(
        name,
        "read_file"
            | "list_directory"
            | "search_content"
            | "search_files"
            | "read_artifact"
            | "edit_file"
            | "run_validation"
            | "manage_context"
            | "submit_verification"
            | "report_to_coordinator"
            | "list_handoffs"
            | "read_handoff"
    )
}

fn supplements_existing_text(edit: &serde_json::Value) -> bool {
    let (Some(old), Some(new)) = (edit["old_text"].as_str(), edit["new_text"].as_str()) else {
        return false;
    };
    edit["replace_all"] != true
        && !old.trim().is_empty()
        && (new.strip_prefix(old).is_some_and(|s| {
            (s.starts_with('\n') || s.starts_with("\r\n")) && !s.trim().is_empty()
        }) || new
            .strip_suffix(old)
            .is_some_and(|s| s.ends_with('\n') && !s.trim().is_empty()))
}

#[derive(Default)]
pub(crate) struct Offers {
    files: BTreeMap<String, String>,
    suites: BTreeMap<String, Binding>,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub(crate) enum Binding {
    Revision {
        digest: String,
    },
    Suite {
        path: String,
        digest: String,
        selectors: Vec<String>,
        benchmark: bool,
    },
}

fn suffix(scope: &str, path: &str, hash: &str) -> String {
    digest(&json!(["visible-file/1", scope, path, hash]))[7..23].to_owned()
}

impl Offers {
    fn binding(&self, call: &ToolCall, scope: &str) -> Option<Binding> {
        let args = &call.arguments;
        match call.name.as_str() {
            "edit" | "write" => {
                let path = args.get("path")?.as_str()?;
                let hash = self.files.get(path)?;
                let token = format!("rev:{}", suffix(scope, path, hash));
                (args.get("expected_digest")? == &token).then(|| Binding::Revision {
                    digest: hash.clone(),
                })
            }
            "run" => self.suites.get(args.get("test_set")?.as_str()?).cloned(),
            _ => None,
        }
    }
}

impl Binding {
    fn valid(&self) -> bool {
        let hash = match self {
            Self::Revision { digest } => digest,
            Self::Suite {
                path,
                digest,
                selectors,
                benchmark,
            } => {
                let Some((dir, filename)) = path.rsplit_once('/') else {
                    return false;
                };
                let Some(module) = filename.strip_suffix(".py") else {
                    return false;
                };
                if !identifier(module)
                    || !module.starts_with("test_")
                    || path.contains(['\\', ':', '*', '?', '[', ']', '\0'])
                    || path.len() > 4096
                    || dir
                        .split('/')
                        .any(|s| s.is_empty() || s.ends_with(['.', ' ']))
                    || selectors.is_empty()
                    || selectors.len() > if *benchmark { 8 } else { 128 }
                    || !selectors.windows(2).all(|p| p[0] < p[1])
                {
                    return false;
                }
                for target in selectors {
                    let mut parts = target.split('.');
                    let (Some(stem), Some(class), Some(method), None) =
                        (parts.next(), parts.next(), parts.next(), parts.next())
                    else {
                        return false;
                    };
                    if stem != module
                        || target.len() > 160
                        || !identifier(class)
                        || !identifier(method)
                        || !method.starts_with("test")
                        || zeekagent_verification::benchmark_name(method) != *benchmark
                    {
                        return false;
                    }
                }
                digest
            }
        };
        hash.strip_prefix("sha256:")
            .is_some_and(|h| h.len() == 64 && h.bytes().all(|ch| ch.is_ascii_hexdigit()))
    }

    fn resolve(&self, call: &ToolCall, scope: &str) -> Option<ToolCall> {
        if !self.valid() {
            return None;
        }
        let mut normalized = call.clone();
        let args = &mut normalized.arguments;
        match self {
            Binding::Revision { digest } if matches!(call.name.as_str(), "write" | "edit") => {
                let path = args.get("path")?.as_str()?;
                if args.get("expected_digest")? != &format!("rev:{}", suffix(scope, path, digest)) {
                    return None;
                }
                args.insert("expected_digest".into(), json!(digest));
            }
            Binding::Suite {
                path,
                digest,
                selectors,
                benchmark,
            } if call.name == "run" => {
                let (cwd, _) = path.rsplit_once('/')?;
                let category = if *benchmark { "benchmark" } else { "quick" };
                let key = format!("{category}:{}", suffix(scope, path, digest));
                if args.remove("test_set")? != key
                    || args.get("target").is_some_and(|t| t != "validation")
                    || args.get("cwd").is_some_and(|p| p != cwd)
                    || args.get("program").is_some_and(|p| p != "python")
                    || args.keys().any(|k| {
                        !matches!(
                            k.as_str(),
                            "cwd"
                                | "program"
                                | "input_paths"
                                | "timeout_seconds"
                                | "target"
                                | "remeasure_process_id"
                        )
                    })
                {
                    return None;
                }
                let invocation = ["-B", "-m", "unittest", "-v"]
                    .into_iter()
                    .chain(selectors.iter().map(String::as_str))
                    .collect::<Vec<_>>();
                args.insert("program".into(), json!("python"));
                args.insert("cwd".into(), json!(cwd));
                args.insert("argv".into(), json!(invocation));
                args.entry("input_paths").or_insert_with(|| json!([cwd]));
            }
            _ => return None,
        }
        Some(normalized)
    }
}

fn identifier(id: &str) -> bool {
    id.as_bytes()
        .first()
        .is_some_and(|c| *c == b'_' || c.is_ascii_alphabetic())
        && id.bytes().all(|c| c == b'_' || c.is_ascii_alphanumeric())
}

impl AdviceCache {
    pub fn review_candidate(request: &zeekagent_model_api::ModelRequest) -> bool {
        projection::candidate(request, true)
    }

    /// Independent readers only see advice from their own retained, complete reads.
    pub fn review(
        request: &mut zeekagent_model_api::ModelRequest,
        context: &mut zeekagent_context::ActorProjection,
    ) {
        let available = context.remaining_input;
        if available > 0 {
            Self::default().project(
                projection::Audience::Reviewer,
                request,
                &mut context.remaining_input,
                false,
            );
            context.estimated_input += available - context.remaining_input;
        }
    }
}

impl Input {
    pub fn advice_candidate(&self) -> bool {
        self.offer_scope.is_some() || projection::candidate(&self.request, false)
    }

    /// Append only to existing visible results and respect the remaining
    /// physical context capacity. A hint never evicts an original message.
    pub fn advise(&mut self, profile: &ModelProfile, cache: &mut AdviceCache) {
        let audience = match self.offer_scope.as_deref() {
            Some(scope) => projection::Audience::Compact(scope),
            None if projection::candidate(&self.request, false) => projection::Audience::Standard,
            None => return,
        };
        let Some(capacity) = profile.input_capacity(profile.max_output_tokens) else {
            return;
        };
        let mut spare = capacity.saturating_sub(self.estimated_input);
        if spare == 0 {
            return;
        }
        self.offers = cache.project(audience, &mut self.request, &mut spare, self.self_checks);
        self.estimated_input = capacity - spare;
    }
}

impl Cursor {
    pub(crate) fn offer_scope(&self) -> String {
        digest(&json!([self.run, self.generation, self.actor]))
    }

    pub(crate) fn bound_signature(&self, key: String) -> String {
        match self.selections.get(&key) {
            None => key,
            Some(choice) => format!(
                "selection:{}",
                digest(&json!([self.offer_scope(), key, choice]))
            ),
        }
    }

    pub(crate) fn valid_bindings(&self) -> bool {
        if self.selections.is_empty() {
            return !self.expected.iter().any(|s| s.starts_with("selection:"));
        }
        if self.step() != Step::Tools || self.selections.len() > self.expected.len() {
            return false;
        }
        let mut pending = self
            .expected
            .iter()
            .filter(|s| s.starts_with("selection:"))
            .collect::<BTreeSet<_>>();
        pending.len() == self.selections.len()
            && self.selections.iter().all(|(sig, choice)| {
                sig.len() == 64
                    && sig.bytes().all(|s| s.is_ascii_hexdigit())
                    && choice.valid()
                    && pending.remove(&self.bound_signature(sig.clone()))
            })
    }

    /// Resolve only keys the caller just saw. Live authorization is checked
    /// again by the host using the expanded ordinary tool request.
    pub fn bind_visible(&mut self, input: &Input, calls: &[ToolCall]) {
        let Some(scope) = &input.offer_scope else {
            return;
        };
        if &self.offer_scope() != scope {
            return;
        }
        for (i, call) in calls.iter().enumerate() {
            if let Some(choice) = input.offers.binding(call, scope)
                && let Ok(key) = signature(call)
                && self.expected.get(i) == Some(&key)
                && choice.resolve(call, scope).is_some()
            {
                self.selections.insert(key.clone(), choice);
                self.expected[i] = self.bound_signature(key);
            }
        }
    }

    pub fn test_supplement(&self) -> Option<&serde_json::Value> {
        self.repair.as_ref()?.get("test_only")
    }

    pub(crate) fn supplement_target(
        &self,
    ) -> Result<(TestSupplement, &'static Coverage), crate::Error> {
        let value = self.test_supplement().ok_or(crate::Error::Invalid)?;
        if value.get("coverage_id").is_some_and(|v| !v.is_string()) {
            return Err(crate::Error::Invalid);
        }
        let target: TestSupplement =
            serde_json::from_value(value.clone()).map_err(|_| crate::Error::Invalid)?;
        let policy = target.rule().ok_or(crate::Error::Invalid)?;
        Ok((target, policy))
    }

    /// Reconstruct instructions from local policy even on resumption. Never
    /// read a requirement or a model's explanation from the saved proposal.
    pub fn supplement_context(&self) -> Result<Option<serde_json::Value>, crate::Error> {
        if self.test_supplement().is_none() {
            return Ok(None);
        }
        let (target, policy) = self.supplement_target()?;
        Ok(Some(json!({
            "coverage_id":policy.id, "requirement":policy.requirement,
            "path":target.path, "digest":target.digest
        })))
    }

    pub fn resolve_tool(&self, surface: &Surface, call: &ToolCall) -> Result<Request, Invalid> {
        self.verify(call).map_err(|_| Invalid::Arguments)?;
        if self.test_supplement().is_some() {
            let (target, _) = self.supplement_target().map_err(|_| Invalid::Unavailable)?;
            let action = surface.resolve(call)?;
            if !supplement_tool(&action.name) {
                return Err(Invalid::Unavailable);
            }
            if action.name == "run_validation"
                && !action.arguments["input_paths"]
                    .as_array()
                    .is_some_and(|paths| {
                        paths
                            .iter()
                            .filter_map(serde_json::Value::as_str)
                            .any(|p| target.covered_by(p))
                    })
            {
                return Err(Invalid::Unavailable);
            }
            if action.name == "edit_file" {
                let args = &action.arguments;
                if args["path"] != target.path
                    || args["expected_digest"] != target.digest
                    || !args["edits"].as_array().is_some_and(|edits| {
                        edits.len() == 1 && supplements_existing_text(&edits[0])
                    })
                {
                    return Err(Invalid::Unavailable);
                }
            }
            return Ok(action);
        }
        if self.selections.is_empty() {
            return surface.resolve(call);
        }
        let key = signature(call).map_err(|_| Invalid::Arguments)?;
        let Some(binding) = self.selections.get(&key) else {
            return surface.resolve(call);
        };
        if !surface.local_selections()
            || matches!(binding, Binding::Suite { .. }) && !surface.test_selections()
        {
            return Err(Invalid::Unavailable);
        }
        let selected = binding
            .resolve(call, &self.offer_scope())
            .ok_or(Invalid::Arguments)?;
        surface.resolve(&selected)
    }

    pub fn suite_source(&self, call: &ToolCall) -> Option<(String, String)> {
        if self.selections.is_empty() || call.name != "run" {
            return None;
        }
        self.verify(call).ok()?;
        match self.selections.get(&signature(call).ok()?)? {
            Binding::Suite { path, digest, .. } => Some((path.clone(), digest.clone())),
            _ => None,
        }
    }
}
