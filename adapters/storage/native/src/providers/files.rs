//! Reconcile existing YAML identities into the same immutable catalog used by API writes.
use super::{
    activation,
    catalog::{Provider, identity},
    changed, conflict, field,
};
use crate::{Call, Error, Result};
use rusqlite::{Connection, params};
use serde_json::Value;
use std::{collections::BTreeMap, path::Path};

pub(crate) fn relocate(
    db: &Connection,
    req: &Call,
    owner: &str,
    root: &str,
    epoch: i64,
    changed_identity: bool,
) -> Result<()> {
    let ids = db
        .prepare_cached("SELECT id FROM zeek_providers WHERE workspace_id=? AND deleted=0")?
        .query_map([owner], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    db.execute(
        "UPDATE zeek_providers SET root=?,activation_digest=NULL WHERE workspace_id=?",
        params![root, owner],
    )?;
    for id in ids {
        let prior = Provider::load(db, &id)?;
        prior.write(db, req, true, false)?;
    }
    if changed_identity {
        db.execute(
            "INSERT OR IGNORE INTO zeek_detached_credentials(id,location_epoch)
            SELECT id,? FROM zeek_credentials WHERE workspace_id=? AND revoked_at IS NULL",
            params![epoch, owner],
        )?;
    }
    Ok(())
}

pub(crate) fn synchronize(
    db: &Connection,
    req: &Call,
    root: &Path,
    owner: Option<&str>,
    entries: &Value,
) -> Result<()> {
    let mut declared = BTreeMap::new();
    for entry in entries.as_object().ok_or_else(changed)?.values() {
        let id = identity(owner, entry)?;
        if declared.insert(id, entry).is_some() {
            return Err(conflict("Ambiguous provider identity."));
        }
    }
    let mut select = db.prepare_cached(
        "SELECT id,activation_digest FROM zeek_providers
        WHERE workspace_id IS ? AND deleted=0 ORDER BY id",
    )?;
    let current = select
        .query_map([owner], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?))
        })?
        .collect::<rusqlite::Result<BTreeMap<_, _>>>()?;
    for id in current.keys().filter(|id| !declared.contains_key(*id)) {
        let previous = Provider::load(db, id)?;
        if previous.root != root.to_string_lossy() {
            return Err(changed());
        }
        previous.write(db, req, true, false)?;
    }
    for (id, entry) in declared {
        let mut source = if current.contains_key(&id) {
            let source = Provider::load(db, &id)?;
            if Path::new(&source.root) != root {
                return Err(changed());
            }
            if &source.entry == entry {
                continue;
            }
            source
        } else {
            Provider {
                id: id.clone(),
                entry: Value::Null,
                owner: owner.map(str::to_owned),
                root: root.to_str().ok_or_else(changed)?.to_owned(),
                snapshot: Value::Null,
            }
        };
        // Only an existing grant with the same scope, endpoint, protocol, wrappers and
        // credential may survive an external edit. YAML cannot grant execution by itself.
        let authorized = current.get(&id).and_then(Option::as_ref)
            == Some(&activation(&entry["definition"], owner));
        source.entry = entry.clone();
        source.write(db, req, false, authorized)?;
    }
    Ok(())
}

pub(crate) fn exported(db: &Connection, owner: Option<&str>) -> Result<Value> {
    let mut out = serde_json::Map::new();
    let mut statement=db.prepare_cached(
        "SELECT entry_json FROM zeek_providers WHERE workspace_id IS ? AND deleted=0 ORDER BY source_key"
    )?;
    for row in statement.query_map(params![owner], |r| r.get::<_, String>(0))? {
        let entry: Value = serde_json::from_str(&row?)?;
        let key = field(&entry["definition"], "name")?.to_owned();
        if out.insert(key, entry).is_some() {
            return Err(Error::unavailable());
        }
    }
    Ok(Value::Object(out))
}
