//! A reminder is allowed only before the first review and only if the current
//! developer can still edit a relevant test and validate its closed inputs.
use super::{Materialized, prepare};
use crate::{
    Call, Error, Result, Store, configuration, delegations,
    execution::{self, Lease},
    inference, settings,
};
use rusqlite::{Connection, params};
use serde_json::Value;
use std::sync::Arc;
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
    let rows = super::Requirements::test_outline(
        input,
        serde_json::from_value(policy["strategy"].clone())?,
    );
    if rows.is_empty() || !automatic(&settings::read(db)?) {
        return Ok(None);
    }
    let names = |conditional| {
        rows.iter()
            .filter(|row| row.inspection_allowed == conditional)
            .map(|row| &row.id)
            .collect::<Vec<_>>()
    };
    Ok(Some(serde_json::json!({
        "distinct_checks": names(false),
        "if_applicable": names(true),
        "unit": "A different named test or browser assertion per applicable behavior. A rerun counts once.",
        "failure_recovery": "Check preserved state, then a successful change and reopening where applicable."
    })))
}

impl Materialized {
    fn can_revisit(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        mut paths: MissingEvidence,
    ) -> Result<Option<ReadinessGap>> {
        if !automatic(&settings::read(db)?)
            || !super::effective::Repairs::load(db, lease)?.available()
            || db
                .prepare_cached(
                    "SELECT 1 FROM zeek_verification_reviews WHERE run_id=? AND generation=?",
                )?
                .exists(params![lease.run_id, lease.generation])?
            || execution::effective_permission(db, req, lease)? < PermissionLevel::WorkspaceFull
            || !lease.run["execution_limit"].is_null()
                && !matches!(
                    lease.run["execution_limit"]["permission_level"].as_str(),
                    Some("workspace_full" | "full")
                )
        {
            return Ok(None);
        }
        let current = prepare(db, req, lease, &self.request)?;
        if current.key != self.key {
            return Err(super::conflict());
        }
        let tools = configuration::allowed_tools(db, &lease.configuration)?;
        if !tools.contains("run_validation")
            || !inference::run::run_binding(db, lease)?
                .model()
                .is_some_and(|model| model.tool_calling)
        {
            return Ok(None);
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
        if self.plan().cli_check_readable(|path| read.readable(path)) {
            paths.cli_retries.retain(permitted);
        } else {
            paths.cli_retries.clear();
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
            || !automatic(config)
            || self.project_fingerprint().is_some()
            || [
                "workflow",
                "workflow_parent",
                "replay_preview_id",
                "historical_boundary",
            ]
            .iter()
            .any(|key| !config[*key].is_null())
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
