//! Only the admitted writer installs transaction-local observers. They
//! cannot be removed by an HTTP request or infer success from a log entry.
use super::{State, changed, current, files, registered};
use crate::{Result, profile::Profile};
use rusqlite::Connection;
use std::fmt::Write;

#[derive(PartialEq)]
pub(crate) struct Admission {
    digest: String,
    closed: bool,
    phase: String,
}

impl From<&State> for Admission {
    fn from(state: &State) -> Self {
        Self {
            digest: state.digest.clone(),
            closed: state.closed,
            phase: state.phase.clone(),
        }
    }
}

/// Pin the paired executable and legacy service lock for the lifetime of
/// every open store reader, including a reader winding down after shutdown.
pub(crate) fn attach(profile: &mut Profile) -> Result<Option<Admission>> {
    if profile.fresh {
        return Ok(None);
    }
    let db = Profile::reader(&profile.file)?;
    // Opening the writer switches SQLite to WAL and changes its header.
    // Reject any inactive transfer or backup before that can happen. The
    // writer repeats the same check in its own exclusive admission step.
    super::super::ready(&db)?;
    super::super::backup::resume::attach(profile, &db)?;
    let saved = registered(&db)?;
    super::studio::check_binding(profile, saved.as_ref())?;
    let Some(saved) = saved else {
        return Ok(None);
    };
    let admitted = Some(Admission::from(&saved));
    if saved.phase == "restored" {
        if super::super::backup::marker(&db)?.is_none() {
            return Err(changed());
        }
        return Ok(admitted);
    }
    let active = current(&db, &profile.root, &saved.digest)?;
    if active.phase != "active" {
        return Err(changed());
    }
    if active.closed {
        // Updates may replace the binaries after observation. The original
        // writer must remain fenced for Studio and standalone profiles alike.
        let legacy = &active.pair.legacy;
        legacy.verify()?;
        if crate::profile::plain(&legacy.path.join("native.sqlite3"), false)? {
            return Err(changed());
        }
        profile
            .switch_pins
            .push(files::marker(&legacy.path, active.programs.owner(), false)?);
        return Ok(admitted);
    }
    let exe = std::env::current_exe()
        .map_err(|_| changed())?
        .canonicalize()
        .map_err(|_| changed())?;
    if exe != active.pair.service.path {
        return Err(changed());
    }
    let pins = files::check(&active.pair, active.programs.owner(), false)?;
    profile.switch_pins.push(pins.source);
    profile.switch_pins.extend(pins.marker);
    profile.switch_pins.extend(pins.files);
    Ok(admitted)
}

pub(crate) fn install(db: &Connection, admitted: Option<Admission>) -> Result<()> {
    let state = registered(db)?;
    if admitted != state.as_ref().map(Admission::from) {
        return Err(changed());
    }
    let Some(state) = state else { return Ok(()) };
    if state.phase == "active" {
        state.pair.native.verify()?;
        if super::epoch(db)? != state.pair.target_epoch {
            return Err(changed());
        }
    }
    if state.phase != "active" || state.closed || state.write.is_some() && state.effect.is_some() {
        return Ok(());
    }
    let mut tables = db.prepare(
        "SELECT name FROM pragma_table_list
        WHERE schema='main' AND type='table' AND (name GLOB 'zeek_*' OR name='native_profile')
        AND name NOT IN ('zeek_cutover','zeek_cutover_history') ORDER BY name",
    )?;
    let mut triggers = String::new();
    for table in tables.query_map([], |r| r.get::<_, String>(0))? {
        let table = table?;
        if !table
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_')
        {
            return Err(changed());
        }
        for action in ["INSERT", "UPDATE", "DELETE"] {
            let event = format!(
                "json_object('table','{table}','verb','{action}',\
                'at',strftime('%Y-%m-%dT%H:%M:%fZ','now'))"
            );
            if state.write.is_none() {
                writeln!(&mut triggers,"CREATE TEMP TRIGGER switched_{table}_{action}
                    AFTER {action} ON main.{table} WHEN EXISTS(SELECT 1 FROM zeek_cutover WHERE first_write IS NULL)
                    BEGIN UPDATE zeek_cutover SET first_write={event} WHERE first_write IS NULL; END;")
                    .map_err(|_|changed())?;
            }
            let filter = match (table.as_str(), action) {
                ("zeek_operations", "INSERT" | "UPDATE") => {
                    " AND NEW.status IN ('running','unknown','succeeded')"
                }
                (
                    "zeek_credentials"
                    | "zeek_credential_vault"
                    | "zeek_configuration_pending"
                    | "zeek_model_requests",
                    _,
                ) => "",
                ("zeek_processes", "INSERT") => "",
                _ => continue,
            };
            if state.effect.is_none() {
                writeln!(&mut triggers,"CREATE TEMP TRIGGER effect_{table}_{action}
                    AFTER {action} ON main.{table} WHEN EXISTS(SELECT 1 FROM zeek_cutover WHERE first_effect IS NULL){filter}
                    BEGIN UPDATE zeek_cutover SET first_effect={event} WHERE first_effect IS NULL; END;")
                    .map_err(|_|changed())?;
            }
        }
    }
    db.execute_batch(&triggers)?;
    Ok(())
}
