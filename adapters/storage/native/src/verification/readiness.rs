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
use std::{collections::BTreeSet, sync::Arc};
use zeekagent_security::{FileEffect, PermissionLevel};

fn automatic(config: &Value) -> bool {
    let pipeline = &config["pipeline"];
    let verification = &pipeline["verification"];
    pipeline["enabled"] == true
        && verification["enabled"] == true
        && verification["automatic"] == true
        && verification["max_repairs"]
            .as_u64()
            .is_some_and(|count| count > 0)
        && verification["checks"].as_array().is_some_and(Vec::is_empty)
}

impl Materialized {
    fn can_revisit(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        paths: &BTreeSet<String>,
    ) -> Result<bool> {
        if !automatic(&settings::read(db)?)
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
            return Ok(false);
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
            return Ok(false);
        }
        let actor = &self.request.invocation_id;
        let read = delegations::guard(db, lease, actor, "run_validation")?;
        for operation in ["edit_file", "write_file"] {
            if tools.contains(operation) {
                let scope = delegations::guard(db, lease, actor, operation)?;
                if paths.iter().any(|path| {
                    read.readable(path) && scope.writable(path, FileEffect::Write, false)
                }) {
                    return Ok(true);
                }
            }
        }
        Ok(false)
    }

    /// Reuse the materialized review. No new capture, command, invocation,
    /// review receipt or repair token is produced by this check.
    pub async fn readiness(
        self,
        store: &Store,
        req: Call,
        lease: Arc<Lease>,
    ) -> Result<(Self, bool)> {
        let config = &lease.configuration;
        let plan = self.plan();
        if !self.abbreviations_allowed()
            || !automatic(config)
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
            || !plan.changed_paths.iter().any(|p| p.ends_with(".py"))
            || self.facts.processes.is_empty()
        {
            return Ok((self, false));
        }
        let (view, paths) = tokio::task::spawn_blocking(move || {
            let paths = zeekagent_verification::missing_transition(self.plan(), &self.facts);
            (self, paths)
        })
        .await
        .map_err(|_| Error::unavailable())?;
        if paths.is_empty() {
            return Ok((view, false));
        }
        store
            .read(move |db| {
                let permitted = view.can_revisit(db, &req, &lease, &paths)?;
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
