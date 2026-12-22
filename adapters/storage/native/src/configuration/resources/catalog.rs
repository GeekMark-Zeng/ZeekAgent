use super::*;
use crate::{emit, seal, unseal};
use rusqlite::{OptionalExtension, params};

#[derive(Clone, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Entry {
    pub kind: String,
    pub owner: String,
    pub layer: String,
    pub name: String,
    pub relative_path: Option<String>,
    pub enabled: Option<bool>,
    pub deleted: bool,
    pub blocked: bool,
    pub value: Value,
}

pub(super) type Entries = BTreeMap<String, Entry>;

pub(super) fn rank(layer: &str) -> u8 {
    match layer {
        "builtin" | "plugin" => 1,
        "user_common" => 2,
        "user_zeek" => 3,
        "workspace_common" => 4,
        "workspace_zeek" => 5,
        _ => 0,
    }
}

pub(super) fn owner(db: &Connection, kind: &str, id: &str) -> Result<Option<String>> {
    let key: String = db
        .query_row(
            "SELECT owner FROM zeek_config_resources WHERE kind=? AND id=? AND deleted=0",
            params![kind, id],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    Ok((!key.is_empty()).then_some(key))
}

pub(super) fn load(db: &Connection, kind: &str, workspace: Option<&str>) -> Result<Entries> {
    super::super::unlocked(db, "")?;
    if let Some(owner) = workspace {
        super::super::unlocked(db, owner)?;
        if !db
            .prepare_cached("SELECT 1 FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL")?
            .exists([owner])?
        {
            return Err(Error::missing());
        }
    }
    let mut query=db.prepare_cached(
        "SELECT id,owner,layer,name,relative_path,enabled_override,deleted,blocked,snapshot_json,version
         FROM zeek_config_resources WHERE kind=? AND owner IN ('',?)"
    )?;
    entries(kind, query.query(params![kind, workspace])?)
}

/// A provider change can affect several workspaces. Capture the user
/// declarations once per batch, even if every project has a local alias.
pub(super) fn agent_sources(db: &Connection, workspaces: &[String]) -> Result<Entries> {
    super::super::unlocked(db, "")?;
    for owner in workspaces {
        super::super::unlocked(db, owner)?;
    }
    let mut query = db.prepare_cached(
        "SELECT id,owner,layer,name,relative_path,enabled_override,deleted,blocked,snapshot_json,version
         FROM zeek_config_resources WHERE kind='agent'
           AND (owner='' OR owner IN (SELECT value FROM json_each(?)))",
    )?;
    entries("agent", query.query([serde_json::to_string(workspaces)?])?)
}

fn entries(kind: &str, mut rows: rusqlite::Rows<'_>) -> Result<Entries> {
    let mut entries = Entries::new();
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let value: Value = serde_json::from_str(&row.get::<_, String>(8)?)?;
        let source = Entry {
            kind: kind.to_owned(),
            owner: row.get(1)?,
            layer: row.get(2)?,
            name: row.get(3)?,
            relative_path: row.get(4)?,
            enabled: row.get(5)?,
            deleted: row.get(6)?,
            blocked: row.get(7)?,
            value,
        };
        if source.id() != id
            || source.version() != row.get::<_, i64>(9)?
            || source.value["source"]["scope"] != source.layer
            || source.value["source"]["scope_id"]
                .as_str()
                .unwrap_or_default()
                != source.owner
            || rank(&source.layer) == 0
        {
            return Err(conflict());
        }
        entries.insert(id, source);
    }
    Ok(entries)
}

impl Entry {
    pub fn id(&self) -> &str {
        self.value["id"].as_str().unwrap_or_default()
    }
    pub fn version(&self) -> i64 {
        self.value["version"].as_i64().unwrap_or(0)
    }
    pub fn digest(&self) -> &str {
        self.value["source"]["digest"].as_str().unwrap_or_default()
    }
    pub fn exists(&self) -> bool {
        !self.deleted && !self.blocked
    }

    pub fn active(&self) -> bool {
        self.exists()
            && self.enabled != Some(false)
            && !self.value["diagnostics"]
                .as_array()
                .is_some_and(|items| items.iter().any(|v| v["severity"] == "error"))
    }

