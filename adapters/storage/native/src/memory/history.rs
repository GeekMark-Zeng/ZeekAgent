//! Offline-only projection. The locator and stored fact must agree on the
//! same namespace, identity and version. Never consult an old search index.
use super::*;
use crate::history::retained;
use base64::{Engine as _, engine::general_purpose::STANDARD};
use std::collections::BTreeMap;
use zeekagent_domain::strict_json;
#[cfg(test)]
mod tests;

fn binary(raw: &Value) -> Result<Value> {
    if let Some(text) = raw.as_str() {
        return strict_json(text).map_err(|_| conflict());
    }
    let obj = raw
        .as_object()
        .filter(|obj| obj.len() == 1)
        .ok_or_else(conflict)?;
    let encoded = obj
        .get("$bytes")
        .and_then(Value::as_str)
        .ok_or_else(conflict)?;
    let data = STANDARD.decode(encoded).map_err(|_| conflict())?;
    strict_json(std::str::from_utf8(&data).map_err(|_| conflict())?).map_err(|_| conflict())
}

fn account(db: &Connection) -> Result<Option<String>> {
    let mut original = None;
    retained(db, "zeek_service_meta", |row| {
        if row["key"] != "user_id" {
            return Ok(());
        }
        let id = binary(&row["value_json"])?;
        let id = id
            .as_str()
            .filter(|s| !s.is_empty() && !s.contains('.'))
            .ok_or_else(conflict)?;
        if original.replace(id.to_owned()).is_some() {
            return Err(conflict());
        }
        db.execute("UPDATE zeek_memory_owner SET user_id=? WHERE id=1", [id])?;
        Ok(())
    })?;
    Ok(original)
}

fn namespace(db: &Connection, row: &Value, user: Option<&str>) -> Result<(Scope, String)> {
    let scope = field(row, "scope")?;
    let owner = field(row, "scope_id")?;
    if owner.contains('.') || owner.chars().any(char::is_control) {
        return Err(conflict());
    }
    let path = match scope {
        "coordination" if Some(owner) == user => format!("users.{owner}.coordination"),
        "user" if Some(owner) == user => format!("users.{owner}.memories"),
        "workspace"
            if db
                .prepare_cached("SELECT 1 FROM zeek_workspaces WHERE id=?")?
                .exists([owner])? =>
        {
            format!("projects.{owner}.memories")
        }
        _ => return Err(conflict()),
    };
    Ok((
        Scope {
            kind: scope.into(),
            id: owner.into(),
        },
        path,
    ))
}

pub(crate) fn import_history(db: &Connection) -> Result<Vec<String>> {
    if db.is_autocommit()
        || !db
            .prepare_cached("SELECT 1 FROM zeek_history_transfer WHERE stage='loading'")?
            .exists([])?
        || db
            .prepare_cached("SELECT 1 FROM zeek_memory_catalog")?
            .exists([])?
    {
        return Err(conflict());
    }
    let user = account(db)?;
    let mut pending = BTreeSet::new();
    let mut blockers = BTreeSet::new();
    retained(db, "zeek_memory_mutations", |row| {
        if row["status"] != "completed" {
            pending.insert(field(&row, "memory_id")?.to_string());
            blockers.insert("memory_mutation_requires_review".to_string());
        }
        Ok(())
    })?;
    retained(db, "zeek_memory_suppressions", |row| {
        let (scope, _) = namespace(db, &row, user.as_deref())?;
        db.execute("INSERT INTO zeek_memory_suppressions(id,scope,scope_id,source_digest,content_fingerprint)
            VALUES(?,?,?,?,?)",params![field(&row,"id")?,scope.kind,scope.id,
            row["source_digest"].as_str(),field(&row,"content_fingerprint")?])?;
        Ok(())
    })?;
    let mut expected = BTreeMap::new();
    retained(db, "zeek_memory_catalog", |row| {
        let id = field(&row, "id")?;
        let version = facts::version(&row)?;
        match &row["deleted"] {
            v if *v == 1 || *v == true => return Ok(()),
            v if *v == 0 || *v == false => (),
            _ => return Err(conflict()),
        }
        if pending.contains(id) {
            return Ok(());
        }
        let (scope, prefix) = namespace(db, &row, user.as_deref())?;
        if expected
            .insert(id.to_owned(), (scope, version, prefix))
            .is_some()
        {
            return Err(conflict());
        }
        Ok(())
    })?;
    retained(db, "store", |row| {
        let key = field(&row, "key")?;
        let Some((_, _, prefix)) = expected.get(key) else {
            return Ok(());
        };
        if row["prefix"] != *prefix {
            return Ok(());
        }
        let (scope, v, _) = expected.remove(key).ok_or_else(conflict)?;
        let mut body = binary(&row["value"])?;
        if body["id"] != key
            || body["version"] != v
            || body["scope_id"] != scope.id
            || body["scope"] != scope.label()
            || body.get("never_forget").is_some()
        {
            return Err(conflict());
        }
        let retained = body
            .as_object_mut()
            .ok_or_else(conflict)?
            .remove("retain_forever")
            .unwrap_or(json!(false));
        if !retained.is_boolean() {
            return Err(conflict());
        }
        body["never_forget"] = retained;
        if scope.kind == "coordination" {
            // A restored profile is a new policy epoch. Keep history inspectable
            // but never grant an old model route permission to recall it.
            body["source_available"] = json!(false);
            let basis = &body["basis"];
            if basis["objective_id"].is_null() || basis["input_id"].is_null() {
                return Err(conflict());
            }
        }
        facts::store(db, &scope, &body, false, true)?;
        if scope.kind == "coordination" {
            let basis = &body["basis"];
            db.execute("INSERT INTO zeek_memory_origins(memory_id,epoch,input_id,objective_id,input_revision,
                input_digest,content_digest,model_ref,fingerprint,proposed) VALUES(?1,'restored',?2,?3,?4,?5,?6,NULL,NULL,?7)",
                params![key,field(basis,"input_id")?,field(basis,"objective_id")?,facts::version(
                    &json!({"version":basis["input_revision"]}))?,field(basis,"input_digest")?,digest(&body["content"])?,
                    basis["strength"]=="inferred_experience"])?;
        }
        Ok(())
    })?;
    if !expected.is_empty() {
        blockers.insert("missing_authoritative_memory".to_owned());
    }
    Ok(blockers.into_iter().collect())
}
