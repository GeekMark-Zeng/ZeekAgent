//! Resolve otherwise ambiguous CLI assignments from authenticated observations.
use super::{Entry, auxiliary, entry, implicit_source, instruction_text, requested};
use crate::{
    ExecutionOutput, Facts, Issue, Kind, Plan, TestIndex, Viewport, benchmark_name,
    command::{NodeRunner, launch_reference, node_launch_count, python_arguments},
    named_measurement,
    receipts::{Index, Proof},
};
use regex::Regex;
use std::{collections::BTreeSet, sync::LazyLock};

fn requires_launch(plan: &Plan) -> bool {
    static CLI: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)(?:\b(?:python|node(?:\.js)?)\s+)?(?:\b(?:cli|command[ -]line)\b|\u547d\u4ee4\u884c)")
            .unwrap()
    });
    static GRAPHICAL: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:gui|(?:browser |desktop |web )?ui|graphical (?:user )?interface|",
            r"(?:desktop|web) app(?:lication)?)\b"
        ))
        .unwrap()
    });
    let has_product_change = plan.changed_paths.iter().any(|p| implicit_source(p));
    plan.requires_process
        && plan.isolated
        && !plan.changed_paths.iter().any(|p| super::web_source(p))
        && !plan.coverage.iter().any(|rule| rule.browser_required)
        && !plan.criteria.iter().any(|rule| {
            rule.viewport != Viewport::Any
                || matches!(
                    rule.kind,
                    Kind::Navigation
                        | Kind::Appearance
                        | Kind::Touch
                        | Kind::BackupRestore
                        | Kind::Rendered
                        | Kind::Keyboard
                )
        })
        && !plan.original.values().any(|text| {
            super::requests_ui(text, None) || requested(&instruction_text(text), &GRAPHICAL)
        })
        && plan.passages.iter().any(|passage| {
            if !passage.requires_execution {
                return false;
            }
            let text = instruction_text(&passage.text);
            let runtime = super::Runtimes::requested(&passage.text);
            super::module_command(&passage.text)
                || runtime.node
                || runtime.python
                || (has_product_change && requested(&text, &CLI))
        })
}

impl Plan {
    /// An unknown or ambiguous program cannot satisfy a required launch.
    /// A library or a browser, on its own, need not provide a CLI.
    pub fn requires_cli_launch(&self) -> bool {
        self.cli_entry.is_some() || requires_launch(self)
    }

    /// Existing programs need the same launch evidence even if only tests
    /// changed. The visible set never extends a grant or nominates a file.
    pub(crate) fn cli_sources(&self) -> &BTreeSet<String> {
        if self.changed_paths.iter().any(|p| implicit_source(p)) {
            &self.changed_paths
        } else {
            &self.readable
        }
    }

