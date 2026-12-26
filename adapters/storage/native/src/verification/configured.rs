//! Select checks from a frozen policy and intersect the current authority.
//! The review request cannot contribute a command, grant or template.
use super::{Materialized, Requirements, conflict, digest, effective, field};
use crate::{Result, configuration, execution::Lease, settings};
use ignore::gitignore::GitignoreBuilder;
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_verification::{Plan, ProjectCommand, Role, Status};

mod commands;
pub(crate) mod templates;
pub(crate) use commands::validate_dispatch;

#[derive(Default)]
pub(super) struct Checks {
    pub(super) selected: BTreeMap<String, String>,
    pub(super) fingerprint: Option<String>,
    pub(super) commands: Vec<ProjectCommand>,
    workers: Vec<Value>,
    templates: BTreeSet<String>,
    tools: Option<BTreeSet<String>>,
    requires_review: bool,
    manual: bool,
    enabled: bool,
    unavailable: bool,
}

fn matches(rule: &Value, changes: &[&str]) -> Result<bool> {
    if changes.is_empty() || rule.get("paths").is_none() {
        return Ok(true);
    }
    let mut selectors = GitignoreBuilder::new(".");
    let paths = rule["paths"]
        .as_array()
        .filter(|s| s.len() <= 256)
        .ok_or_else(conflict)?;
    for pattern in paths {
        let pattern = pattern
            .as_str()
            .filter(|s| {
                !s.is_empty()
                    && s.len() <= 4096
                    && !s.starts_with(['!', '#'])
                    && !s.contains(['\0', '\r', '\n'])
            })
            .ok_or_else(conflict)?;
        selectors.add_line(None, pattern).map_err(|_| conflict())?;
    }
    let paths = selectors.build().map_err(|_| conflict())?;
    Ok(changes
        .iter()
        .any(|s| paths.matched_path_or_any_parents(s, false).is_ignore()))
}

fn declarations(config: &Value) -> Result<BTreeMap<&str, &Value>> {
    let rules = &config["pipeline"]["verification"]["checks"];
    let mut selected = BTreeMap::new();
    if rules.is_null() {
        return Ok(selected);
    }
    for item in rules
        .as_array()
        .filter(|a| a.len() <= 32)
        .ok_or_else(conflict)?
    {
        let name = field(item, "name")?;
        if name.len() > 64
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
            || selected.insert(name, item).is_some()
        {
            return Err(conflict());
        }
    }
    Ok(selected)
}

struct Declaration<'a> {
    name: &'a str,
    rule: &'a Value,
    required: bool,
    approved: bool,
}

fn applicable<'a>(
    origin: &BTreeMap<&'a str, &'a Value>,
    live: &BTreeMap<&'a str, &'a Value>,
    enabled: bool,
    changed: &[&str],
    prior: Option<&Value>,
) -> Result<Vec<Declaration<'a>>> {
    let mut result = Vec::new();
    let names = origin
        .keys()
        .chain(live.keys())
        .copied()
        .collect::<BTreeSet<_>>();
    for name in names {
        let before = origin.get(name).copied().filter(|r| r["enabled"] != false);
        let now = live.get(name).copied().filter(|r| r["enabled"] != false);
        let Some(rule) = before.or(now) else { continue };
        let retained = prior.is_some_and(|doc| doc["project_checks"][name].is_string());
        let applies = retained
            || matches(rule, changed)?
            || match now {
                Some(new) if new != rule => matches(new, changed)?,
                _ => false,
            };
        if !applies {
            continue;
        }
        let required = before
            .into_iter()
            .chain(now)
            .any(|r| r["required"] != false);
        let approved = before == now && enabled;
        result.push(Declaration {
            name,
            rule,
            required,
            approved,
        });
    }
    Ok(result)
}

/// Never add a new live command to an already admitted module. Keep the
/// declaration on change a blocker until fresh approval can be obtained.
pub(crate) fn module_rules(db: &Connection, lease: &Lease, paths: &[&str]) -> Result<Vec<Value>> {
    let current = settings::read(db)?;
    let frozen = &lease.configuration;
    if !effective::enabled(frozen) && !effective::enabled(&current) {
        return Ok(vec![]);
    }
    let mut rules = Vec::new();
    let allowed = effective::enabled(frozen) && effective::enabled(&current);
    for spec in applicable(
        &declarations(frozen)?,
        &declarations(&current)?,
        allowed,
        paths,
        None,
    )? {
        if !spec.required {
            continue;
        }
        if !spec.approved {
            return Err(conflict());
        }
        verify_module_rule(db, lease, spec.rule)?;
        rules.push(spec.rule.clone());
    }
    Ok(rules)
}

