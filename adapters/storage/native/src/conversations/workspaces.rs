use std::{
    collections::BTreeMap,
    fs, io,
    path::{Path, PathBuf},
};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use unicode_casefold::UnicodeCaseFold;
use unicode_general_category::{GeneralCategory as Class, get_general_category};
use unicode_normalization::UnicodeNormalization;

use super::{
    checked_version, configuration, conflict, current, fields, invalid, nonempty, parameter,
    require_workspace, versioned,
};
use crate::{Call, Error, Reply, Result, new_id};

pub(crate) fn fold(value: &str) -> String {
    value.nfkc().case_fold().collect()
}

fn label(value: &str) -> String {
    fold(value).split_whitespace().collect::<Vec<_>>().join(" ")
}

fn alias_key(alias: &str) -> Result<String> {
    let key = label(alias);
    let reserved = ["workspace_", "ws_", "hitem_"].iter().any(|prefix| {
        key.strip_prefix(prefix)
            .is_some_and(|id| id.len() == 32 && id.bytes().all(|c| c.is_ascii_hexdigit()))
    });
    if reserved
        || alias.chars().count() > 200
        || key.is_empty()
        || key.contains(['/', '\\'])
        || matches!(
            key.as_str(),
            "former" | "latter" | "\u{524d}\u{8005}" | "\u{540e}\u{8005}"
        )
        || key
            .chars()
            .all(|c| get_general_category(c) == Class::DecimalNumber)
        || alias.chars().any(|c| {
            matches!(
                get_general_category(c),
                Class::Control
                    | Class::Format
                    | Class::Surrogate
                    | Class::PrivateUse
                    | Class::Unassigned
            )
        })
    {
        return Err(invalid(
            "Enter a visible workspace alias distinct from a path, ID or choice.",
        ));
    }
    Ok(key)
}

fn aliases(values: Option<&Value>) -> Result<Vec<String>> {
    let Some(raw) = values else {
        return Ok(Vec::new());
    };
    let entries = raw
        .as_array()
        .filter(|a| a.len() <= 32)
        .ok_or_else(|| invalid("Invalid workspace aliases."))?;
    let mut keys = std::collections::BTreeSet::new();
    entries
        .iter()
        .map(|v| {
            let name = v
                .as_str()
                .ok_or_else(|| invalid("A workspace alias must be text."))?
                .trim();
            if !keys.insert(alias_key(name)?) {
                return Err(invalid(
                    "Workspace aliases must be distinct after normalization.",
                ));
            }
            Ok(name.to_owned())
        })
        .collect()
}

fn description(request: Option<&Value>) -> Result<&str> {
    match request {
        None => Ok(""),
        Some(v) => v
            .as_str()
            .map(str::trim)
            .filter(|v| v.chars().count() <= 2048)
            .ok_or_else(|| invalid("Invalid workspace description.")),
    }
}

fn index_aliases(conn: &Connection, owner: &str, aliases: &[String]) -> Result<()> {
    // Preserve the identity of continuously granted labels. Removing then adding
    // a label must allocate a new identity so stale assignments cannot revive.
    let mut stmt =
        conn.prepare("SELECT alias_key,id FROM zeek_workspace_aliases WHERE workspace_id=?")?;
    let mut current = stmt
        .query_map([owner], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
        })?
        .collect::<rusqlite::Result<BTreeMap<_, _>>>()?;
    for value in aliases {
        let key = label(value);
        if current.remove(&key).is_some() {
            continue;
        }
        let conflict_name:Option<String>=conn.query_row(
            "SELECT w.display_name FROM zeek_workspace_aliases a JOIN zeek_workspaces w ON w.id=a.workspace_id
             WHERE a.alias_key=? AND w.id<>? AND w.deleted_at IS NULL AND w.archived_at IS NULL",
            params![key,owner],|r|r.get(0)
        ).optional()?;
        if let Some(name) = conflict_name {
            return Err(
                conflict("Another active workspace already uses this alias.").details(json!({
                    "reason":"workspace_alias_conflict","alias":value,"workspace_name":name
                })),
            );
        }
        conn.execute(
            "INSERT INTO zeek_workspace_aliases(workspace_id,alias_key) VALUES(?,?)",
            params![owner, key],
        )?;
    }
    for id in current.into_values() {
        conn.execute("DELETE FROM zeek_workspace_aliases WHERE id=?", [id])?;
    }
    Ok(())
}

#[cfg(windows)]
pub(crate) fn identity(root: &Path) -> io::Result<Value> {
    let handle = winapi_util::Handle::from_path_any(root)?;
    let meta = handle.as_file().metadata()?;
    if !meta.is_dir() {
        return Err(io::ErrorKind::NotADirectory.into());
    }
    let info = winapi_util::file::information(&handle)?;
    Ok(json!({"device":info.volume_serial_number(),"inode":info.file_index()}))
}

