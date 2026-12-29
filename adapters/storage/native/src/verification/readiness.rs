//! Reminders and bounded test supplements require the current developer
//! to be able to edit a relevant test and validate its closed inputs.
use super::{Materialized, prepare};
use crate::{
    Call, Error, Result, Store, configuration, delegations,
    execution::{self, Lease},
    inference, settings,
};
use rusqlite::{Connection, params};
use serde_json::Value;
use std::{collections::BTreeSet, sync::Arc};
use zeekagent_security::{FileEffect, PermissionLevel};
use zeekagent_verification::{MissingEvidence, ReadinessGap, missing_evidence};

fn automatic(config: &Value) -> bool {
    let pipeline = &config["pipeline"];
    let verification = &pipeline["verification"];
    super::effective::automatic(config)
        && verification["max_repairs"]
            .as_u64()
            .is_some_and(|count| count > 0)
        && verification["checks"].as_array().is_some_and(Vec::is_empty)
}

fn live_tools(db: &Connection, req: &Call, lease: &Lease) -> Result<Option<BTreeSet<String>>> {
    if !automatic(&settings::read(db)?)
        || execution::effective_permission(db, req, lease)? < PermissionLevel::WorkspaceFull
        || !lease.run["execution_limit"].is_null()
            && !matches!(
                lease.run["execution_limit"]["permission_level"].as_str(),
                Some("workspace_full" | "full")
            )
    {
        return Ok(None);
    }
    let tools = configuration::allowed_tools(db, &lease.configuration)?;
    if !tools.contains("run_validation")
        || !inference::run::run_binding(db, lease)?
            .model()
            .is_some_and(|model| model.tool_calling)
    {
        return Ok(None);
    }
    Ok(Some(tools))
}

fn eligible(config: &Value) -> bool {
    automatic(config)
        && [
            "workflow",
            "workflow_parent",
            "replay_preview_id",
            "historical_boundary",
        ]
        .iter()
        .all(|key| config[*key].is_null())
}

/// A test supplement is a narrower form of developer repair. The reviewer
/// never receives a write grant, and a missing capability stops admission.
pub(super) fn can_supplement(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    parent: &str,
    path: &str,
) -> Result<bool> {
    let config = &lease.configuration;
    if !eligible(config)
        || !super::abbreviations(lease)
        || config["harness"]["mode"] != "standard"
        || config["execution_mode"] != "trusted_local"
        || !live_tools(db, req, lease)?.is_some_and(|tools| tools.contains("edit_file"))
    {
        return Ok(false);
    }
    let edit = delegations::guard(db, lease, parent, "edit_file")?;
    Ok(edit.writable(path, FileEffect::Write, false)
        && edit.readable(path)
        && delegations::guard(db, lease, parent, "run_validation")?.readable(path))
}

/// A small, stable preview before the developer designs a suite. Only
/// policy-owned keys leave this projection. No prompt text is copied.
pub fn test_outline(db: &Connection, lease: &Lease, input: &str) -> Result<Option<Value>> {
    if !automatic(&lease.configuration)
        || lease.configuration["harness"]["mode"] != "standard"
        || !lease.configuration["workflow"].is_null()
        || !lease.configuration["workflow_parent"].is_null()
    {
        return Ok(None);
    }
    let policy = super::live_policy(db, lease)?;
    let strategy = serde_json::from_value(policy["strategy"].clone())?;
    let rows = super::Requirements::test_outline(input, strategy);
    let browser = super::Requirements::browser_outline(input);
    if rows.is_empty() && browser.is_empty() || !automatic(&settings::read(db)?) {
        return Ok(None);
    }
    let names = |conditional| {
        rows.iter()
            .filter(|row| row.inspection_allowed == conditional)
            .map(|row| &row.id)
            .collect::<Vec<_>>()
    };
    let mut outline = serde_json::json!({
        "distinct_checks": names(false), "if_applicable": names(true),
        "unit": "A different named test or browser assertion per applicable behavior. A rerun counts once."
    });
    if !browser.is_empty() {
        outline["browser_checks"] = serde_json::json!(browser);
        outline["browser_evidence"] = serde_json::json!(concat!(
            "Use run_browser. Resize before each requested view (desktop >=768, narrow <=480 CSS px). ",
            "Verify the visible result directly after the requested input. For backup_restore keep download, ",
            "corruption, protection, original upload, restoration and reload in the same view."
        ));
    }
    if !rows.is_empty()
        && input
            .split(|c: char| !c.is_ascii_alphanumeric() && !matches!(c, '.' | '_'))
            .any(|word| {
                let word = word.trim_matches('.');
                word.eq_ignore_ascii_case("node.js")
                    || word.ends_with(".mjs")
                    || word.ends_with(".cjs")
            })
    {
        outline["node_tests"] = serde_json::json!(concat!(
            "For Node, use separate top-level node:test cases with unique literal names and assertions. ",
            "Use node --test <file> with all inputs. A direct script or printed PASS label is supporting output only."
        ));
        if strategy == zeekagent_verification::Strategy::Goal {
            if super::Requirements::requests_measurement(input) {
                outline["node_measurement"] = serde_json::json!(concat!(
                    "Check the requested workload and results in a named test on the first timed run. ",
                    "Retain the measurement output. A later run of the same plain script adds no assertion."
                ));
            }
            if super::Requirements::names_node_entry(input) {
                outline["node_cli_boundaries"] = serde_json::json!(
                    "Use two named tests that launch the actual CLI for accepted and rejected boundary values."
                );
            }
        }
    }
    if rows.iter().any(|row| row.id == "failure_recovery") {
        outline["failure_recovery"] = serde_json::json!(
            "Check preserved state, then a successful change and reopening where applicable."
        );
    }
    if rows.iter().any(|row| row.id == "independent_composition") {
        outline["independent_composition"] = serde_json::json!(concat!(
            "In a distinct combination test compare the final state to independently derived expected values. ",
            "Agreement between two product outputs alone is insufficient."
        ));
    }
    Ok(Some(outline))
}

