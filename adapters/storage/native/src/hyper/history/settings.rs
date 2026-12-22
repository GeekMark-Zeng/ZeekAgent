//! The old service kept an independent revision for each workspace, including
//! explicit switches back to inherited intake. Dropping that revision would
//! let an old request change the policy of a restored workspace.
use super::*;

const PREFIX: &str = "hyperagent.workspace_intake:";

struct Policy<'a> {
    workspace: &'a str,
    version: i64,
    intake: &'static str,
}

fn source(row: &Value) -> Result<Option<Policy<'_>>> {
    let Some(workspace) = row["key"].as_str().and_then(|key| key.strip_prefix(PREFIX)) else {
        return Ok(None);
    };
    let version = int(row, "version")?;
    if workspace.trim().is_empty() || version <= 0 || version == i64::MAX {
        return Err(bad());
    }
    let parsed;
    let doc = match &row["value_json"] {
        Value::String(text) => {
            parsed = zeekagent_domain::strict_json(text).map_err(|_| bad())?;
            &parsed
        }
        value => value,
    };
    let intake = match doc["intake"].as_str() {
        Some("paused") => "paused",
        Some("inherit") => "inherit",
        _ => return Err(bad()),
    };
    Ok(Some(Policy {
        workspace,
        version,
        intake,
    }))
}

fn restore_intake(db: &Connection, row: &Value) -> Result<()> {
    if let Some(policy) = source(row)? {
        let inserted = db
            .prepare_cached(
                "INSERT INTO zeek_hyper_intake(workspace_id,version,intake)
             SELECT id,?2,?3 FROM zeek_workspaces WHERE id=?1
             ON CONFLICT(workspace_id) DO NOTHING",
            )?
            .execute(params![policy.workspace, policy.version, policy.intake])?;
        if inserted != 1 {
            return Err(bad());
        }
    }
    Ok(())
}

fn read(db: &Connection, mut other: impl FnMut(Value) -> Result<()>) -> Result<config::Original> {
    let mut coordinator = None;
    crate::history::retained(db, "zeek_service_meta", |row| {
        if row["key"] != config::COORDINATOR_SETTING {
            return other(row);
        }
        if coordinator.is_some() {
            return Err(bad());
        }
        coordinator = Some(config::Original::read(&row)?);
        Ok(())
    })?;
    config::Original::from_source(db, coordinator)
}

pub(super) fn restore(db: &Connection) -> Result<()> {
    read(db, |row| {
        if row["key"] == "hyperagent.notification_preferences" {
            let mut doc = decode(&row["value_json"])?;
            doc["version"] = json!(int(&row, "version")?);
            db.execute(
                "UPDATE zeek_hyper_config SET preferences=? WHERE id=1",
                [doc.to_string()],
            )?;
            Ok(())
        } else {
            restore_intake(db, &row)
        }
    })?
    .install(db)
}

fn lost_selection() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "Reimport the original coordinator settings into a fresh profile.",
    )
    .details(json!({"check":"coordinator_selection_reimport_required"}))
}

fn reimport() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "Reimport the workspace intake policies into a fresh profile.",
    )
    .details(json!({"check":"workspace_intake_reimport_required"}))
}

/// An earlier review could have a valid digest yet lack every policy.
/// Compare only before cutover, never overwrite a later user decision.
pub(crate) fn verify(db: &Connection) -> Result<()> {
    let mut seen = BTreeSet::new();
    let mut query = db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=? AND version=? AND intake=?",
    )?;
    let coordinator = read(db, |row| {
        if let Some(policy) = source(&row).map_err(|_| reimport())?
            && (!seen.insert(policy.workspace.to_owned())
                || !query.exists(params![policy.workspace, policy.version, policy.intake])?)
        {
            return Err(reimport());
        }
        Ok(())
    })
    .map_err(|e| {
        if e.details["check"].is_string() {
            e
        } else {
            lost_selection()
        }
    })?;
    coordinator.confirm(db).map_err(|_| lost_selection())?;
    let count: usize = db.query_row("SELECT count(*) FROM zeek_hyper_intake", [], |r| r.get(0))?;
    if count != seen.len() {
        return Err(reimport());
    }
    Ok(())
}
