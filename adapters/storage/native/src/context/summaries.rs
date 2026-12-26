//! An active record is only an index. Recheck its scope, immutable artifact,
//! complete message groups and the current permission fence before reuse.
use super::*;
use crate::{artifacts, execution::Lease, hyper::handoffs};
use sources::Item;
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};
use zeekagent_context::{Source, View, estimate, history_message};

pub(super) fn index(db: &Connection, session: &str, epoch: u64) -> Result<Vec<Value>> {
    let mut q = db.prepare_cached(
        "SELECT artifact_id,kind,snapshot_json FROM zeek_context_summaries
       WHERE session_id=? AND context_epoch=? AND (active=1 OR kind='automatic')
       ORDER BY kind='manual' DESC,created_at DESC,artifact_id",
    )?;
    let mut rows = q.query(params![session, epoch])?;
    let mut entries = Vec::new();
    while let Some(row) = rows.next()? {
        let record: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        if record["session_id"] != session
            || record["context_epoch"] != epoch
            || record["artifact_id"] != row.get::<_, String>(0)?
            || record["kind"] != row.get::<_, String>(1)?
        {
            return Err(changed());
        }
        entries.push(record)
    }
    Ok(entries)
}

fn fence(db: &Connection, session: &str, epoch: u64, records: &[Value]) -> Result<String> {
    let permission:u64=db.prepare_cached(
        "SELECT permission_revision FROM zeek_sessions WHERE id=? AND context_epoch=? AND deleted_at IS NULL"
    )?.query_row(params![session,epoch],|r|r.get(0)).optional()?.ok_or_else(changed)?;
    if handoffs::has_history(db, session)? {
        return Err(changed());
    }
    let mut artifacts = Vec::new();
    for value in records {
        artifacts.push(metadata(db, value)?);
    }
    conversations::digest(&json!([
        session,
        epoch,
        permission,
        records,
        artifacts,
        sources::frontier(db, session, epoch)?
    ]))
}

pub(super) fn validate(db: &Connection, session: &str, epoch: u64, expected: &str) -> Result<()> {
    let current = index(db, session, epoch)?;
    if expected != fence(db, session, epoch, &current)? {
        return Err(changed());
    }
    Ok(())
}

pub(crate) fn before_request(db: &Connection, lease: &Lease, attempt: &str) -> Result<()> {
    let captured: Option<String> = db
        .prepare_cached(
            "SELECT r.digest FROM zeek_context_reuse r JOIN zeek_contexts c ON c.id=r.context_id
         WHERE c.attempt_id=? AND c.session_id=?",
        )?
        .query_row(params![attempt, lease.session_id], |r| r.get(0))
        .optional()?;
    if let Some(expected) = captured {
        let epoch = lease.configuration["context_epoch"]
            .as_u64()
            .ok_or_else(changed)?;
        validate(db, &lease.session_id, epoch, &expected)?;
    }
    Ok(())
}

pub(super) fn metadata(db: &Connection, record: &Value) -> Result<Value> {
    let id = record["artifact_id"].as_str().ok_or_else(changed)?;
    let meta = artifacts::get(db, id)?;
    if meta["id"] != id
        || meta["status"] != "ready"
        || meta["digest"] != record["artifact_digest"]
        || meta["origin"]["session_id"] != record["session_id"]
        || meta["origin"]["kind"] != "context"
        || meta["origin"]["purpose"] != "summary"
    {
        return Err(changed());
    }
    let origin = &meta["origin"];
    if record["kind"] == "automatic"
        && (!origin["invocation_id"].is_null() || !origin["run_id"].is_null())
        && !db
            .prepare_cached(
                "SELECT 1 FROM zeek_invocations i JOIN zeek_runs r ON i.run_id=r.id
             JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
             WHERE i.id=? AND r.id=? AND i.parent_id IS NULL AND r.session_id=?
               AND json_extract(c.snapshot_json,'$.context_epoch')=?",
            )?
            .exists(params![
                origin["invocation_id"].as_str(),
                origin["run_id"].as_str(),
                record["session_id"].as_str(),
                record["context_epoch"].as_u64()
            ])?
    {
        return Err(changed());
    }
    Ok(meta)
}

