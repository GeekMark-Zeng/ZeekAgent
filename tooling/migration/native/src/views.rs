//! Read the independently verified candidate through the same read-only
//! projections as Studio. No worker, process, provider or user path is opened.
//! The report carries only counts, never source identifiers or content.
use super::Error;
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_storage::{Call, history::Inspection};

type Result<T> = std::result::Result<T, Error>;

fn check(name: &'static str) -> Error {
    Error::Stage(json!({"stage":"verify_views","check":name}))
}

fn text<'a>(value: &'a Value, field: &str) -> Result<&'a str> {
    value[field]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(|| check("missing_identity"))
}

fn number(value: &Value, field: &str) -> Result<u64> {
    value[field].as_u64().ok_or_else(|| check("invalid_count"))
}

fn request(operation: &'static str, key: &str, id: &str) -> Call {
    let mut cmd = Call::new(operation);
    if !key.is_empty() {
        cmd.path.insert(key.to_owned(), id.to_owned());
    }
    cmd
}

async fn read(view: &Inspection, call: Call) -> Result<Value> {
    let op = call.operation.clone();
    let answer = view
        .read(call)
        .await
        .map_err(|e| Error::Stage(json!({"stage":"verify_views","check":op,"status":e.status})))?;
    if answer.status != 200 {
        return Err(check("unexpected_status"));
    }
    Ok(answer.body)
}

/// Hold at most a single API page. The same cursor must never repeat.
struct Pages<'a> {
    operation: &'static str,
    key: &'a str,
    id: &'a str,
    cursor: Option<String>,
    done: bool,
}
impl<'a> Pages<'a> {
    fn new(operation: &'static str, key: &'a str, id: &'a str) -> Self {
        Self {
            operation,
            key,
            id,
            cursor: None,
            done: false,
        }
    }
    async fn next(&mut self, view: &Inspection) -> Result<Option<Vec<Value>>> {
        if self.done {
            return Ok(None);
        }
        let mut req = request(self.operation, self.key, self.id);
        req.query.insert("limit".into(), "100".into());
        if let Some(cursor) = &self.cursor {
            req.query.insert("cursor".into(), cursor.clone());
        }
        let mut page = read(view, req).await?;
        let Value::Array(items) = page["items"].take() else {
            return Err(check("missing_page"));
        };
        match &page["next_cursor"] {
            Value::Null => self.done = true,
            Value::String(next)
                if !items.is_empty() && !next.is_empty() && Some(next) != self.cursor.as_ref() =>
            {
                self.cursor = Some(next.clone());
            }
            _ => return Err(check("invalid_cursor")),
        }
        Ok(Some(items))
    }
}

#[derive(Default, Serialize)]
struct Report {
    workspaces: u64,
    sessions: u64,
    working_copies: u64,
    messages: u64,
    runs: u64,
    checkpoints: u64,
    checkpoint_paths: u64,
    evidence_items: u64,
    change_sets: u64,
    changed_files: u64,
    diffs: u64,
    omitted: BTreeMap<String, u64>,
}

impl Report {
    async fn inspect_copy(&mut self, view: &Inspection, copy: &str, session: &str) -> Result<()> {
        let wrapper = read(view, request("getWorkingCopy", "copy_id", copy)).await?;
        if wrapper["id"] != copy || wrapper["session_id"] != session {
            return Err(check("copy_binding"));
        }
        self.working_copies += 1;
        let mut pages = Pages::new("listChangeSets", "copy_id", copy);
        while let Some(items) = pages.next(view).await? {
            for saved in items {
                let id = text(&saved, "id")?;
                let current = read(view, request("getChangeSet", "changeset_id", id)).await?;
                if current != saved || current["working_copy_id"] != copy {
                    return Err(check("change_identity"));
                }
                let mut files = Pages::new("listChangeFiles", "changeset_id", id);
                let mut count = 0;
                while let Some(items) = files.next(view).await? {
                    count += items.len() as u64;
                }
                if count != number(&current, "file_count")? {
                    return Err(check("change_files"));
                }
                self.change_sets += 1;
            }
        }
        Ok(())
    }

    async fn inspect_record(
        &mut self,
        view: &Inspection,
        session: &str,
        item: &Value,
    ) -> Result<()> {
        let id = text(&item["checkpoint_ref"], "checkpoint_id")?;
        let run = text(item, "source_run_id")?;
        for section in ["paths", "passed", "failed", "blocked"] {
            let total = if section == "paths" {
                number(item, "changed_path_count")?
            } else {
                item["outcome_counts"][section].as_u64().unwrap_or(0)
            };
            if section != "paths" && total == 0 {
                continue;
            }
            let mut start = 0;
            loop {
                let mut q = request("getCheckpointDetails", "checkpoint_id", id);
                q.path.insert("session_id".into(), session.into());
                q.query.insert("section".into(), section.into());
                q.query.insert("run_id".into(), run.into());
                q.query.insert("offset".into(), start.to_string());
                let detail = read(view, q).await?;
                let list = if section == "paths" { "paths" } else { "items" };
                let count = detail[list]
                    .as_array()
                    .ok_or_else(|| check("missing_checkpoint_page"))?
                    .len() as u64;
                if detail["checkpoint_id"] != id
                    || detail["session_id"] != session
                    || detail["source_run_id"] != run
                    || detail["section"] != section
                    || number(&detail, "total")? != total
                    || start + count > total
                {
                    return Err(check("checkpoint_identity"));
                }
                start += count;
                if start == total {
                    if !detail["next_offset"].is_null() {
                        return Err(check("checkpoint_end"));
                    }
                    break;
                }
                if count == 0 || number(&detail, "next_offset")? != start {
                    return Err(check("checkpoint_cursor"));
                }
            }
            if section == "paths" {
                self.checkpoint_paths += total
            } else {
                self.evidence_items += total
            }
        }
        self.checkpoints += 1;
        Ok(())
    }

