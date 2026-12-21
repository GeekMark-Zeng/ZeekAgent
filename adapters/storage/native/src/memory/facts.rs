use super::*;
use conversations::pages::Page;

pub(super) fn version(row: &Value) -> Result<i64> {
    row["version"]
        .as_i64()
        .filter(|v| *v > 0)
        .ok_or_else(conflict)
}

pub(super) fn expected(req: &Call, row: &Value) -> Result<()> {
    if req.version != Some(version(row)?) {
        return Err(stale());
    }
    Ok(())
}

pub(super) fn advance(req: &Call, row: &mut Value) -> Result<()> {
    row["version"] = json!(version(row)?.checked_add(1).ok_or_else(conflict)?);
    row["updated_at"] = json!(req.now);
    Ok(())
}

fn authorized(db: &Connection, scope: &Scope, write: bool) -> Result<()> {
    let expected = if scope.kind == "coordination" {
        Scope::coordination(db)?
    } else {
        Scope::load(
            db,
            Some(&scope.kind),
            (scope.kind == "workspace").then_some(&scope.id),
            None,
            write,
        )?
    };
    if *scope != expected {
        return Err(Error::missing());
    }
    Ok(())
}

pub(super) fn suppressed(db: &Connection, scope: &Scope, row: &Value) -> Result<bool> {
    let hash = fingerprint(field(row, "content")?);
    Ok(db.prepare_cached("SELECT 1 FROM zeek_memory_suppressions WHERE scope=?1 AND scope_id=?2
        AND ((?1<>'coordination' AND content_fingerprint=?3) OR (source_digest IS NOT NULL AND source_digest=?4))")?
        .exists(params![scope.kind,scope.id,hash,row["source_digest"].as_str()])?)
}

pub(super) fn current(
    db: &Connection,
    id: &str,
    coordination: bool,
    write: bool,
) -> Result<(Scope, Value)> {
    let (kind, owner, v, hash, raw): (String, String, i64, String, String) = db
        .query_row(
            "SELECT scope,scope_id,version,fingerprint,snapshot_json FROM zeek_memory_catalog
         WHERE id=? AND deleted=0 AND (scope='coordination')=?",
            params![id, coordination],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?)),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    let scope = Scope { kind, id: owner };
    authorized(db, &scope, write)?;
    let row: Value = serde_json::from_str(&raw)?;
    if row["id"] != id
        || row["scope"] != scope.label()
        || row["scope_id"] != scope.id
        || version(&row)? != v
        || fingerprint(field(&row, "content")?) != hash
    {
        return Err(conflict());
    }
    if suppressed(db, &scope, &row)? {
        return Err(Error::missing());
    }
    Ok((scope, row))
}

pub(super) fn index(db: &Connection, ordinal: i64, body: Option<&str>) -> Result<()> {
    db.execute("DELETE FROM zeek_memory_search WHERE rowid=?", [ordinal])?;
    if let Some(text) = body {
        let terms = tokens(text).join(" ");
        db.execute(
            "INSERT INTO zeek_memory_search(rowid,tokens) VALUES(?,?)",
            params![ordinal, terms],
        )?;
    }
    Ok(())
}

