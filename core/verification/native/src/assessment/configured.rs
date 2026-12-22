//! A configured command can establish the result of that exact project
//! check. It cannot sign an original requirement or supply a scenario.
use super::*;
use crate::receipts::binding;

impl crate::Requirements {
    /// A configured command never replaces an explicit user review.
    pub fn explicit_review(&self) -> bool {
        static REVIEW: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(concat!(
            r"(?i)\b(?:verify|validate|inspect|acceptance|audit|review|check|tests?|benchmark)\b|",
            r"\u9a8c\u6536|\u9a8c\u8bc1|\u6838\u5bf9|\u68c0\u67e5|\u5ba1\u6838|\u5ba1\u67e5|\u6d4b\u8bd5"
        )).unwrap()
        });
        self.original.values().any(|text| REVIEW.is_match(text))
    }
}

/// Defined by the trusted project configuration. Never deserialize a model
/// proposal, workspace file or command output as an approved check.
#[derive(Clone, Debug, Serialize)]
pub struct ProjectCommand {
    pub name: String,
    pub required: bool,
    /// A missing target preserves a required disabled or unavailable check.
    pub approved: Option<Value>,
}

impl ProjectCommand {
    fn observation<'a>(
        &self,
        plan: &Plan,
        facts: &'a Facts,
    ) -> Option<(&'a crate::ProcessReceipt, Status)> {
        let command = self.approved.as_ref()?;
        let row = facts
            .processes
            .iter()
            .filter(|r| {
                r.actor.independent_of(&plan.developer)
                    && matches!(r.output, ExecutionOutput::Command { .. })
                    && r.arguments == *command
                    && binding(plan, facts, r).is_ok()
            })
            .max_by_key(|r| r.sequence)?;
        let status = if row.successful() {
            let index = Index::build(plan, facts, &[&row.process_id]);
            if !matches!(index.get(&row.process_id).ok()?.proof, Proof::Command(_)) {
                return None;
            }
            Status::Passed
        } else if row.completed && row.exit_code.is_some_and(|v| v != 0) {
            Status::Failed
        } else {
            Status::Blocked
        };
        Some((row, status))
    }

    /// Reuse only a still-current command observed by a previous reviewer.
    /// A resumed invocation replays its original journal ordinal instead.
    pub fn prior(&self, plan: &Plan, facts: &Facts) -> Option<(String, Status)> {
        let (process, result) = self.observation(plan, facts)?;
        (process.actor != plan.observer).then(|| (process.process_id.clone(), result))
    }
}

impl Assessment {
    /// Evaluate only the assigned project checks on an ordinary, low-risk
    /// delivery. No model report or user passage is turned into a pass here.
    pub fn project_only(plan: &Plan, facts: &Facts, commands: &[ProjectCommand]) -> Result<Self> {
        plan.validate()?;
        if !plan.isolated
            || !plan.observer.independent_of(&plan.developer)
            || plan.independent_required()
            || !plan.criteria.is_empty()
            || !plan.coverage.is_empty()
            || plan.requires_process
            || plan.passages.iter().any(|p| p.requires_execution)
            || !commands.iter().any(|rule| rule.required)
            || commands.len() > 32
            || !facts.unresolved_failures.is_empty()
            || facts
                .processes
                .iter()
                .any(|r| r.scope == plan.scope && !r.completed)
        {
            return Err(crate::Error::Plan);
        }
        let mut result = Self {
            status: Status::Passed,
            items: vec![],
            issues: BTreeSet::new(),
            version: String::new(),
            evidence_version: plan.evidence_key(&json!([
                "project-only/1",
                plan.scope,
                plan.snapshot.manifest.digest(),
                plan.snapshot.capture_digest,
                plan.snapshot.policy_digest,
                plan.snapshot.environment_digest
            ])),
            source_bindings: vec![],
            harness_only: false,
            original_report: json!({"status":"passed","summary":"Only the configured project checks were evaluated.",
                "findings":[],"dependency_paths":[],"process_ids":[],"affected_paths":[],"acceptance_items":[]}),
            plan_id: digest(&json!(plan)),
        };
        result.attach(plan, facts, commands, true)?;
        Ok(result)
    }

    /// Extra command checks can prevent delivery but cannot remove an issue,
    /// promote an incomplete assessment or replace an independent review.
    pub fn with_project_checks(
        mut self,
        plan: &Plan,
        facts: &Facts,
        commands: &[ProjectCommand],
    ) -> Result<Self> {
        if commands.is_empty() {
            return Ok(self);
        }
        if !self.matches(plan) || !plan.isolated || commands.len() > 32 {
            return Err(crate::Error::Plan);
        }
        self.attach(plan, facts, commands, false)?;
        Ok(self)
    }

    fn attach(
        &mut self,
        plan: &Plan,
        facts: &Facts,
        commands: &[ProjectCommand],
        sole: bool,
    ) -> Result<()> {
        let mut receipts = BTreeSet::new();
        if plan.observer.role == Role::Developer {
            self.issues.insert(Issue::Independent);
            self.issues.insert(Issue::MissingRequirement);
            self.status = self.status.max(Status::Blocked);
        } else if plan.observer.independent_of(&plan.developer) {
            let mut ids = words(&self.original_report["process_ids"])
                .into_iter()
                .collect::<BTreeSet<_>>();
            let mut covered = BTreeSet::new();
            let mut optional = vec![];
            for rule in commands {
                let result = rule.observation(plan, facts);
                let status = result.map_or(Status::Blocked, |(_, s)| s);
                let mut dependencies = vec![];
                let mut processes = vec![];
                let mut note = "No current authorized command receipt is available.".to_string();
                if let Some((row, _)) = result {
                    receipts.insert(row.action_digest());
                    ids.insert(row.process_id.clone());
                    processes.push(row.process_id.clone());
                    for path in &plan.changed_paths {
                        if row
                            .input_paths
                            .iter()
                            .any(|input| crate::covers(input, path))
                        {
                            if status == Status::Passed && rule.required {
                                covered.insert(path.clone());
                            }
                            if dependencies.len() < 256 {
                                dependencies.push(path.clone());
                            }
                        }
                    }
                    note = match row.exit_code {
                        Some(exit) => {
                            format!("Command exit {exit}. Frozen inputs {}.", row.input_digest)
                        }
                        None => "The command did not complete normally.".to_string(),
                    };
                }
                if !rule.required {
                    optional
                        .push(json!({"name":rule.name,"status":status,"process_ids":processes}));
                    continue;
                }
                let mut item = Item::proposed(
                    &json!({"requirement":format!("Project check {}",rule.name),
                    "status":status,"evidence":note,"dependency_paths":dependencies,"process_ids":processes}),
                );
                if status == Status::Failed {
                    self.harness_only = false;
                    self.original_report["findings"]
                        .as_array_mut()
                        .ok_or(crate::Error::Report)?
                        .push(json!(format!("Project check {} failed.", rule.name)));
                } else if status != Status::Passed {
                    item.issue(Issue::Execution);
                }
                self.status = self.status.max(item.status);
                self.items.push(item);
            }
            if sole && !plan.changed_paths.is_subset(&covered) {
                self.issues.insert(Issue::UncoveredChange);
                self.status = self.status.max(Status::Blocked);
            }
            if !optional.is_empty() {
                self.original_report["optional_checks"] = json!(optional);
            }
            self.original_report["process_ids"] = json!(ids);
            self.original_report["status"] = json!(self.status);
        }
        self.evidence_version = digest(&json!([
            "project-commands/1",
            self.evidence_version,
            commands,
            receipts
        ]));
        self.version = self.calculate();
        Ok(())
    }
}
