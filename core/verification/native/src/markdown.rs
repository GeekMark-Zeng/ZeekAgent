//! A deterministic rendering of one verified revision. Do not re-interpret
//! input text as Markdown, HTML, a URL, or another set of instructions.
use crate::{Assessment, Error, Issue, Plan, Result, Role, Status, Witness};
use std::fmt::Write;

fn literal(output: &mut String, text: &str) {
    output.push('\n');
    for line in text.split('\n') {
        output.push_str("    ");
        for ch in line.chars() {
            if matches!(ch, '\t')
                || (!ch.is_control()
                    && !matches!(ch,
                '\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'))
            {
                output.push(ch)
            }
        }
        output.push('\n');
    }
    output.push('\n');
}

fn state(status: Status) -> &'static str {
    match status {
        Status::Passed => "Passed",
        Status::Blocked => "Blocked",
        Status::Stale => "Stale",
        Status::Failed => "Failed",
    }
}

/// Public explanations come only from known verifier issue codes.
pub fn issue_description(issue: Issue) -> &'static str {
    match issue {
        Issue::Original => "An original passage lacks its required observation.",
        Issue::Owner => "The evidence belongs to a different run or reviewer.",
        Issue::Permission => "The current reader does not have access to the evidence.",
        Issue::MissingRequirement => "One or more required checks are absent.",
        Issue::RenamedRequirement => "A criterion changed identity or wording.",
        Issue::Read => "Read the original source and confirm the quoted passage.",
        Issue::Receipt => "The referenced execution receipt cannot be verified.",
        Issue::Assertion => "A matching executed assertion is required.",
        Issue::Duplicate => "The same assertion cannot count twice.",
        Issue::Inputs => "The captured inputs no longer match.",
        Issue::Environment => "The captured environment or policy no longer matches.",
        Issue::Execution => "A completed, successful execution is missing.",
        Issue::Launch => "The actual command entry could not be verified.",
        Issue::Browser => "A browser action, viewport or result could not be verified.",
        Issue::Recovery => "The full recovery sequence has not been verified.",
        Issue::Regression => "A changed or removed test needs verified replacement coverage.",
        Issue::RegressionLimit => {
            "The report has 64 observation slots. All changed tests still require coverage."
        }
        Issue::RemovalLimit => {
            "The report has 256 affected path slots. All deleted files still require coverage."
        }
        Issue::UncoveredChange => "The evidence does not cover all modified files.",
        Issue::Independent => "The independent decision is still outstanding.",
        Issue::Blocked => "The observer reported an unresolved check.",
        Issue::Failure => "A failed requirement remains unresolved.",
        Issue::Unknown => "An operation must be reconciled before continuing.",
    }
}

impl Assessment {
    /// The caller must establish current run visibility and authority at
    /// export time. Stale or unknown scopes cannot disclose prior excerpts.
    pub fn markdown(&self, plan: &Plan, version: &str) -> Result<String> {
        if version != self.version
            || !self.matches(plan)
            || self.status == Status::Stale
            || self
                .reasons()
                .iter()
                .any(|r| matches!(r, Issue::Unknown | Issue::Owner | Issue::Permission))
        {
            return Err(Error::Version);
        }
        let mut out = format!(
            "# Verification report\n\n**{}** · {} of {} observations passed\n\n",
            state(self.status),
            self.passed(),
            self.items.len()
        );
        let role = match plan.observer.role {
            Role::Developer => "Developer",
            Role::Reviewer => "Independent reviewer",
            Role::FinalReviewer => "Final read-only reviewer",
        };
        let _ = writeln!(out, "## Record\n");
        literal(
            &mut out,
            &format!(
                "Run {}\nGeneration {}\nSnapshot {}\nManifest {}\nEnvironment {}\nPolicy {}\n{role} {}\nRevision {}",
                plan.scope.run_id,
                plan.scope.generation,
                plan.snapshot.snapshot_id,
                plan.snapshot.manifest.digest(),
                plan.snapshot.environment_digest,
                plan.snapshot.policy_digest,
                plan.observer.invocation_id,
                self.version
            ),
        );
        if !self.issues.is_empty() {
            out.push_str("## Outstanding checks\n\n");
            for &issue in &self.issues {
                let _ = writeln!(out, "- {}", issue_description(issue));
            }
            out.push('\n');
        }
        if !self.source_bindings.is_empty() {
            out.push_str("## Original requirements\n\n");
            for (n, (binding, source)) in
                self.source_bindings.iter().zip(&plan.passages).enumerate()
            {
                let refs = binding
                    .observations
                    .iter()
                    .map(|i| (i + 1).to_string())
                    .collect::<Vec<_>>()
                    .join(", ");
                let _ = writeln!(
                    out,
                    "### Requirement {} · {}",
                    n + 1,
                    if refs.is_empty() {
                        "No observation".into()
                    } else {
                        format!("Observations {refs}")
                    }
                );
                literal(&mut out, &source.text);
                literal(
                    &mut out,
                    &format!(
                        "{} [{}..{})\n{}",
                        binding.input_id, binding.start, binding.end, binding.criterion_id
                    ),
                );
            }
        }
        let obligations = plan.regression_obligations();
        if !obligations.is_empty() {
            out.push_str("## Existing test changes\n\n");
            for change in obligations {
                literal(
                    &mut out,
                    &format!(
                        "{}  {}\n{}\n{} -> {}",
                        change.change,
                        change.path,
                        change.id,
                        change.before,
                        change.after.unwrap_or("deleted")
                    ),
                );
            }
        }
        out.push_str("## Evidence\n\n");
        for (n, row) in self.items.iter().enumerate() {
            let _ = writeln!(out, "### Observation {} · {}", n + 1, state(row.status));
            literal(&mut out, &row.requirement);
            if let Some(id) = &row.criterion_id {
                literal(&mut out, id)
            }
            if let Some(id) = &row.coverage_id {
                literal(&mut out, id)
            }
            if let Some(id) = &row.obligation_id {
                literal(&mut out, id)
            }
            for path in &row.removed_paths {
                if let Some(digest) = plan.previous_versions.get(path) {
                    literal(&mut out, &format!("Removed {path}  {digest}"));
                }
            }
            literal(&mut out, &row.evidence);
            for &issue in &row.issues {
                let _ = writeln!(out, "- {}", issue_description(issue));
            }
            for path in &row.dependency_paths {
                if let Some(file) = plan.snapshot.manifest.files.get(path) {
                    literal(&mut out, &format!("{path}  {}", file.digest));
                }
            }
            for id in &row.process_ids {
                literal(&mut out, id)
            }
            for citation in &row.citations {
                literal(
                    &mut out,
                    &format!(
                        "{}  {}\n{}",
                        citation.label(),
                        citation.digest,
                        citation.operation_ids.join(", ")
                    ),
                );
            }
            for proof in &row.assertions {
                let reference = match proof {
                    Witness::Method { path, name } => format!("{path}  {name}"),
                    Witness::Browser { process_id, step } => {
                        format!("{process_id}  browser_step={step}")
                    }
                };
                literal(&mut out, &reference)
            }
        }
        Ok(out)
    }
}