#[cfg(unix)]
pub(crate) fn identity(root: &Path) -> io::Result<Value> {
    use std::os::unix::fs::MetadataExt;
    let meta = root.metadata()?;
    if !meta.is_dir() {
        return Err(io::ErrorKind::NotADirectory.into());
    }
    Ok(json!({"device":meta.dev(),"inode":meta.ino()}))
}

fn accessible(root: &Path) -> io::Result<Value> {
    let id = identity(root)?;
    fs::read_dir(root)?;
    Ok(id)
}

fn directory_status(root: &str, expected: &Value) -> &'static str {
    match accessible(Path::new(root)) {
        Ok(current) if current == *expected => "available",
        Ok(_) => "changed",
        Err(err) => match err.kind() {
            io::ErrorKind::NotFound | io::ErrorKind::NotADirectory => "missing",
            io::ErrorKind::PermissionDenied => "inaccessible",
            _ => "unknown",
        },
    }
}

// Registration is only a hint. Never pass workspace input to an ambient shell
// or inherit GIT_DIR. The capture worker must verify the repository itself.
fn vcs_hint(root: &Path) -> &'static str {
    for parent in root.ancestors() {
        let marker = parent.join(".git");
        let Ok(meta) = marker.symlink_metadata() else {
            continue;
        };
        if meta.is_file()
            || (meta.is_dir() && marker.join("HEAD").is_file() && marker.join("objects").is_dir())
        {
            return "git";
        }
        break;
    }
    "none"
}

fn invalid_root() -> Error {
    invalid("The workspace directory is not accessible.")
}

pub(crate) fn inspect(db: &Connection, root: &str) -> Result<Value> {
    let given = Path::new(root);
    let candidate = match given.strip_prefix("~") {
        Ok(tail) => std::env::home_dir().ok_or_else(invalid_root)?.join(tail),
        Err(_) => PathBuf::from(given),
    };
    // A relative path would silently grant access to the service's own CWD.
    if !candidate.is_absolute() {
        return Err(invalid_root());
    }
    #[cfg(windows)]
    if candidate
        .as_os_str()
        .to_string_lossy()
        .replace('/', "\\")
        .starts_with("\\\\")
    {
        return Err(invalid_root());
    }
    let private = crate::history::cutover::PrivatePaths::load(db)?;
    private.require(&candidate)?;
    let path = candidate.canonicalize().map_err(|_| invalid_root())?;
    private.require(&path)?;
    let name = path.to_str().ok_or_else(invalid_root)?;
    #[cfg(windows)]
    let name = name
        .strip_prefix(r"\\?\")
        .filter(|s| s.as_bytes().get(1) == Some(&b':'))
        .ok_or_else(invalid_root)?;
    let id = accessible(&path).map_err(|_| invalid_root())?;
    Ok(json!({"path":name,"identity":id,"vcs":vcs_hint(&path)}))
}

pub(super) fn probe(conn: &Connection, id: &str, writable: bool) -> Result<Value> {
    require_workspace(conn, id, writable)?;
    let (name,raw,version):(String,String,i64)=conn.query_row(
        "SELECT canonical_root,root_identity,version FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL",
        [id],|r| Ok((r.get(0)?,r.get(1)?,r.get(2)?))
    ).optional()?.ok_or_else(Error::missing)?;
    let expected: Value = serde_json::from_str(&raw)?;
    crate::history::cutover::check_registered_root(conn, Path::new(&name))?;
    let status = directory_status(&name, &expected);
    if writable && status != "available" {
        return Err(conflict(
            "The selected workspace directory is unavailable. Open an accessible folder.",
        )
        .details(json!({"workspace_id":id,"directory_status":status})));
    }
    Ok(
        json!({"workspace_id":id,"workspace_version":version,"root_path":name,"status":status,"identity":expected}),
    )
}

pub(super) fn check_probe(
    conn: &Connection,
    id: &str,
    probe: &Value,
    writable: bool,
) -> Result<()> {
    require_workspace(conn, id, writable)?;
    let (version, path, expected): (i64, String, String) = conn.query_row(
        "SELECT version,canonical_root,root_identity FROM zeek_workspaces WHERE id=?",
        [id],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )?;
    if probe["workspace_id"] != id
        || probe["workspace_version"] != version
        || probe["root_path"] != path
        || probe["identity"] != serde_json::from_str::<Value>(&expected)?
        || (writable && probe["status"] != "available")
    {
        return Err(conflict(
            "The workspace changed while preparing this request. Please retry.",
        ));
    }
    Ok(())
}

pub(super) fn availability(conn: &Connection, req: &Call) -> Result<Value> {
    probe(conn, parameter(req, "workspace_id")?, false)
}

pub(super) fn verified_availability(conn: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "workspace_id")?;
    check_probe(conn, id, &req.prepared, false)?;
    let mut body = req.prepared.clone();
    body.as_object_mut()
        .ok_or_else(Error::unavailable)?
        .remove("identity");
    body["checked_at"] = json!(req.now);
    Ok(Reply::json(200, body))
}

