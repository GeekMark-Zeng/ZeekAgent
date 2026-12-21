use super::*;
use crate::configuration::validate_api;

pub(super) type Records<'a> = BTreeMap<&'a str, &'a Value>;

fn optional<'a>(v: &'a Value, k: &str) -> Result<Option<&'a str>> {
    if v[k].is_null() {
        Ok(None)
    } else {
        field(v, k).map(Some)
    }
}

pub(super) fn records<'a>(data: &'a Value, name: &str) -> Result<Records<'a>> {
    let mut output = BTreeMap::new();
    for item in list(data, "sessions")? {
        for row in list(item, name)? {
            if let Some(existing) = output.insert(field(row, "id")?, row)
                && existing != row
            {
                return Err(invalid());
            }
        }
    }
    Ok(output)
}

pub(super) fn ordered<'a>(entities: &Records<'a>, parent: &str) -> Result<Vec<&'a Value>> {
    let mut finished = BTreeSet::new();
    let mut ordered = Vec::with_capacity(entities.len());
    for &id in entities.keys() {
        if finished.contains(id) {
            continue;
        }
        let mut stack = vec![];
        let mut visiting = BTreeSet::new();
        let mut next = Some(id);
        while let Some(name) = next {
            if finished.contains(name) {
                break;
            }
            if !visiting.insert(name) {
                return Err(invalid());
            }
            let row = *entities.get(name).ok_or_else(invalid)?;
            stack.push((name, row));
            next = optional(row, parent)?;
            if let Some(parent_id) = next
                && row["run_id"] != entities.get(parent_id).ok_or_else(invalid)?["run_id"]
            {
                return Err(invalid());
            }
        }
        for (name, row) in stack.into_iter().rev() {
            finished.insert(name);
            ordered.push(row);
        }
    }
    Ok(ordered)
}

fn artifacts(item: &Value, property: &str, available: &BTreeSet<&str>) -> Result<()> {
    if item.get(property).is_some() {
        for id in list(item, property)? {
            if !available.contains(id.as_str().ok_or_else(invalid)?) {
                return Err(invalid());
            }
        }
    }
    Ok(())
}

fn blocks(item: &Value, available: &BTreeSet<&str>) -> Result<()> {
    for block in list(item, "content_blocks")? {
        if optional(block, "artifact_id")?.is_some_and(|id| !available.contains(id)) {
            return Err(invalid());
        }
    }
    Ok(())
}

