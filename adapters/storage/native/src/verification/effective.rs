//! Merge the frozen verification ceiling with live opt-outs. Only admitted
//! product repairs and module repair batches count, once per development.
use super::{Decision, Next, Requirements, conflict};
use crate::{Result, execution::Lease, settings};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::Value;
use std::collections::BTreeSet;

#[derive(Clone, Copy)]
pub(crate) struct Repairs {
    pub automatic: bool,
    pub ceiling: u8,
    pub spent: u8,
}

fn limit(value: &Value) -> Result<u8> {
    value
        .as_u64()
        .filter(|n| *n <= 3)
        .map(|v| v as u8)
        .ok_or_else(conflict)
}

pub(super) fn enabled(config: &Value) -> bool {
    config["pipeline"]["enabled"] == true && config["pipeline"]["verification"]["enabled"] == true
}

pub(super) fn automatic(config: &Value) -> bool {
    enabled(config) && config["pipeline"]["verification"]["automatic"] == true
}

fn additional(development: &Value, ceiling: &mut u8) -> Result<usize> {
    let mut used = BTreeSet::new();
    let pipeline = &development["module_pipeline"];
    for value in [
        &development["automatic_repair_limit"],
        &pipeline["repair_limit"],
    ] {
        if !value.is_null() {
            *ceiling = (*ceiling).min(limit(value)?);
        }
    }
    let prior = &development["automatic_repair_receipts"];
    if !prior.is_null() {
        let receipts = prior
            .as_array()
            .filter(|r| r.len() <= 3)
            .ok_or_else(conflict)?;
        for receipt in receipts {
            let id = receipt
                .as_str()
                .filter(|s| !s.is_empty())
                .ok_or_else(conflict)?;
            if !used.insert(id.to_owned()) {
                return Err(conflict());
            }
        }
    }
    // The old shared journal used the same "module:<id>" as the pipeline.
    // Counting both rows would prematurely exhaust the user's limit.
    if !pipeline.is_null() {
        let batches = pipeline["repair_batches"].as_array().ok_or_else(conflict)?;
        for batch in batches {
            used.insert(format!("module:{}", super::field(batch, "id")?));
        }
    }
    Ok(used.len())
}

impl Repairs {
    pub(crate) fn load(db: &Connection, lease: &Lease) -> Result<Self> {
        let current = settings::read(db)?;
        let mut ceiling = 3;
        let mut automatic_repair = true;
        for config in [&lease.configuration, &current] {
            automatic_repair &= automatic(config);
            let rules = &config["pipeline"]["verification"];
            ceiling = if rules["max_repairs"].is_null() {
                0
            } else {
                ceiling.min(limit(&rules["max_repairs"])?)
            };
        }
        let id = lease.configuration["development_id"].as_str();
        let historical = if let Some(id) = id {
            let raw:String=db.prepare_cached(
                "SELECT d.snapshot_json FROM zeek_developments d JOIN zeek_development_executions x
                  ON x.development_id=d.id
                 WHERE d.id=? AND d.session_id=? AND x.run_id=? AND x.epoch=?
                   AND json_extract(d.snapshot_json,'$.revision')=d.revision"
            )?.query_row(params![id,lease.session_id,lease.run_id,lease.configuration["development_epoch"].as_i64()],
                |row|row.get(0)).optional()?.ok_or_else(conflict)?;
            let dev: Value = serde_json::from_str(&raw)?;
            if dev["id"] != id || dev["session_id"] != lease.session_id {
                return Err(conflict());
            }
            additional(&dev, &mut ceiling)?
        } else {
            0
        };
        let count: u64 = if let Some(id) = id {
            db.prepare_cached(
                "SELECT count(*) FROM zeek_development_executions x
                 JOIN zeek_verification_admissions a ON a.run_id=x.run_id
                 WHERE x.development_id=? AND a.action='repair_product'",
            )?
            .query_row([id], |row| row.get(0))?
        } else {
            db.prepare_cached(
                "SELECT count(*) FROM zeek_verification_admissions
               WHERE run_id=? AND action='repair_product'",
            )?
            .query_row([&lease.run_id], |row| row.get(0))?
        };
        Ok(Self {
            automatic: automatic_repair,
            ceiling,
            spent: count.saturating_add(historical as u64).min(3) as u8,
        })
    }

    pub(super) fn apply(self, rules: &mut Requirements) {
        rules.automatic &= self.automatic;
        rules.max_repairs = rules.max_repairs.min(self.ceiling);
    }

    pub(crate) fn available(self) -> bool {
        self.automatic && self.spent < self.ceiling
    }

    /// The assessment may predate a stricter configuration. Never alter its
    /// evidence or status. Only withdraw a now-unavailable repair transition.
    pub(super) fn constrain(self, decision: &mut Decision) {
        if decision.next == Next::RepairProduct && !self.available() {
            decision.next = Next::Preserve;
            decision.read_only = true;
            decision.consumes_repair = false;
        }
    }
}