pub(super) fn read(directory: &Path, meta: &Value, record: &Value) -> Result<Value> {
    let bytes = artifacts::load_blob(
        directory,
        meta["digest"].as_str().ok_or_else(changed)?,
        meta["byte_length"].as_u64().ok_or_else(changed)?,
        artifacts::UPLOAD_LIMIT as u64,
    )?;
    let value = zeekagent_domain::strict_json(std::str::from_utf8(&bytes).map_err(|_| changed())?)
        .map_err(|_| changed())?;
    if value["sources"] != record["sources"] {
        return Err(changed());
    }
    if value["format"] == "zeek.context-summary/1" {
        if value["session_id"] != record["session_id"]
            || value["context_epoch"] != record["context_epoch"]
            || value["preview_id"] != meta["origin"]["preview_id"]
            || value["kind"] != record["kind"]
        {
            return Err(changed());
        }
        let document = &value["document"];
        super::generation::validate(document)?;
        return Ok(document.clone());
    }
    // Older immutable records contain a serialized HumanMessage. Its content
    // stays quoted as historical data, without activating a framework class.
    let old = &value["message"];
    if old["type"] != "human" {
        return Err(changed());
    }
    let text = old["data"]["content"]
        .as_str()
        .filter(|v| !v.trim().is_empty())
        .ok_or_else(changed)?;
    match value.get("format") {
        None => Ok(json!({"narrative":text})),
        Some(tag) if tag == "zeek.context-segment/1" && record["kind"] == "automatic" => {
            // The previous engine embedded the canonical document in a
            // HumanMessage. Keep only its checked data, never the wrapper.
            let document = &value["document"];
            super::generation::validate(document)?;
            if !meta["origin"]["invocation_id"].is_string()
                || !meta["origin"]["run_id"].is_string()
                || !text.contains(&document.to_string())
                || !matches!(value.get("original_input_tokens"), Some(n) if n.is_null() || n.is_u64())
            {
                return Err(changed());
            }
            Ok(document.clone())
        }
        Some(_) => Err(changed()),
    }
}

struct Part {
    record: Value,
    meta: Value,
    sources: Vec<Source<()>>,
    requests: Vec<String>,
    summary: Value,
    first: usize,
}

#[derive(Default)]
pub(crate) struct Plan {
    pub digest: Option<String>,
    selected: BTreeSet<String>,
    positions: BTreeMap<String, usize>,
    parts: Vec<Part>,
}