    pub fn prepare(&mut self, prior: Option<&Self>, now: &str) -> Result<bool> {
        let version = prior.map_or(0, Self::version);
        self.value["version"] = json!(version);
        self.value["created_at"] =
            prior.map_or_else(|| json!(now), |s| s.value["created_at"].clone());
        self.value["updated_at"] =
            prior.map_or_else(|| json!(now), |s| s.value["updated_at"].clone());
        if let Some(prior) = prior {
            if prior.kind != self.kind
                || prior.owner != self.owner
                || self.kind != "mcp" && prior.name != self.name
                || prior.layer != self.layer
            {
                return Err(conflict());
            }
            if self.enabled.is_none() {
                self.enabled = prior.enabled;
            }
        }
        self.value["enabled"] = json!(self.active());
        if prior.is_some_and(|row| {
            self.value == row.value
                && self.enabled == row.enabled
                && self.deleted == row.deleted
                && self.blocked == row.blocked
                && self.relative_path == row.relative_path
        }) {
            return Ok(false);
        }
        self.value["version"] = json!(version.checked_add(1).ok_or_else(conflict)?);
        self.value["updated_at"] = json!(now);
        Ok(true)
    }

    pub fn publish(&self, db: &Connection, req: &Call) -> Result<()> {
        if self.kind=="skill"&&self.layer==managed((!self.owner.is_empty()).then_some(&self.owner))&&
            db.prepare_cached("SELECT 1 FROM zeek_installation_publications WHERE owner=? AND target||'/SKILL.md'=?")?
                .exists(params![self.owner,self.relative_path])?{return Err(conflict())}
        let current: i64 = db
            .query_row(
                "SELECT version FROM zeek_config_resources WHERE id=?",
                [self.id()],
                |r| r.get(0),
            )
            .optional()?
            .unwrap_or_default();
        if current.checked_add(1) != Some(self.version()) || self.id().is_empty() {
            return Err(conflict());
        }
        if self.kind == "mcp" && current > 0 {
            mcp::server_changed(db, req, self)?;
        }
        let body = self.value.to_string();
        db.execute(
            "INSERT INTO zeek_config_resources(id,kind,owner,layer,name,relative_path,enabled_override,
             deleted,blocked,version,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)
             ON CONFLICT(id) DO UPDATE SET relative_path=excluded.relative_path,name=excluded.name,
             enabled_override=excluded.enabled_override,deleted=excluded.deleted,blocked=excluded.blocked,
             version=excluded.version,snapshot_json=excluded.snapshot_json",
            params![self.id(),self.kind,self.owner,self.layer,self.name,self.relative_path,self.enabled,
                self.deleted,self.blocked,self.version(),body]
        )?;
        db.execute("INSERT INTO zeek_resource_versions(id,version,deleted,blocked,snapshot_json) VALUES(?,?,?,?,?)",
            params![self.id(),self.version(),self.deleted,self.blocked,body])?;
        if req.operation == "initBuiltinResources" {
            return Ok(());
        }
        emit(
            db,
            req,
            "configuration.changed",
            json!({"resource_kind":self.kind,"resource_id":self.id(),
            "version":self.version(),"config_digest":digest(&self.value)?}),
            json!({}),
        )?;
        Ok(())
    }
}

pub(super) fn effective<'a>(rows: impl Iterator<Item = &'a Entry>) -> Vec<Value> {
    let mut groups = BTreeMap::<&str, Vec<_>>::new();
    for row in rows.filter(|r| !r.deleted) {
        let key = if row.layer == "plugin" {
            row.value["source"]["qualified_name"]
                .as_str()
                .unwrap_or_default()
        } else {
            &row.name
        };
        groups.entry(key).or_default().push(row);
    }
    let mut values = vec![];
    for mut rows in groups.into_values() {
        rows.sort_by_key(|r| rank(&r.layer));
        let Some(best) = rows.pop() else { continue };
        if best.blocked {
            continue;
        }
        let mut value = best.value.clone();
        if best.kind == "skill" {
            let blocked = rows
                .iter()
                .filter(|r| r.blocked)
                .map(|r| rank(&r.layer))
                .max()
                .unwrap_or(0);
            value["overridden_sources"] = Value::Array(
                rows.into_iter()
                    .filter(|r| rank(&r.layer) > blocked)
                    .map(|r| r.value["source"].clone())
                    .collect(),
            );
        }
        values.push(value);
    }
    if values
        .first()
        .is_some_and(|s| s.get("resource_paths").is_some())
    {
        values.sort_by(|l, r| {
            l["source"]["qualified_name"]
                .as_str()
                .cmp(&r["source"]["qualified_name"].as_str())
        });
    }
    values
}