    fn launch_candidates(&self) -> Option<Entry<'_>> {
        if self.cli_entry.is_some()
            || (self.observer != self.developer && !self.observer.independent_of(&self.developer))
            || !requires_launch(self)
        {
            return None;
        }
        let candidates = self.cli_sources();
        match entry(&self.original, candidates) {
            assigned @ Entry::Multiple(_) => Some(assigned),
            // A conventional or explicit entry in the changed set should
            // already have been selected. Do not replace it by observation.
            Entry::Assigned(path)
                if !self.changed_paths.iter().any(|p| implicit_source(p))
                    && candidates.contains(path) =>
            {
                Some(Entry::Assigned(path))
            }
            _ => None,
        }
    }

    pub fn permits_cli_inference(&self) -> bool {
        self.launch_candidates().is_some()
    }

    /// Bound the cost of inspecting a launch and recheck all surviving
    /// inputs. A verified deletion may explain an obsolete input list, but
    /// only the unmodified list goes to the authoritative receipt index.
    fn launch_inputs(&self, inputs: &[String]) -> Option<crate::Manifest> {
        let current = &self.snapshot.manifest;
        if let Some(view) = current.project(inputs) {
            return Some(view);
        }
        if inputs.iter().collect::<BTreeSet<_>>().len() != inputs.len() {
            return None;
        }
        let removed = self.removed_files();
        let remaining = inputs
            .iter()
            .filter(|path| !removed.contains_key(path.as_str()))
            .cloned()
            .collect::<Vec<_>>();
        let view = current.project(&remaining)?;
        view.files
            .keys()
            .all(|path| self.readable.contains(path))
            .then_some(view)
    }

    /// A candidate does not grant coverage. After the caller freezes it, every
    /// actual observation must still pass the normal per-criterion gates.
    pub fn observed_cli_entry(&self, facts: &Facts) -> Option<String> {
        let candidates = self.launch_candidates()?;
        let allowed = self.cli_sources();
        let allowed_entry = |path: &str| match candidates {
            Entry::Assigned(expected) => path == expected,
            Entry::Multiple(runtimes) => runtimes.allows(path),
            Entry::Excluded => false,
        };
        if !facts.unresolved_failures.is_empty() {
            return None;
        }
        self.validate().ok()?;
        // Bound work before building the receipt index. Never decide from a
        // prefix of the offered launch records.
        let mut candidates = Vec::new();
        let mut bytes = 4 * 1024 * 1024usize;
        for process in &facts.processes {
            if process.scope != self.scope {
                continue;
            }
            if !process.completed && !process.reconciled {
                return None;
            }
            let ExecutionOutput::Command {
                launch_refs,
                stdout,
                stderr,
                ..
            } = &process.output
            else {
                return None;
            };
            if launch_refs.is_empty() {
                continue;
            }
            if python_arguments(process).is_none() {
                NodeRunner::parse(process)?;
            }
            if candidates.len() == 16 || launch_refs.len() > 1024 {
                return None;
            }
            bytes = bytes.checked_sub(stdout.len())?.checked_sub(stderr.len())?;
            let closed = self.launch_inputs(&process.input_paths)?;
            for path in closed.files.keys().filter(|p| crate::suite_language(p)) {
                bytes = bytes.checked_sub(facts.sources.get(path).map_or(0, String::len))?;
            }
            candidates.push((process, launch_refs));
        }
        if candidates.is_empty() {
            return None;
        }
        let ids = candidates
            .iter()
            .map(|(p, _)| p.process_id.as_str())
            .collect::<Vec<_>>();
        let index = Index::build(self, facts, &ids);
        let mut selected: Option<&str> = None;
        let mut developer_check = false;
        let mut remaining = 16_384usize;
        for &(process, references) in &candidates {
            let valid = match index.get(&process.process_id) {
                Ok(proof) => proof,
                // Inputs is emitted only after ownership, authorization and
                // environment checks. A different digest or a verified removal
                // can retire an observation only after a fresh developer run. All
                // current launches (including a reviewer's) must still agree.
                Err(Issue::Inputs)
                    if process.successful()
                        && crate::hex_id(&process.input_digest, "sha256:")
                        && process.arguments["input_paths"]
                            == serde_json::json!(process.input_paths)
                        && matches!(
                            process.output,
                            ExecutionOutput::Command { complete: true, .. }
                        )
                        && candidates.iter().any(|(later, _)| {
                            later.sequence > process.sequence
                                && later.actor == self.developer
                                && index.get(&later.process_id).is_ok()
                        }) =>
                {
                    continue;
                }
                Err(_) => return None,
            };
            let Proof::Command(tests) = &valid.proof else {
                return None;
            };
            let ExecutionOutput::Command { stderr_digest, .. } = &process.output else {
                return None;
            };
            let products = valid
                .inputs
                .files
                .keys()
                .filter(|path| {
                    allowed.contains(*path)
                        && self.readable.contains(*path)
                        && allowed_entry(path)
                        && implicit_source(path)
                        && path.rsplit('/').next() != Some("__init__.py")
                })
                .collect::<Vec<_>>();
            if NodeRunner::parse(process).is_some() {
                let suites = tests
                    .sources()
                    .map(|(file, _)| file)
                    .collect::<BTreeSet<_>>();
                let mut total = 0;
                let mut bound = BTreeSet::new();
                for suite in suites {
                    for &path in &products {
                        remaining = remaining.checked_sub(1)?;
                        let count = node_launch_count(process, suite, path);
                        if count == 0 {
                            continue;
                        }
                        if selected.is_some_and(|prior| prior != path) {
                            return None;
                        }
                        selected = Some(path);
                        total += count;
                        bound.insert(suite);
                    }
                }
                if total != references.len() {
                    return None;
                }
                let checked = TestIndex::observe(process, &valid.inputs, facts, Some(selected?));
                for (test, name) in checked.sources() {
                    if checked.get(test, name)?.launches > 0 {
                        bound.remove(test);
                        developer_check |= process.actor == self.developer
                            && !auxiliary(test)
                            && !name.split('.').any(benchmark_name);
                    }
                }
                if !bound.is_empty() {
                    return None;
                }
                continue;
            }
            let mut observed = Vec::new();
            for (test, name) in tests.sources() {
                for &path in &products {
                    remaining = remaining.checked_sub(1)?;
                    if [1, 2].into_iter().any(|n| {
                        references.contains(&launch_reference(
                            process,
                            stderr_digest,
                            name,
                            path,
                            n,
                        ))
                    }) {
                        if selected.is_some_and(|other| other != path) {
                            return None;
                        }
                        selected = Some(path);
                        observed.push((test, name));
                    }
                }
            }
            // Every launch must identify the same file. An unaccounted-for
            // child could be a different entry outside the authorized candidates.
            if observed.len() != references.len() {
                return None;
            }
            let path = selected?;
            // Reuse the exact AST checks used by assessment, including helper
            // reachability, a real assertion and the observed launch count.
            let checked = TestIndex::observe(process, &valid.inputs, facts, Some(path));
            let measurement = named_measurement(&process.arguments);
            for (test, name) in observed {
                if checked.get(test, name)?.launches == 0 {
                    return None;
                }
                // Reviewers can corroborate or contradict the observed path.
                // Only the original developer's own check can nominate it.
                developer_check |= process.actor == self.developer
                    && !measurement
                    && !auxiliary(test)
                    && !name.split('.').any(benchmark_name);
            }
        }
        let entry = selected?;
        let source = facts.sources.get(entry)?;
        (developer_check
            && !source.trim().is_empty()
            && self
                .snapshot
                .manifest
                .files
                .get(entry)?
                .matches(source.as_bytes()))
        .then(|| entry.to_owned())
    }
}