impl Materialized {
    fn can_revisit(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        mut paths: MissingEvidence,
    ) -> Result<Option<ReadinessGap>> {
        if !super::effective::Repairs::load(db, lease)?.available()
            || db
                .prepare_cached(
                    "SELECT 1 FROM zeek_verification_reviews WHERE run_id=? AND generation=?",
                )?
                .exists(params![lease.run_id, lease.generation])?
        {
            return Ok(None);
        }
        let Some(tools) = live_tools(db, req, lease)? else {
            return Ok(None);
        };
        let current = prepare(db, req, lease, &self.request)?;
        if current.key != self.key {
            return Err(super::conflict());
        }
        let actor = &self.request.invocation_id;
        let read = delegations::guard(db, lease, actor, "run_validation")?;
        let mut writes = Vec::new();
        for operation in ["edit_file", "write_file"] {
            if tools.contains(operation) {
                writes.push(delegations::guard(db, lease, actor, operation)?);
            }
        }
        let permitted = |path: &String| {
            read.readable(path)
                && writes
                    .iter()
                    .any(|scope| scope.writable(path, FileEffect::Write, false))
        };
        paths.transition.retain(permitted);
        paths.distinct_checks.retain(permitted);
        paths.measurements.retain(permitted);
        if self.plan().cli_check_readable(|path| read.readable(path)) {
            paths.cli_retries.retain(permitted);
            paths.cli_restart.retain(permitted);
            paths.cli_boundaries.retain(permitted);
        } else {
            paths.cli_retries.clear();
            paths.cli_restart.clear();
            paths.cli_boundaries.clear();
        }
        Ok(paths.gap())
    }

    /// Reuse the materialized review. No new capture, command, invocation,
    /// review receipt or repair token is produced by this check.
    pub async fn readiness(
        self,
        store: &Store,
        req: Call,
        lease: Arc<Lease>,
    ) -> Result<(Self, Option<ReadinessGap>)> {
        let config = &lease.configuration;
        let plan = self.plan();
        if !self.abbreviations_allowed()
            || !eligible(config)
            || self.project_fingerprint().is_some()
            || plan.developer.read_only
            || !plan.requires_independent
            || !plan
                .changed_paths
                .iter()
                .any(|p| zeekagent_verification::suite_language(p))
            || self.facts.processes.is_empty()
        {
            return Ok((self, None));
        }
        let (view, paths) = tokio::task::spawn_blocking(move || {
            let paths = missing_evidence(self.plan(), &self.facts);
            (self, paths)
        })
        .await
        .map_err(|_| Error::unavailable())?;
        if paths.gap().is_none() {
            return Ok((view, None));
        }
        store
            .read(move |db| {
                let permitted = view.can_revisit(db, &req, &lease, paths)?;
                Ok((view, permitted))
            })
            .await
    }
}

#[test]
fn only_automatic_unconfigured_check_plans_are_eligible() {
    let config = serde_json::json!({"pipeline":{"enabled":true,
        "verification":{"enabled":true,"automatic":true,"max_repairs":1,"checks":[]}}});
    assert!(automatic(&config));
    for (path, value) in [
        ("/pipeline/enabled", Value::Bool(false)),
        ("/pipeline/verification/enabled", Value::Bool(false)),
        ("/pipeline/verification/automatic", Value::Bool(false)),
        ("/pipeline/verification/max_repairs", 0.into()),
        (
            "/pipeline/verification/checks",
            serde_json::json!([{"name":"explicit"}]),
        ),
    ] {
        let mut blocked = config.clone();
        *blocked.pointer_mut(path).unwrap() = value;
        assert!(!automatic(&blocked), "{path}");
    }
}