pub(super) fn store(
    db: &Connection,
    scope: &Scope,
    value: &Value,
    delete: bool,
    import: bool,
) -> Result<()> {
    validate_api(scope.schema(), value)?;
    let id = field(value, "id")?;
    let content = field(value, "content")?;
    if value["scope"] != scope.label() || value["scope_id"] != scope.id {
        return Err(denied());
    }
    let hash = fingerprint(content);
    let state = field(value, "status")?;
    let raw = if delete {
        "{}".into()
    } else {
        value.to_string()
    };
    let revision = version(value)?;
    let args = params![
        id,
        scope.kind,
        scope.id,
        revision,
        delete,
        state,
        value["source_digest"].as_str(),
        hash,
        raw
    ];
    let ordinal = if import || revision == 1 {
        db.query_row("INSERT INTO zeek_memory_catalog(id,scope,scope_id,version,deleted,status,source_digest,
            fingerprint,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?) RETURNING ordinal",args,|r|r.get::<_,i64>(0))?
    } else {
        db.query_row("UPDATE zeek_memory_catalog SET version=?4,deleted=?5,status=?6,source_digest=?7,
            fingerprint=?8,snapshot_json=?9 WHERE id=?1 AND scope=?2 AND scope_id=?3 AND version+1=?4 AND deleted=0
            RETURNING ordinal",args,|r|r.get::<_,i64>(0)).optional()?.ok_or_else(stale)?
    };
    index(
        db,
        ordinal,
        (!delete && state == "active").then_some(content),
    )?;
    if delete {
        db.execute(
            "UPDATE zeek_catalog_versions SET body='{}',deleted=1 WHERE kind='memory' AND id=?",
            [id],
        )?;
        db.execute("UPDATE zeek_idempotency SET response_json=json_set(response_json,'$.body',
            json_object('deleted_resource',json('true'))) WHERE json_extract(response_json,'$.body.id')=?",[id])?;
    }
    Ok(())
}

pub(super) enum Intent {
    Manual,
    Automatic,
    Forget,
    Retire,
}

pub(super) fn publish(
    db: &Connection,
    req: &Call,
    scope: &Scope,
    value: &Value,
    intent: Intent,
) -> Result<()> {
    let deleting = matches!(intent, Intent::Forget);
    let hash = fingerprint(field(value, "content")?);
    let record = params![scope.kind, scope.id, hash, value["source_digest"].as_str()];
    if deleting {
        let mut seen = BTreeSet::new();
        let suppress = |source: Option<&str>| -> Result<()> {
            db.execute("INSERT INTO zeek_memory_suppressions(id,scope,scope_id,content_fingerprint,source_digest)
                VALUES(?,?,?,?,?)",params![new_id("suppression"),scope.kind,scope.id,hash,source])?;
            Ok(())
        };
        suppress(value["source_digest"].as_str())?;
        seen.insert(field(value, "id")?);
        for source in value["source_ids"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
        {
            seen.insert(source);
        }
        for source in seen {
            suppress(Some(&digest(&json!({"deleted_source":source}))?))?;
        }
    } else if matches!(intent, Intent::Manual) && scope.kind != "coordination" {
        db.execute(
            "DELETE FROM zeek_memory_suppressions WHERE scope=? AND scope_id=?
            AND (content_fingerprint=? OR source_digest=?)",
            record,
        )?;
    } else if !matches!(intent, Intent::Retire) && suppressed(db, scope, value)? {
        return Err(conflict());
    }
    store(db, scope, value, deleting, false)?;
    let action = if deleting {
        "deleted"
    } else if value["version"] == 1 {
        "created"
    } else {
        "updated"
    };
    let mut payload = json!({"memory_id":value["id"],"version":value["version"],"action":action});
    if scope.kind == "coordination" {
        payload["namespace"] = json!("coordination")
    }
    emit(db, req, "memory.changed", payload, json!({}))?;
    Ok(())
}

pub(super) fn initial(
    req: &Call,
    scope: &Scope,
    body: &Value,
    sources: Value,
    source: String,
) -> Value {
    json!({"id":new_id("memory"),"version":1,"created_at":req.now,"updated_at":req.now,
        "scope":scope.label(),"scope_id":scope.id,"content":body["content"],"category":body["category"],
        "confidence":1.0,"source_ids":sources,"source_digest":source,
        "never_forget":body["never_forget"].as_bool().unwrap_or(false),"status":"active","supersedes":null})
}
fn manual() -> Result<String> {
    digest(&json!({"manual_write":new_id("source")}))
}

pub(super) fn create(db: &Connection, req: &Call) -> Result<Reply> {
    let body = &req.body;
    validate_api("MemoryCreate", body)?;
    let scope = Scope::from_request(db, body, true)?;
    let sources = body["session_id"].as_str().into_iter().collect::<Vec<_>>();
    let value = initial(req, &scope, body, json!(sources), manual()?);
    publish(db, req, &scope, &value, Intent::Manual)?;
    let path = format!("/api/v1/memories/{}", field(&value, "id")?);
    Ok(Reply::json(201, value).version(1).location(path))
}

pub(super) fn get(db: &Connection, req: &Call) -> Result<Reply> {
    let (_, item) = current(
        db,
        req.parameter("memory_id").ok_or_else(Error::missing)?,
        false,
        false,
    )?;
    let revision = version(&item)?;
    Ok(Reply::json(200, item).version(revision))
}

pub(super) fn change(db: &Connection, req: &Call) -> Result<Reply> {
    let id = req.parameter("memory_id").ok_or_else(Error::missing)?;
    let (scope, mut row) = current(db, id, false, true)?;
    expected(req, &row)?;
    advance(req, &mut row)?;
    if req.operation == "deleteMemory" {
        publish(db, req, &scope, &row, Intent::Forget)?;
        return Ok(Reply::empty(204));
    }
    validate_api("MemoryPatch", &req.body)?;
    for (key, value) in req.body.as_object().ok_or_else(conflict)? {
        row[key] = value.clone()
    }
    row["source_digest"] = json!(manual()?);
    publish(db, req, &scope, &row, Intent::Manual)?;
    let v = version(&row)?;
    Ok(Reply::json(200, row).version(v))
}

pub(super) fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let scope = Scope::load(
        db,
        None,
        req.query.get("workspace_id").map(String::as_str),
        None,
        false,
    )?;
    let page = Page::start(db, req, json!([scope.kind, scope.id]))?;
    let mut query=db.prepare_cached("SELECT v.id,v.body FROM zeek_catalog_versions v
        JOIN zeek_memory_catalog m ON m.id=v.id AND m.deleted=0 AND m.scope=v.owner AND m.scope_id=v.relation
        WHERE v.kind='memory' AND v.owner=?1 AND v.relation=?2 AND v.revision<=?3
        AND (v.superseded IS NULL OR v.superseded>?3) AND v.deleted=0 AND v.id>?4
        AND NOT EXISTS(SELECT 1 FROM zeek_memory_suppressions s WHERE s.scope=m.scope AND s.scope_id=m.scope_id
            AND (s.content_fingerprint=m.fingerprint OR s.source_digest=m.source_digest))
        ORDER BY v.id LIMIT ?5")?;
    let mut source = query.query(params![
        scope.kind,
        scope.id,
        page.catalog(),
        page.key,
        page.limit() + 1
    ])?;
    let mut result = vec![];
    let mut next = None;
    while let Some(row) = source.next()? {
        if result.len() == page.limit() {
            return page.finish(db, result, next);
        }
        let key: String = row.get(0)?;
        let item: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        if item["scope"] != scope.label() || item["scope_id"] != scope.id || item["id"] != key {
            return Err(conflict());
        }
        result.push(item);
        next = Some((key.clone(), key));
    }
    page.finish(db, result, None)
}