pub(crate) fn create(conn: &Connection, req: &Call) -> Result<Reply> {
    fields(&req.body, &["root_path", "name", "description", "aliases"])?;
    nonempty(&req.body, "root_path")?;
    let root = nonempty(&req.prepared, "path")?;
    crate::history::cutover::check_workspace(conn, Path::new(root))?;
    let display = match req.body.get("name") {
        Some(_) => nonempty(&req.body, "name")?,
        None => Path::new(root)
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or(root),
    };
    let description = description(req.body.get("description"))?;
    let aliases = aliases(req.body.get("aliases"))?;
    let id = new_id("workspace");
    let updated = (!description.is_empty() || !aliases.is_empty()).then_some(&req.now);
    let changed = conn.execute(
        "INSERT INTO zeek_workspaces(id,version,created_at,updated_at,canonical_root,display_name,
         display_name_key,description,aliases,profile_modified_at,vcs_kind,root_identity)
         VALUES(?1,1,?2,?2,?3,?4,?5,?6,?7,?8,?9,?10) ON CONFLICT DO NOTHING",
        params![
            id,
            req.now,
            root,
            display,
            label(display),
            description,
            serde_json::to_string(&aliases)?,
            updated,
            nonempty(&req.prepared, "vcs")?,
            req.prepared["identity"].to_string()
        ],
    )?;
    if changed != 1 {
        return Err(conflict("This workspace is already registered."));
    }
    index_aliases(conn, &id, &aliases)?;
    let resource = current(conn, "workspace", &id)?;
    configuration(conn, req, "workspace", &resource)?;
    Ok(Reply::json(201, resource)
        .version(1)
        .location(format!("/api/v1/workspaces/{id}")))
}

pub(super) fn patch(conn: &Connection, req: &Call) -> Result<Reply> {
    let body = fields(&req.body, &["name", "archived", "description", "aliases"])?;
    let id = parameter(req, "workspace_id")?;
    let before = current(conn, "workspace", id)?;
    let version = checked_version(req, &before)?;
    let name = if body.contains_key("name") {
        nonempty(&req.body, "name")?
    } else {
        nonempty(&before, "name")?
    };
    let description = description(
        body.get("description")
            .or_else(|| before.get("description")),
    )?;
    let aliases = aliases(body.get("aliases").or_else(|| before.get("aliases")))?;
    let archived = body
        .get("archived")
        .unwrap_or(&before["archived"])
        .as_bool()
        .ok_or_else(|| invalid("Invalid archive flag."))?;
    let alias_update = aliases != self::aliases(before.get("aliases"))?;
    let purpose_update = description != before["description"].as_str().unwrap_or_default();
    let archive_update = archived != before["archived"];
    if !archive_update && !alias_update && !purpose_update && before["name"] == name {
        return versioned(before);
    }
    if alias_update || archive_update {
        index_aliases(conn, id, if archived { &[] } else { &aliases })?;
    }
    let changed=conn.execute(
        "UPDATE zeek_workspaces SET version=version+1,updated_at=?1,display_name=?2,display_name_key=?3,
         description=?4,aliases=?5,profile_modified_at=iif(?6,?1,profile_modified_at),
         purpose_revision=purpose_revision+?7,directory_edits=directory_edits+?8,
         archived_at=iif(?9,coalesce(archived_at,?1),NULL)
         WHERE id=?10 AND version=?11 AND deleted_at IS NULL",
        params![req.now,name,label(name),description,serde_json::to_string(&aliases)?,alias_update||purpose_update,
            purpose_update,!archive_update,archived,id,version]
    )?;
    if changed != 1 {
        return Err(conflict("The workspace changed while applying this edit."));
    }
    let resource = current(conn, "workspace", id)?;
    configuration(conn, req, "workspace", &resource)?;
    if archive_update {
        crate::hyper::source_changed(conn, req, true, id)?;
    }
    versioned(resource)
}

