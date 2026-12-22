//! Retained predecessors and required graph dependencies are different.
//! Missing writes, owners and graph parents are never covered by pruning.
use super::{invalid, stage};
use crate::Result;
use rusqlite::Connection;

pub(super) fn verify(db: &Connection) -> Result<()> {
    for (check,sql) in [
        ("graph_dependency","SELECT 1 FROM zeek_history_dependencies d
           JOIN zeek_history_graph r ON r.ordinal=d.ordinal
           WHERE r.kind<>'checkpoint' OR NOT EXISTS(SELECT 1 FROM zeek_history_graph p
             WHERE p.kind='checkpoint' AND p.owner=r.owner AND p.namespace=d.namespace AND p.resource_id=d.resource_id)"),
        ("graph_parent","SELECT 1 FROM zeek_history_graph r
           WHERE r.kind='checkpoint' AND r.parent_id IS NOT NULL AND NOT EXISTS(
              SELECT 1 FROM zeek_history_graph p WHERE p.kind='checkpoint' AND p.owner=r.owner
              AND p.namespace=r.namespace AND p.resource_id=r.parent_id)
           AND NOT EXISTS(SELECT 1 FROM zeek_history_expired e WHERE e.ordinal=r.ordinal AND e.owner=r.owner
              AND e.namespace=r.namespace AND e.predecessor=r.parent_id)"),
        ("graph_write","SELECT 1 FROM zeek_history_graph r WHERE r.kind='write' AND NOT EXISTS(
              SELECT 1 FROM zeek_history_graph p WHERE p.kind='checkpoint' AND p.owner=r.owner
              AND p.namespace=r.namespace AND p.resource_id=r.resource_id)"),
        ("graph_owner","SELECT 1 FROM zeek_history_graph r WHERE r.kind NOT IN ('checkpoint','write','run')
           AND NOT EXISTS(SELECT 1 FROM zeek_history_graph p WHERE p.kind='run' AND p.resource_id=r.owner)"),
    ]{
        if db.prepare_cached(sql)?.exists([])?{return Err(stage(check)(invalid()))}
    }
    Ok(())
}

use super::{parse, retained, text};
use crate::conversations::digest;
use rusqlite::params;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

type Removed = (u64, String, String);

fn expired(db: &Connection) -> Result<BTreeMap<String, Vec<Removed>>> {
    let mut q = db.prepare(
        "SELECT r.owner,r.ordinal,r.namespace,r.parent_id FROM zeek_history_graph r
         WHERE r.kind='checkpoint' AND r.parent_id IS NOT NULL AND NOT EXISTS(
             SELECT 1 FROM zeek_history_graph p WHERE p.kind='checkpoint' AND p.owner=r.owner
             AND p.namespace=r.namespace AND p.resource_id=r.parent_id) ORDER BY r.owner,r.ordinal",
    )?;
    let mut missing = BTreeMap::<String, Vec<Removed>>::new();
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        missing
            .entry(row.get(0)?)
            .or_default()
            .push((row.get(1)?, row.get(2)?, row.get(3)?));
    }
    Ok(missing)
}

#[derive(Default)]
struct Proofs {
    reports: BTreeMap<String, (u64, Value, String)>,
    runs: BTreeMap<String, Vec<Value>>,
    children: BTreeMap<String, String>,
    settled: BTreeSet<String>,
    pins: BTreeSet<String>,
    child_pins: BTreeSet<(String, String, String)>,
}

impl Proofs {
    fn read(db: &Connection, missing: &BTreeMap<String, Vec<Removed>>) -> Result<Self> {
        let mut out = Self::default();
        retained(db, "zeek_service_meta", |item| {
            let Some(thread) = text(&item, "key")?.strip_prefix("checkpoint-retention:") else {
                return Ok(());
            };
            if !missing.contains_key(thread) {
                return Ok(());
            }
            let version = item["version"]
                .as_u64()
                .filter(|v| *v > 0)
                .ok_or_else(invalid)?;
            let report = parse(text(&item, "value_json")?)?;
            let proof = super::hash(serde_json::to_vec(&item)?);
            if out
                .reports
                .insert(thread.into(), (version, report, proof))
                .is_some()
            {
                return Err(invalid());
            }
            Ok(())
        })?;
        retained(db, "zeek_retention_pins", |item| {
            match item["target_kind"].as_str() {
                Some("checkpoint") => {
                    out.pins.insert(text(&item, "target_id")?.into());
                }
                Some("agent_checkpoint") => {
                    let reference = parse(text(&item, "target_id")?)?;
                    out.child_pins.insert((
                        text(&reference, "thread_id")?.into(),
                        reference["checkpoint_ns"]
                            .as_str()
                            .ok_or_else(invalid)?
                            .into(),
                        text(&reference, "checkpoint_id")?.into(),
                    ));
                }
                _ => (),
            }
            Ok(())
        })?;
        let mut q = db.prepare("SELECT source FROM zeek_history_graph WHERE kind='run'")?;
        let mut rows = q.query([])?;
        while let Some(row) = rows.next()? {
            let mut data: Value =
                serde_json::from_slice(row.get_ref(0)?.as_blob().map_err(|_| invalid())?)?;
            let snapshot = data["snapshot"].take();
            let owner = text(&snapshot, "thread_id")?;
            if missing.contains_key(owner) {
                out.runs.entry(owner.into()).or_default().push(snapshot);
            }
        }
        if missing.keys().any(|t| t.starts_with("agent-task:")) {
            retained(db, "zeek_agent_tasks", |item| {
                let thread = format!("agent-task:{}", text(&item, "id")?);
                if !missing.contains_key(&thread) {
                    return Ok(());
                }
                let snapshot = parse(text(&item, "snapshot_json")?)?;
                if item["id"] != snapshot["id"]
                    || out
                        .children
                        .insert(thread, text(&snapshot, "development_id")?.into())
                        .is_some()
                {
                    return Err(invalid());
                }
                Ok(())
            })?;
            retained(db, "zeek_developments", |item| {
                let snapshot = parse(text(&item, "snapshot_json")?)?;
                if item["id"] != snapshot["id"] {
                    return Err(invalid());
                }
                if matches!(snapshot["status"].as_str(), Some("completed" | "cancelled")) {
                    out.settled.insert(text(&item, "id")?.into());
                }
                Ok(())
            })?;
        }
        Ok(out)
    }

    fn main(
        &self,
        db: &Connection,
        thread: &str,
        report: &Value,
        history: &History,
        gaps: &[Removed],
    ) -> Result<()> {
        let owners = self.runs.get(thread).ok_or_else(invalid)?;
        let mut versions = BTreeMap::new();
        let mut allowed = BTreeSet::from([
            "retention:namespace_head",
            "retention:branch_point",
            "retention:subgraph_parent",
        ]);
        for run in owners {
            let name = text(run, "id")?;
            let version = run["version"]
                .as_u64()
                .filter(|v| *v > 0)
                .ok_or_else(invalid)?;
            if !matches!(run["status"].as_str(),Some("succeeded"|"failed"|"cancelled"))||
                versions.insert(name,version).is_some()||
                db.prepare_cached(
                   "SELECT 1 FROM zeek_history_graph WHERE owner=? AND kind IN ('operation','process')
                    AND json_extract(CAST(source AS TEXT),'$.snapshot.status') IN('running','unknown','recovery_required')"
                )?.exists([name])?{return Err(invalid())}
            allowed.insert(name);
            let tip = &run["checkpoint_ref"];
            if !tip.is_null() {
                let id = text(tip, "checkpoint_id")?;
                if tip["thread_id"] != thread
                    || tip["checkpoint_ns"] != ""
                    || tip["config_digest"] != run["config_digest"]
                    || tip["graph_version"] != run["graph_version"]
                    || !history.contains("", id)
                    || !has_reason(report, id, name)
                {
                    return Err(invalid());
                }
            }
            if !self.pins.is_empty() {
                for (_, ns, id) in gaps {
                    let reference = json!({"thread_id":thread,"checkpoint_ns":ns,"checkpoint_id":id,
                        "graph_version":run["graph_version"],"config_digest":run["config_digest"]});
                    if self.pins.contains(&digest(&reference)?) {
                        return Err(invalid());
                    }
                }
            }
        }
        let pins = digest(&json!(self.pins))?;
        let signature = digest(
            &json!({"runs":versions,"header":[history.ids.len(),history.last],
            "pins":pins,"keep":report["target"],"format":1}),
        )?;
        if report["signature"] != signature {
            return Err(invalid());
        }
        let reasons = report["reasons"].as_object().ok_or_else(invalid)?;
        for (id, value) in reasons {
            let values = value
                .as_array()
                .filter(|v| !v.is_empty())
                .ok_or_else(invalid)?;
            if !history.ids.contains_key(id)
                || values
                    .iter()
                    .any(|v| v.as_str().is_none_or(|s| !allowed.contains(s)))
            {
                return Err(invalid());
            }
        }
        for id in history.heads.values() {
            if !has_reason(report, id, "retention:namespace_head") {
                return Err(invalid());
            }
        }
        let recent = report["target"].as_u64().ok_or_else(invalid)? as usize;
        if history
            .ids
            .keys()
            .rev()
            .skip(recent)
            .any(|id| !reasons.contains_key(id))
        {
            return Err(invalid());
        }
        Ok(())
    }

    fn child(&self, thread: &str, report: &Value, history: &History) -> Result<()> {
        let development = self.children.get(thread).ok_or_else(invalid)?;
        if !self.settled.contains(development)
            || self.runs.contains_key(thread)
            || !report["signature"].is_null()
        {
            return Err(invalid());
        }
        let reasons = report["reasons"].as_object().ok_or_else(invalid)?;
        if reasons.len() != history.ids.len()
            || history
                .ids
                .keys()
                .any(|id| report["reasons"][id] != json!(["retention:development_recovery"]))
        {
            return Err(invalid());
        }
        if self
            .child_pins
            .iter()
            .any(|(owner, ns, id)| owner == thread && !history.contains(ns, id))
        {
            return Err(invalid());
        }
        Ok(())
    }
}

struct History {
    ids: BTreeMap<String, String>,
    heads: BTreeMap<String, String>,
    last: String,
}

impl History {
    fn load(db: &Connection, thread: &str) -> Result<Self> {
        let mut q = db.prepare_cached(
            "SELECT resource_id,namespace,full_state FROM zeek_history_graph
             WHERE owner=? AND kind='checkpoint' ORDER BY resource_id",
        )?;
        let mut rows = q.query([thread])?;
        let mut ids = BTreeMap::new();
        let mut heads = BTreeMap::new();
        let mut last = String::new();
        while let Some(row) = rows.next()? {
            last = row.get(0)?;
            let ns: String = row.get(1)?;
            if !row.get::<_, bool>(2)? || ids.insert(last.clone(), ns.clone()).is_some() {
                return Err(invalid());
            }
            heads.insert(ns, last.clone());
        }
        Ok(Self { ids, heads, last })
    }
    fn contains(&self, namespace: &str, id: &str) -> bool {
        self.ids.get(id).is_some_and(|actual| actual == namespace)
    }
}

fn has_reason(report: &Value, id: &str, reason: &str) -> bool {
    report["reasons"][id]
        .as_array()
        .is_some_and(|entries| entries.iter().any(|v| v == reason))
}

pub(super) fn authorize(db: &Connection) -> Result<usize> {
    if db
        .prepare("SELECT 1 FROM zeek_history_expired")?
        .exists([])?
    {
        return Err(invalid());
    }
    let missing = expired(db)?;
    if missing.is_empty() {
        return Ok(0);
    }
    let sources = Proofs::read(db, &missing).map_err(stage("retention_report"))?;
    let mut insert=db.prepare(
        "INSERT INTO zeek_history_expired(ordinal,owner,namespace,predecessor,report_digest) VALUES(?,?,?,?,?)"
    )?;
    let mut authorized = 0;
    for (thread, gaps) in missing {
        let (version, report, digest) = sources
            .reports
            .get(&thread)
            .ok_or_else(|| stage("graph_parent")(invalid()))?;
        let kept = History::load(db, &thread).map_err(stage("retention_identity"))?;
        let count = report["retained"].as_u64().ok_or_else(invalid)?;
        let target = report["target"]
            .as_u64()
            .filter(|n| *n > 0)
            .ok_or_else(invalid)?;
        let removed = report["removed"].as_u64().ok_or_else(invalid)?;
        // An idempotent later pruning pass can report zero newly removed
        // rows. It must be a later report over the exact retained set.
        if count != kept.ids.len() as u64
            || count < target
            || (*version == 1 && removed < gaps.len() as u64)
        {
            return Err(stage("retention_proof")(invalid()));
        }
        if thread.starts_with("agent-task:") {
            sources
                .child(&thread, report, &kept)
                .map_err(stage("retention_owners"))?;
        } else {
            sources
                .main(db, &thread, report, &kept, &gaps)
                .map_err(stage("retention_identity"))?;
        }
        for (ordinal, ns, parent) in gaps {
            insert.execute(params![ordinal, thread, ns, parent, digest])?;
            authorized += 1;
        }
    }
    Ok(authorized)
}