pub(super) fn page(
    db: &Connection,
    req: &Call,
    kind: &str,
    workspace: Option<&str>,
) -> Result<Reply> {
    let scope = json!({"operation":req.operation,"owner":workspace}).to_string();
    let current = current(db)?;
    window(db, req, &scope, current, |cut| {
        snapshot(db, kind, workspace, current, cut)
    })
}

pub(super) fn current(db: &Connection) -> Result<i64> {
    let current: i64 = db.query_row(
        "SELECT ifnull(max(ordinal),0) FROM zeek_resource_versions",
        [],
        |r| r.get(0),
    )?;
    Ok(current)
}

pub(super) fn snapshot(
    db: &Connection,
    kind: &str,
    workspace: Option<&str>,
    current: i64,
    cut: i64,
) -> Result<Vec<Value>> {
    let mut entries = load(db, kind, workspace)?;
    if cut != current {
        let mut old = db.prepare_cached(
            "SELECT snapshot_json,deleted,blocked FROM zeek_resource_versions
             WHERE id=? AND ordinal<=? ORDER BY ordinal DESC LIMIT 1",
        )?;
        let mut frozen = Entries::new();
        for (id, mut row) in entries {
            let prior: Option<(String, bool, bool)> = old
                .query_row(params![id, cut], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
                .optional()?;
            if let Some((raw, deleted, blocked)) = prior {
                row.value = serde_json::from_str(&raw)?;
                if kind == "mcp" {
                    row.name = field(&row.value, "name")?.to_owned();
                }
                row.deleted = deleted;
                row.blocked = blocked;
                frozen.insert(id, row);
            }
        }
        entries = frozen;
    }
    Ok(effective(entries.values()))
}

pub(super) fn window(
    db: &Connection,
    req: &Call,
    scope: &str,
    current: i64,
    load: impl FnOnce(i64) -> Result<Vec<Value>>,
) -> Result<Reply> {
    let cursor = req
        .query
        .get("cursor")
        .map(|s| unseal(db, scope, s))
        .transpose()?;
    let pin = req
        .query
        .get("snapshot_cursor")
        .map(|s| unseal(db, scope, s))
        .transpose()?;
    if cursor.as_ref().is_some_and(|v| !v["offset"].is_u64())
        || pin.as_ref().is_some_and(|v| v.get("offset").is_some())
        || matches!((&cursor,&pin),(Some(a),Some(b)) if a["cut"]!=b["cut"])
    {
        return Err(Error::invalid(
            "The cursor and resource snapshot do not match.",
        ));
    }
    let cut = cursor
        .as_ref()
        .or(pin.as_ref())
        .map(|v| {
            v["cut"]
                .as_i64()
                .filter(|n| *n >= 0 && *n <= current)
                .ok_or_else(Error::missing)
        })
        .transpose()?
        .unwrap_or(current);
    let offset = cursor
        .as_ref()
        .and_then(|v| v["offset"].as_u64())
        .unwrap_or(0) as usize;
    let results = load(cut)?;
    let limit = req
        .query
        .get("limit")
        .map(|s| {
            s.parse::<usize>()
                .ok()
                .filter(|n| (1..=200).contains(n))
                .ok_or_else(|| invalid("Invalid page limit."))
        })
        .transpose()?
        .unwrap_or(50);
    if offset > results.len() {
        return Err(Error::new(
            410,
            "snapshot_expired",
            "The resource snapshot expired.",
        ));
    }
    let end = results.len().min(offset.saturating_add(limit));
    let next = (end < results.len())
        .then(|| seal(db, scope, &json!({"cut":cut,"offset":end})))
        .transpose()?;
    let snapshot = seal(db, scope, &json!({"cut":cut}))?;
    Ok(Reply::json(
        200,
        json!({"items":&results[offset..end],"snapshot_cursor":snapshot,"next_cursor":next}),
    ))
}