pub(super) fn reassociate(db: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "workspace_id")?;
    let old = current(db, "workspace", id)?;
    let version = checked_version(req, &old)?;
    let owners = super::retirement::members(db, id)?;
    super::retirement::location_idle(db, id)?;
    super::lifecycle::require_idle(db, &owners, Some(id), None)?;

    let root = nonempty(&req.prepared, "path")?;
    crate::history::cutover::check_workspace(db, Path::new(root))?;
    let identity = &req.prepared["identity"];
    if directory_status(root, identity) != "available" {
        return Err(conflict(
            "The selected directory changed before registration.",
        ));
    }
    let vc = nonempty(&req.prepared, "vcs")?;
    let previous: String = db.query_row(
        "SELECT root_identity FROM zeek_workspaces WHERE id=?",
        [id],
        |r| r.get(0),
    )?;
    let prior: Value = serde_json::from_str(&previous)?;
    let changed = identity != &prior || old["root_path"] != root;
    if changed && db.prepare_cached(
        "SELECT 1 FROM zeek_workspaces WHERE id<>?1 AND deleted_at IS NULL AND (canonical_root=?2 COLLATE NOCASE
           OR (json_extract(root_identity,'$.device') IS json_extract(?3,'$.device')
            AND json_extract(root_identity,'$.inode') IS json_extract(?3,'$.inode')))"
    )?.exists(params![id,root,identity.to_string()])?{
        return Err(conflict("The selected directory already belongs to another workspace."));
    }
    if db.execute(
        "UPDATE zeek_workspaces SET canonical_root=?1,root_identity=?2,vcs_kind=?3,updated_at=?4,
           location_epoch=location_epoch+?5,version=version+1,configuration_version=configuration_version+(1-?5),
           profile_modified_at=iif(?5 AND (aliases<>'[]' OR description<>''),?4,profile_modified_at),
           aliases=iif(?5,'[]',aliases),description=iif(?5,'',description)
         WHERE id=?6 AND version=?7 AND deleted_at IS NULL",
        params![root,identity.to_string(),vc,req.now,changed,id,version]
    )?!=1{return Err(conflict("The workspace changed before reassociation."));}
    if changed {
        index_aliases(db, id, &[])?;
        super::retirement::revoke(db, req, &owners, Some(id))?;
        crate::configuration::relocate_workspace(db, req, id, &prior)?;
    }
    let records=db.prepare_cached(
        "SELECT id,working_copy_id FROM zeek_sessions WHERE workspace_id=? AND deleted_at IS NULL ORDER BY id"
    )?.query_map([id],|r|Ok((r.get::<_,String>(0)?,r.get::<_,Option<String>>(1)?)))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (session, copy) in records {
        if let Some(copy) = copy {
            relocate_copy(db, req, id, &session, &copy, identity != &prior)?;
        }
        db.execute(
            "UPDATE zeek_sessions SET version=version+1,permission_revision=permission_revision+?,updated_at=?
                WHERE id=? AND deleted_at IS NULL",params![changed,req.now,session]
        )?;
        configuration(db, req, "session", &current(db, "session", &session)?)?;
    }
    db.execute(
        "UPDATE zeek_catalog_safety SET invalidation=invalidation+1",
        [],
    )?;
    let resource = current(db, "workspace", id)?;
    configuration(db, req, "workspace", &resource)?;
    versioned(resource)
}

fn relocate_copy(
    db: &Connection,
    req: &Call,
    workspace: &str,
    session: &str,
    id: &str,
    different: bool,
) -> Result<()> {
    let (raw,version):(String,i64)=db.prepare_cached(
        "SELECT snapshot_json,version FROM zeek_working_copies WHERE id=? AND session_id=? AND workspace_id=?
           AND capture_job_id IS NULL"
    )?.query_row([id,session,workspace],|r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(Error::unavailable)?;
    let mut copy: Value = serde_json::from_str(&raw)?;
    copy["version"] = json!(version.checked_add(1).ok_or_else(Error::unavailable)?);
    copy["updated_at"] = json!(req.now);
    copy["root_path"] = req.prepared["path"].clone();
    copy["kind"] = json!(if req.prepared["vcs"] == "git" {
        "worktree"
    } else {
        "snapshot"
    });
    if different || copy["status"] != "ready" {
        let job = crate::execution::enqueue_job(
            db,
            req,
            "working_copy",
            json!({
                "workspace_id":workspace,"session_id":session,"working_copy_id":id
            }),
            "restart",
            None,
        )?;
        if different {
            // A snapshot bound to another physical directory remains historical.
            let base = json!(new_id("snapshot"));
            copy["base_snapshot_id"] = base.clone();
            copy["initial_snapshot_id"] = base;
            copy["captured_at"] = Value::Null;
            copy["base_head"] = Value::Null;
        }
        copy["job_id"] = job["job_id"].clone();
        copy["status"] = json!("preparing");
        copy["diagnostics"] = json!([]);
    }
    if db.execute("UPDATE zeek_working_copies SET updated_at=?,version=version+1,status=?,job_id=?,snapshot_json=?
             WHERE id=? AND version=?",params![req.now,nonempty(&copy,"status")?,nonempty(&copy,"job_id")?,
                 copy.to_string(),id,version])?!=1{return Err(conflict("The working copy changed."));}
    Ok(())
}