impl Plan {
    pub fn run(db: &Connection, lease: &Lease, epoch: u64) -> Result<Self> {
        if lease.configuration["replay_preview_id"].is_string()
            || lease.configuration["workflow"].is_object()
            || !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_context_summaries c
                JOIN zeek_sessions s ON s.id=c.session_id AND s.context_epoch=c.context_epoch
                WHERE c.session_id=? AND c.context_epoch=? AND (c.active=1 OR c.kind='automatic')",
                )?
                .exists(params![lease.session_id, epoch])?
        {
            return Ok(Self::default());
        }
        let items = sources::log(db, &lease.session_id, epoch, Some(&lease.turn_id))?;
        Self::pick(
            db,
            &lease.session_id,
            epoch,
            &items,
            lease.configuration["context"]["automatic_compression"] != false,
        )
    }
    pub(super) fn pick(
        db: &Connection,
        session: &str,
        epoch: u64,
        items: &[Item],
        auto: bool,
    ) -> Result<Self> {
        let records = index(db, session, epoch)?;
        let mut plan = Self::default();
        if records.is_empty() || handoffs::has_history(db, session)? {
            return Ok(plan);
        }
        let mut eligible = BTreeMap::new();
        let mut counts = BTreeMap::<usize, usize>::new();
        for (i, item) in items.iter().enumerate() {
            if let Some(group) = item.group {
                *counts.entry(group).or_default() += 1;
                eligible.insert(item.id.as_str(), (i, item, group));
            }
        }
        let mut candidates = records
            .iter()
            .filter(|v| v["kind"] == "manual" || auto && v["kind"] == "automatic")
            .collect::<Vec<_>>();
        candidates.sort_by_key(|v| {
            std::cmp::Reverse((
                v["kind"] == "manual",
                v["sources"].as_array().map_or(0, Vec::len),
            ))
        });
        'next: for value in candidates {
            let list = value["sources"]
                .as_array()
                .filter(|s| !s.is_empty())
                .ok_or_else(changed)?;
            let mut covered = BTreeMap::<usize, usize>::new();
            let mut sources = Vec::new();
            let mut requests = Vec::new();
            let mut indices = BTreeSet::new();
            for source in list {
                let id = source["id"].as_str().ok_or_else(changed)?;
                let Some(&(index, item, group)) = eligible.get(id) else {
                    continue 'next;
                };
                if plan.contains(id) || !indices.insert(index) || *source != item.source() {
                    continue 'next;
                }
                *covered.entry(group).or_default() += 1;
                if let Some(user) = &item.user {
                    requests.push(user.clone())
                }
                sources.push(Source {
                    session_id: session.into(),
                    context_epoch: epoch,
                    message_id: id.into(),
                    version: item.version,
                    digest: item.digest.clone(),
                    message: (),
                })
            }
            let first = *indices.first().ok_or_else(changed)?;
            // A dangling tool call is excluded from both preview and reuse.
            // A skipped, otherwise eligible message must stay in sequence.
            let last = *indices.last().ok_or_else(changed)?;
            if items[first..=last]
                .iter()
                .filter(|v| v.group.is_some())
                .count()
                != indices.len()
                || covered.iter().any(|(key, n)| counts.get(key) != Some(n))
            {
                continue;
            }
            let meta = metadata(db, value)?;
            plan.selected
                .extend(sources.iter().map(|s| s.message_id.clone()));
            plan.parts.push(Part {
                record: value.clone(),
                meta,
                sources,
                requests,
                summary: Value::Null,
                first,
            })
        }
        if !plan.parts.is_empty() {
            plan.parts.sort_by_key(|p| std::cmp::Reverse(p.first));
            plan.positions = items
                .iter()
                .enumerate()
                .map(|(i, item)| (item.id.clone(), i))
                .collect();
            plan.digest = Some(fence(db, session, epoch, &records)?);
        }
        Ok(plan)
    }
    pub fn contains(&self, id: &str) -> bool {
        self.selected.contains(id)
    }
    pub fn load(&mut self, directory: &Path) -> Result<()> {
        for part in &mut self.parts {
            part.summary = read(directory, &part.meta, &part.record)?;
        }
        Ok(())
    }
    pub fn verify(&self, db: &Connection, session: &str, epoch: u64) -> Result<()> {
        if let Some(token) = &self.digest {
            validate(db, session, epoch, token)?;
        }
        Ok(())
    }
    pub(super) fn tokens(&self) -> u64 {
        self.parts
            .iter()
            .map(|v| estimate(&history_message(&v.requests, &v.summary)))
            .fold(0, u64::saturating_add)
    }
    /// A summary replaces only its own contiguous source range. Compare
    /// whole exchanges so a tool result cannot be separated from its call.
    pub fn attach_before(&mut self, view: &mut View, group: &[Source]) -> Result<()> {
        if self.parts.is_empty() {
            return Ok(());
        }
        let position = group
            .iter()
            .filter_map(|s| self.positions.get(&s.message_id))
            .min()
            .copied()
            .unwrap_or(usize::MAX);
        while self.parts.last().is_some_and(|p| p.first < position) {
            let part = self.parts.pop().ok_or_else(changed)?;
            view.add_summary(part.sources, &part.requests, &part.summary)
                .map_err(|_| changed())?;
        }
        Ok(())
    }
}