pub(crate) fn verify_module_rule(db: &Connection, lease: &Lease, rule: &Value) -> Result<()> {
    let frozen = &lease.configuration;
    let name = field(rule, "name")?;
    if declarations(frozen)?.get(name).copied() != Some(rule) {
        return Ok(());
    }
    let current = settings::read(db)?;
    if !effective::enabled(frozen)
        || !effective::enabled(&current)
        || declarations(&current)?.get(name).copied() != Some(rule)
        || rule["executor"] == "command" && commands::target(db, lease, rule, &current)?.is_none()
    {
        return Err(conflict());
    }
    if let Some(reference) = rule["template_ref"].as_str()
        && templates::resolve(db, frozen, reference)?.is_none()
    {
        return Err(conflict());
    }
    Ok(())
}

impl Checks {
    pub(super) fn workflow_required(&self) -> bool {
        !self.selected.is_empty() || self.requires_review || !self.manual && self.enabled
    }

    pub(super) fn restrict_tools(&mut self, allowed: &BTreeSet<String>) {
        if let Some(active) = &mut self.tools {
            active.retain(|t| allowed.contains(t));
        } else {
            self.tools = Some(allowed.clone());
        }
        for command in &mut self.commands {
            if !allowed.contains("run_validation") {
                command.approved = None;
            }
        }
    }

    pub(super) fn select(
        db: &Connection,
        lease: &Lease,
        changes: &Value,
        policy: &Requirements,
        prior: Option<&Value>,
    ) -> Result<Self> {
        let current = settings::read(db)?;
        let frozen = &lease.configuration;
        let origin = declarations(frozen)?;
        let live = declarations(&current)?;
        let enabled = effective::enabled(frozen) && effective::enabled(&current);
        let automatic = effective::automatic(frozen) && effective::automatic(&current);
        let manual = !automatic || !origin.is_empty() || !live.is_empty();
        if !manual {
            return Ok(Self {
                enabled,
                ..Default::default()
            });
        }
        let changed = changes["files"]
            .as_array()
            .ok_or_else(conflict)?
            .iter()
            .map(|v| field(v, "path"))
            .collect::<Result<Vec<_>>>()?;
        let explicit = !lease.run["execution_limit"].is_null()
            || policy.explicit_review()
            || db
                .prepare_cached(
                    "SELECT 1 FROM zeek_developments WHERE id=? AND session_id=?
               AND json_array_length(snapshot_json,'$.acceptance_criteria')>0",
                )?
                .exists(params![frozen["development_id"].as_str(), lease.session_id])?;
        let mut selected = Self {
            manual,
            enabled,
            requires_review: explicit,
            ..Default::default()
        };
        // A newly added live check may tighten the handoff, never supply an
        // executable to an in-flight task. A revoked check remains unproven.
        for Declaration {
            name,
            rule,
            required,
            approved,
        } in applicable(&origin, &live, enabled, &changed, prior)?
        {
            selected.selected.insert(name.into(), digest(rule));
            if !approved {
                selected.unavailable |= required;
                continue;
            }
            if rule["executor"] == "command" {
                let target = commands::target(db, lease, rule, &current)?;
                selected.commands.push(ProjectCommand {
                    name: name.into(),
                    required,
                    approved: target,
                });
            } else if matches!(rule["executor"].as_str(), Some("worker") | None)
                && rule["command"].is_null()
            {
                if !selected.bind_worker(db, lease, rule)? {
                    selected.unavailable |= required;
                    continue;
                }
                selected.workers.push(rule.clone());
            } else {
                selected.unavailable |= required;
            }
        }
        selected.fingerprint = Some(digest(&json!([
            "project-checks/1",
            enabled,
            automatic,
            explicit,
            selected.selected,
            selected.commands,
            selected.tools,
            selected.templates,
            selected.unavailable
        ])));
        Ok(selected)
    }

    fn bind_worker(&mut self, db: &Connection, lease: &Lease, rule: &Value) -> Result<bool> {
        let Some(reference) = rule["template_ref"].as_str() else {
            return Ok(true);
        };
        let frozen = &lease.configuration;
        let Some(binding) = templates::resolve(db, frozen, reference)? else {
            return Ok(false);
        };
        let allowed: BTreeSet<String> = serde_json::from_value(binding["effective_tools"].clone())?;
        if let Some(active) = &mut self.tools {
            active.retain(|t| allowed.contains(t));
        } else {
            self.tools = Some(allowed)
        }
        if let Some(text) = binding["definition"]["system_prompt"]
            .as_str()
            .filter(|s| !s.trim().is_empty())
        {
            self.templates.insert(text.into());
        }
        Ok(true)
    }