    async fn inspect_run(&mut self, view: &Inspection, id: &str, session: &str) -> Result<()> {
        let snapshot = read(view, request("getRunSnapshot", "run_id", id)).await?;
        if snapshot["run"]["id"] != id || snapshot["run"]["session_id"] != session {
            return Err(check("run_identity"));
        }
        self.runs += 1;
        let mut offset = 0;
        loop {
            let mut call = request("getRunChanges", "run_id", id);
            call.query.insert("offset".into(), offset.to_string());
            let page = read(view, call).await?;
            if page["run_id"] != id || page["session_id"] != session {
                return Err(check("run_changes"));
            }
            let files = page["files"]
                .as_array()
                .ok_or_else(|| check("change_page"))?;
            for file in files {
                let path = text(file, "path")?;
                let mut req = request("getRunChangeDiff", "run_id", id);
                req.query.insert("path".into(), path.into());
                req.query
                    .insert("revision".into(), text(&page, "revision")?.into());
                let data = read(view, req).await?;
                if data["path"] != path {
                    return Err(check("diff_path"));
                }
                self.changed_files += 1;
                match data["omitted_reason"].as_str() {
                    None if data["diff"].is_string() => self.diffs += 1,
                    Some(
                        reason @ ("size_limit"
                        | "line_limit"
                        | "comparison_limit"
                        | "metadata_only"
                        | "binary"
                        | "snapshot_unavailable"
                        | "intervening_changes"),
                    ) => {
                        *self.omitted.entry(reason.to_owned()).or_default() += 1;
                    }
                    _ => return Err(check("invalid_diff")),
                }
            }
            offset += files.len() as u64;
            if page["next_offset"].is_null() {
                if offset != number(&page, "total")? {
                    return Err(check("changed_file_total"));
                }
                break;
            }
            if files.is_empty() || number(&page, "next_offset")? != offset {
                return Err(check("change_cursor"));
            }
        }
        Ok(())
    }

    async fn inspect_session(&mut self, view: &Inspection, saved: Value) -> Result<()> {
        let session = text(&saved, "id")?;
        let current = read(view, request("getSession", "session_id", session)).await?;
        if current != saved {
            return Err(check("session_identity"));
        }
        self.sessions += 1;
        if let Some(copy) = current["working_copy_id"].as_str() {
            self.inspect_copy(view, copy, session).await?;
        }
        let mut messages = Pages::new("listMessages", "session_id", session);
        while let Some(items) = messages.next(view).await? {
            for saved in items {
                let id = text(&saved, "id")?;
                let original = read(view, request("getMessage", "message_id", id)).await?;
                // Forked membership can pin an older version of the same message.
                if original["id"] != id
                    || number(&original, "version")? < number(&saved, "version")?
                    || original["version"] == saved["version"]
                        && original["content_digest"] != saved["content_digest"]
                {
                    return Err(check("message_identity"));
                }
                self.messages += 1;
            }
        }
        let mut runs = Pages::new("listSessionRuns", "session_id", session);
        let mut seen = BTreeSet::new();
        while let Some(items) = runs.next(view).await? {
            for item in items {
                if item["session_id"] != session {
                    continue;
                }
                let id = text(&item, "id")?;
                if !seen.insert(id.to_owned()) {
                    return Err(check("duplicate_run"));
                }
                self.inspect_run(view, id, session).await?;
            }
        }
        let mut checkpoints = Pages::new("listCheckpoints", "session_id", session);
        while let Some(items) = checkpoints.next(view).await? {
            for item in items {
                if !seen.contains(text(&item, "source_run_id")?) {
                    return Err(check("checkpoint_owner"));
                }
                self.inspect_record(view, session, &item).await?;
            }
        }
        Ok(())
    }
}

pub(super) fn verify(view: &Inspection) -> Result<Value> {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .map_err(|_| Error::Storage)?;
    runtime.block_on(async {
        let mut report = Report::default();
        let mut workspaces = Pages::new("listWorkspaces", "", "");
        let mut ids = BTreeSet::new();
        while let Some(items) = workspaces.next(view).await? {
            for entry in items {
                let id = text(&entry, "id")?;
                if !ids.insert(id.to_owned())
                    || read(view, request("getWorkspace", "workspace_id", id)).await? != entry
                {
                    return Err(check("workspace_identity"));
                }
                report.workspaces += 1;
            }
        }
        let mut sessions = Pages::new("listSessions", "", "");
        while let Some(items) = sessions.next(view).await? {
            for entry in items {
                if entry["workspace_id"]
                    .as_str()
                    .is_some_and(|k| !ids.contains(k))
                {
                    return Err(check("session_owner"));
                }
                report.inspect_session(view, entry).await?;
            }
        }
        serde_json::to_value(report).map_err(|_| Error::Review)
    })
}