fn links(data: &Value) -> Result<()> {
    let epoch = data["session"]["context_epoch"].as_u64().unwrap_or(0);
    let mut messages = BTreeSet::new();
    for record in list(data, "messages")? {
        if !messages.insert(field(record, "id")?) {
            return Err(invalid());
        }
    }
    for link in list(data, "links")? {
        manifest::exact(link, &["message_id", "context_epoch"])?;
        if !messages.remove(field(link, "message_id")?)
            || link["context_epoch"].as_u64().is_none_or(|n| n > epoch)
        {
            return Err(invalid());
        }
    }
    if !messages.is_empty() {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn validate<'a>(
    bundle: &'a Value,
    assets: &BTreeSet<&str>,
    mut ids: BTreeSet<&'a str>,
) -> Result<()> {
    let mut sessions = BTreeMap::new();
    let turns = records(bundle, "turns")?;
    let runs = records(bundle, "runs")?;
    let actors = records(bundle, "invocations")?;
    let attempts = records(bundle, "attempts")?;
    let mut versions = BTreeMap::new();
    let mut holders = BTreeMap::new();
    let mut unique = BTreeSet::new();
    let mut positions = BTreeSet::new();
    for item in list(bundle, "sessions")? {
        manifest::exact(
            item,
            &[
                "schema_version",
                "captured_at",
                "session",
                "messages",
                "invocations",
                "attempts",
                "operations",
                "turns",
                "runs",
                "links",
            ],
        )?;
        if item["schema_version"] != "1.0" {
            return Err(invalid());
        }
        time::OffsetDateTime::parse(
            field(item, "captured_at")?,
            &time::format_description::well_known::Rfc3339,
        )
        .map_err(|_| invalid())?;
        let session = &item["session"];
        let owner = field(session, "id")?;
        if !ids.insert(owner)
            || !session["deleted_at"].is_null()
            || session["workspace_id"] != bundle["workspace"]["id"]
        {
            return Err(invalid());
        }
        validate_api("Session", session)?;
        sessions.insert(owner, session);
        links(item)?;
        for (key, schema) in [
            ("turns", "Turn"),
            ("runs", "Run"),
            ("invocations", "Invocation"),
            ("attempts", "Attempt"),
            ("operations", "Operation"),
            ("messages", "Message"),
        ] {
            for v in list(item, key)? {
                validate_api(schema, v)?;
                if key != "messages" && !unique.insert((key, field(v, "id")?)) {
                    return Err(invalid());
                }
                if key == "runs" || key == "turns" {
                    if v["session_id"] != owner {
                        return Err(invalid());
                    }
                } else if key != "messages"
                    && runs
                        .get(field(v, "run_id")?)
                        .is_none_or(|run| run["session_id"] != owner)
                {
                    return Err(invalid());
                }
            }
        }
        for msg in list(item, "messages")? {
            let key = field(msg, "id")?;
            let version = msg["version"]
                .as_u64()
                .filter(|n| *n > 0)
                .ok_or_else(invalid)?;
            if versions
                .insert((key, version), msg)
                .is_some_and(|prior| prior != msg)
            {
                return Err(invalid());
            }
            if holders
                .insert(key, field(msg, "session_id")?)
                .is_some_and(|prior| prior != msg["session_id"])
            {
                return Err(invalid());
            }
            if digest(&msg["content_blocks"])? != msg["content_digest"] {
                return Err(invalid());
            }
            blocks(msg, assets)?;
        }
    }
    ordered(&actors, "parent_id")?;
    ordered(&attempts, "parent_attempt_id")?;
    ordered(&sessions, "parent_session_id")?;
    for turn in turns.values() {
        if !positions.insert((
            field(turn, "session_id")?,
            turn["ordinal"].as_u64().ok_or_else(invalid)?,
        )) {
            return Err(invalid());
        }
        let input = &turn["input"];
        artifacts(input, "attachments", assets)?;
        blocks(input, assets)?;
        if let Some(run) = optional(turn, "effective_run_id")?
            && runs.get(run).is_none_or(|r| r["turn_id"] != turn["id"])
        {
            return Err(invalid());
        }
    }
    for run in runs.values() {
        if turns
            .get(field(run, "turn_id")?)
            .is_none_or(|t| t["session_id"] != run["session_id"])
        {
            return Err(invalid());
        }
        if let Some(prior) = optional(run, "retry_of_run_id")?
            && runs
                .get(prior)
                .is_some_and(|p| p["turn_id"] != run["turn_id"])
        {
            return Err(invalid());
        }
    }
    for actor in actors.values() {
        artifacts(actor, "artifact_ids", assets)?;
    }
    for attempt in attempts.values() {
        if actors
            .get(field(attempt, "invocation_id")?)
            .is_none_or(|actor| actor["run_id"] != attempt["run_id"])
        {
            return Err(invalid());
        }
    }
    for item in list(bundle, "sessions")? {
        let owner = field(&item["session"], "id")?;
        let mut ancestors = BTreeSet::new();
        let mut current = Some(owner);
        while let Some(origin) = current {
            ancestors.insert(origin);
            current = optional(
                sessions.get(origin).ok_or_else(invalid)?,
                "parent_session_id",
            )?;
        }
        for msg in list(item, "messages")? {
            let origin = field(msg, "session_id")?;
            if !ancestors.contains(origin) {
                return Err(invalid());
            }
            if let Some(id) = optional(msg, "turn_id")?
                && turns
                    .get(id)
                    .is_none_or(|turn| turn["session_id"] != origin)
            {
                return Err(invalid());
            }
            for (field_name, entities) in [("invocation_id", &actors), ("attempt_id", &attempts)] {
                if let Some(id) = optional(msg, field_name)? {
                    let record = entities.get(id).ok_or_else(invalid)?;
                    let run = runs.get(field(record, "run_id")?).ok_or_else(invalid)?;
                    if run["session_id"] != origin
                        || (!msg["turn_id"].is_null() && run["turn_id"] != msg["turn_id"])
                        || field_name == "attempt_id"
                            && !msg["invocation_id"].is_null()
                            && record["invocation_id"] != msg["invocation_id"]
                    {
                        return Err(invalid());
                    }
                }
            }
        }
    }
    Ok(())
}
