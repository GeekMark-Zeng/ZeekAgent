//! Resolve otherwise ambiguous CLI assignments from authenticated observations.
use super::{Entry, entry, instruction_text, product_source, requested};
use crate::{
    ExecutionOutput, Facts, Issue, Kind, Plan, TestIndex, Viewport, benchmark_name,
    command::{launch_reference, python_arguments},
    named_measurement,
    receipts::{Index, Proof},
};
use regex::Regex;
use std::sync::LazyLock;

fn requires_launch(plan: &Plan) -> bool {
    static CLI: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)(?:\bpython\s+)?(?:\b(?:cli|command[ -]line)\b|\u547d\u4ee4\u884c)")
            .unwrap()
    });
    static GRAPHICAL: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:gui|(?:browser |desktop |web )?ui|graphical (?:user )?interface|",
            r"(?:desktop|web) app(?:lication)?)\b"
        ))
        .unwrap()
    });
    plan.requires_process
        && plan.isolated
        && plan.changed_paths.iter().any(|p| product_source(p))
        && !plan.changed_paths.iter().any(|p| super::web_source(p))
        && !plan.coverage.iter().any(|rule| rule.browser_required)
        && !plan.criteria.iter().any(|rule| {
            rule.viewport != Viewport::Any
                || matches!(
                    rule.kind,
                    Kind::Navigation | Kind::Appearance | Kind::Touch | Kind::BackupRestore
                )
        })
        && !plan.original.values().any(|text| {
            super::requests_ui(text, None) || requested(&instruction_text(text), &GRAPHICAL)
        })
        && plan.passages.iter().any(|passage| {
            passage.requires_execution && requested(&instruction_text(&passage.text), &CLI)
        })
}

// Names can only exclude a transient or measurement script. They cannot
// nominate an entry or make a test count as a launch.
fn auxiliary(path: &str) -> bool {
    path.split('/').any(|part| {
        let stem = part.strip_suffix(".py").unwrap_or(part).replace('-', "_");
        part.starts_with('.')
            || benchmark_name(&stem)
            || stem.split('_').any(|word| {
                matches!(
                    word.to_ascii_lowercase().as_str(),
                    "tmp" | "temp" | "temporary" | "scratch" | "probe" | "probes" | "pycache"
                )
            })
    })
}

impl Plan {
    /// An unknown or ambiguous program cannot satisfy a required launch.
    /// A library or a browser, on its own, need not provide a Python CLI.
    pub fn requires_cli_launch(&self) -> bool {
        self.cli_entry.is_some() || requires_launch(self)
    }

    /// Only unnamed, otherwise ambiguous CLI projects can use a recorded
    /// launcher to resolve the assignment. A supplied module stays explicit.
    pub fn permits_cli_inference(&self) -> bool {
        static SPECIFIED: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(concat!(
                r"(?i)\b(?:cli|command[- ]line (?:tool|program|utility))\s+(?:named|called)\b|",
                r"\u547d\u4ee4\u884c(?:\u7a0b\u5e8f|\u5de5\u5177|\u811a\u672c)?\s*",
                r"(?:\u547d\u540d\u4e3a|\u540d\u4e3a|\u5165\u53e3\u4e3a)"
            ))
            .unwrap()
        });
        // A module command fixes the entry even with a quoted Windows launcher,
        // a version selector, or interpreter options before -m.
        static MODULE: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(concat!(
                r#"(?i)(?:^|[^a-z0-9_])py(?:thon)?w?(?:\d+(?:\.\d+)*t?)?(?:\.exe)?["'\x60]?\s+"#,
                r"(?:-(?:(?:X|W|-check-hash-based-pycs)\s+)?\S+\s+)*?",
                r#"-[bEiIOPqRsSuvx]*m\s*["'\x60]?([\w.]+)"#
            ))
            .unwrap()
        });
        self.cli_entry.is_none()
            && (self.observer == self.developer || self.observer.independent_of(&self.developer))
            && requires_launch(self)
            && matches!(entry(&self.original, &self.changed_paths), Entry::Multiple)
            && !self.original.values().any(|text| {
                SPECIFIED.is_match(text)
                    || MODULE
                        .captures_iter(text)
                        .any(|m| m[1].trim_end_matches('.') != "unittest")
            })
    }

    /// A candidate does not grant coverage. After the caller freezes it, every
    /// actual observation must still pass the normal per-criterion gates.
    pub fn observed_cli_entry(&self, facts: &Facts) -> Option<String> {
        if !self.permits_cli_inference() || !facts.unresolved_failures.is_empty() {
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
            python_arguments(process)?;
            if candidates.len() == 16 || launch_refs.len() > 1024 {
                return None;
            }
            bytes = bytes.checked_sub(stdout.len())?.checked_sub(stderr.len())?;
            let closed = self.snapshot.manifest.project(&process.input_paths)?;
            for path in closed.files.keys().filter(|p| p.ends_with(".py")) {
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
                // environment checks. Projection above already proved the paths
                // still exist. A different input digest can retire this old
                // observation only after a fresh, valid developer run. All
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
                    self.changed_paths.contains(*path)
                        && product_source(path)
                        && path.rsplit('/').next() != Some("__init__.py")
                        && !auxiliary(path)
                })
                .collect::<Vec<_>>();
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
            // child could be a different entry outside the changed modules.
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
