//! The legacy event log uses SQLite's AUTOINCREMENT sequence as its head.
//! A projection may include new events and retention can remove every old row.
use super::*;
use rusqlite::OpenFlags;

#[derive(Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Window {
    pub head: u64,
    pub floor: u64,
}

pub(super) fn unshared(file: &Path) -> Result<()> {
    for suffix in ["-wal", "-shm", "-journal"] {
        let mut name = file.as_os_str().to_owned();
        name.push(suffix);
        if profile::plain(Path::new(&name), false)? {
            return Err(changed());
        }
    }
    Ok(())
}

// A retained copy must not acquire a WAL or SHM file during verification.
// Callers keep a deny-write handle alive and reject all SQLite side files.
pub(super) fn immutable(path: &Path) -> Result<Connection> {
    unshared(path)?;
    let mut uri = url::Url::from_file_path(path).map_err(|_| changed())?;
    uri.set_query(Some("mode=ro&immutable=1"));
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY
        | OpenFlags::SQLITE_OPEN_URI
        | OpenFlags::SQLITE_OPEN_NOFOLLOW
        | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let db = Connection::open_with_flags(uri.as_str(), flags)?;
    db.execute_batch("PRAGMA query_only=ON; PRAGMA trusted_schema=OFF;")?;
    Ok(db)
}

pub(super) fn window(db: &Connection, epoch: &str) -> Result<Window> {
    // Read only the two public event metadata keys. A retired cursor's
    // signing key is never part of the new service.
    let field = |name: &str| -> Result<Option<String>> {
        Ok(db
            .query_row(
                // The legacy JSON column has numeric affinity. SQLite can
                // store the floor as INTEGER even though the writer sent JSON.
                "SELECT CASE WHEN typeof(value_json)='integer' THEN CAST(value_json AS TEXT)
                    ELSE value_json END FROM zeek_service_meta WHERE key=?",
                [name],
                |row| row.get(0),
            )
            .optional()?)
    };
    let owner = field("event_epoch")?.ok_or_else(changed)?;
    if super::super::parse(&owner)? != epoch {
        return Err(changed());
    }
    let floor = match field("event_retention_floor")? {
        Some(raw) => super::super::parse(&raw)?.as_u64().ok_or_else(changed)?,
        None => 0,
    };
    let mut statement = db.prepare("SELECT seq FROM sqlite_sequence WHERE name='zeek_events'")?;
    let mut rows = statement.query([])?;
    let head: u64 = match rows.next()? {
        Some(row) => row.get(0)?,
        None => 0,
    };
    let visible: u64 = db.query_row(
        "SELECT coalesce(max(sequence),0) FROM zeek_events",
        [],
        |row| row.get(0),
    )?;
    if rows.next()?.is_some() || head < floor || head < visible {
        return Err(changed());
    }
    Ok(Window { head, floor })
}

pub(super) fn capture(copy: &Resource, epoch: &str) -> Result<Window> {
    window(&immutable(&copy.path)?, epoch)
}