    pub(super) fn augment(&self, req: &mut Requirements) -> Result<()> {
        for rule in &self.workers {
            if rule["required"] == false {
                continue;
            }
            let name = field(rule, "name")?;
            let id = format!("{}{name}", zeekagent_verification::PROJECT_CHECK_PREFIX);
            let text = field(rule, "instructions")?;
            req.extend_turn(&id, text, rule["requires_process"] == true)
                .map_err(|_| conflict())?;
            req.requires_independent = true;
            for row in rule["outcome_requirements"]
                .as_array()
                .into_iter()
                .flatten()
            {
                let criterion = serde_json::from_value(row.clone())?;
                if !req.criteria.contains(&criterion) {
                    req.criteria.push(criterion);
                }
            }
            for row in rule["coverage_requirements"]
                .as_array()
                .into_iter()
                .flatten()
            {
                let coverage = serde_json::from_value(row.clone())?;
                if !req.coverage.contains(&coverage) {
                    req.coverage.push(coverage);
                }
            }
        }
        Ok(())
    }

    fn protect(&self, plan: &Plan) -> bool {
        plan.independent_required()
            || self.requires_review
            || !plan.criteria.is_empty()
            || !plan.coverage.is_empty()
    }

    pub(super) fn standalone(&self, plan: &Plan) -> bool {
        !self.protect(plan)
            && !plan.requires_process
            && !self.unavailable
            && self.workers.is_empty()
            && self.commands.iter().any(|c| c.required)
    }
}

impl Materialized {
    pub fn project_fingerprint(&self) -> Option<&str> {
        self.project.fingerprint.as_deref()
    }

    pub fn skip_project_review(&self) -> bool {
        self.project.manual
            && !self.project.protect(self.plan())
            && self.project.selected.is_empty()
            && self.facts.unresolved_failures.is_empty()
    }

    pub fn blocked_project_review(&self) -> bool {
        self.project.unavailable || self.project.manual && !self.project.enabled
    }

    pub fn project_only(&self) -> bool {
        self.project.standalone(self.plan())
    }

    pub fn project_tools(&self) -> Option<&BTreeSet<String>> {
        self.project.tools.as_ref()
    }
    pub fn project_prompts(&self) -> &BTreeSet<String> {
        &self.project.templates
    }

    pub fn project_commands(
        &self,
    ) -> impl Iterator<Item = (&ProjectCommand, Option<(String, Status)>)> {
        self.project
            .commands
            .iter()
            .map(|command| (command, command.prior(self.plan(), &self.facts)))
    }
}

impl Checks {
    pub(super) fn bind(&self, key: String) -> String {
        match &self.fingerprint {
            Some(fingerprint) => digest(&json!(["project-bound/1", key, fingerprint])),
            None => key,
        }
    }

    fn blocked(&self) -> bool {
        self.unavailable
            || self.manual && !self.enabled
            || self
                .commands
                .iter()
                .any(|c| c.required && c.approved.is_none())
    }

    pub(super) fn proposal(&self, report: Value) -> Value {
        if self.blocked() {
            json!({"status":"blocked","summary":"A required project check is unavailable or no longer authorized.",
                "findings":[],"process_ids":[],"dependency_paths":[],"affected_paths":[],"acceptance_items":[]})
        } else {
            report
        }
    }

    pub(super) fn constrain(
        &self,
        decision: &mut super::Decision,
        plan: &Plan,
        result: &super::Assessment,
    ) {
        use super::Next;
        // Do not keep asking a reviewer to recover a command that is disabled
        // or cannot be executed under the current access and input contract.
        let missing = plan.observer.role != Role::Developer
            && self.commands.iter().filter(|c| c.required).any(|c| {
                let check = format!("Project check {}", c.name);
                result
                    .items
                    .iter()
                    .any(|i| i.requirement == check && i.status == Status::Blocked)
            });
        if self.blocked() || missing && result.status != Status::Failed {
            decision.next = Next::Preserve;
            decision.read_only = true;
            decision.consumes_repair = false;
        }
    }
}

/// A replay or a retry is still the source assignment. It cannot acquire
/// new configured commands, permission to auto-repair or a template pin.
pub(crate) fn inherit(next: &mut Value, source: &Value, native: bool) -> Result<()> {
    let before = &source["pipeline"]["verification"];
    let active = &next["pipeline"]["verification"];
    let limit = |v: &Value| v["max_repairs"].as_u64().filter(|&n| n <= 3).unwrap_or(0);
    let checks = before.get("checks").cloned().unwrap_or_else(|| json!([]));
    let verification = json!({
        "enabled":effective::enabled(source) && effective::enabled(next),
        "automatic":effective::automatic(source) && effective::automatic(next),
        "checks":checks,
        "max_repairs":limit(before).min(limit(active))
    });
    if !next["pipeline"].is_object() {
        return Err(conflict());
    }
    next["pipeline"]["verification"] = verification;
    templates::retain(next, source, native);
    Ok(())
}
