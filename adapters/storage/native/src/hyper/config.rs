use super::*;

pub(super) fn enabled(db: &Connection) -> Result<bool> {
    Ok(db
        .prepare_cached("SELECT enabled FROM zeek_hyper_config WHERE id=1")?
        .query_row([], |row| row.get(0))?)
}

use zeekagent_models::Binding;
mod original;
pub(super) use original::{COORDINATOR_SETTING, Original};

/// Explicit selections include the resource identity. The prefix cannot be
/// entered as a model reference. Never derive an existing pin from a live name.
const PIN_FORMAT: &str = "zeek.coordinator/1\n";

#[derive(serde::Serialize, serde::Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Explicit {
    model_ref: String,
    provider_id: Option<String>,
}

impl Explicit {
    fn encode(&self) -> Result<String> {
        Ok(format!("{PIN_FORMAT}{}", serde_json::to_string(self)?))
    }

    fn decode(contents: &str) -> Result<Self> {
        let value = zeekagent_domain::strict_json(contents)?;
        if !value.is_object() {
            return Err(Error::unavailable());
        }
        Ok(serde_json::from_value(value)?)
    }

    fn stored(db: &Connection, version: i64, raw: &str) -> Result<Self> {
        if let Some(contents) = raw.strip_prefix(PIN_FORMAT) {
            return Self::decode(contents);
        }
        // Early candidates projected only the display reference. Recover the
        // missing owner only from the matching authenticated import record.
        let mut owner = None;
        let mut seen = false;
        crate::history::retained(db, "zeek_service_meta", |row| {
            if row["key"] != COORDINATOR_SETTING {
                return Ok(());
            }
            if seen {
                return Err(Error::unavailable());
            }
            seen = true;
            if row["version"] == version
                && let Some(pin) = Original::read(&row)?.pin
                && pin.model_ref == raw
            {
                owner = pin.provider_id;
            }
            Ok(())
        })?;
        Ok(Self {
            model_ref: raw.into(),
            provider_id: owner,
        })
    }
}

fn selected(db: &Connection, explicit: Option<&Explicit>) -> Result<Option<(String, Binding)>> {
    if let Some(pin) = explicit {
        let route = providers::load_binding(db, None, &pin.model_ref)?;
        if pin.provider_id.as_ref() != Some(&route.source().id) {
            return Err(Error::new(
                503,
                "dependency_unavailable",
                "Select the coordinator provider again.",
            )
            .details(json!({"reason":"coordinator_binding_changed"})));
        }
        return Ok(Some((pin.model_ref.clone(), route)));
    }
    let defaults = settings::read(db)?;
    let Some(name) = defaults["default_model_ref"].as_str() else {
        return Ok(None);
    };
    Ok(Some((
        name.into(),
        providers::load_binding(db, None, name)?,
    )))
}

pub(crate) fn coordinator(db: &Connection) -> Result<Option<(String, Binding)>> {
    let (version, raw): (i64, Option<String>) = db.query_row(
        "SELECT version,model_ref FROM zeek_hyper_config WHERE id=1",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    let explicit = raw
        .as_deref()
        .map(|name| Explicit::stored(db, version, name))
        .transpose()?;
    selected(db, explicit.as_ref())
}

pub(super) fn capacity(db: &Connection, limits: &Value) -> Result<Value> {
    let service = limits["concurrent_runs"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    let ceiling: i64 = db.query_row(
        "SELECT ceiling FROM zeek_hyper_config WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    let (total, active): (i64, i64) = db
        .prepare_cached(
            "SELECT count(*),count(w.id) FROM zeek_runs r LEFT JOIN zeek_hyper_work_items w
             ON w.run_id=r.id AND w.management_state='managed'
         WHERE r.worker_owner IS NOT NULL AND r.status IN ('running','cancelling')",
        )?
        .query_row([], |r| Ok((r.get(0)?, r.get(1)?)))?;
    let reserved: i64 = db
        .prepare_cached(
            "SELECT count(*) FROM zeek_hyper_work_items w JOIN zeek_runs r ON r.id=w.run_id
         JOIN zeek_hyper_objectives g ON g.id=w.objective_id
         WHERE w.management_state='managed' AND w.state='dispatched' AND r.status='queued'
         AND w.intent='active' AND g.intent='active' AND g.review_required=0
         AND NOT EXISTS(SELECT 1 FROM zeek_hyper_intake WHERE workspace_id=w.workspace_id AND intake='paused')",
        )?
        .query_row([], |r| r.get(0))?;
    Ok(
        json!({"service_limit":service,"managed_limit":ceiling,"foreground_active":total-active,
        "managed_executing":active,"managed_reserved":reserved,
        "available":(service-total).min(ceiling-active).saturating_sub(reserved).max(0)}),
    )
}

pub(crate) fn inspect_state(db: &Connection, req: &Call, limits: &Value) -> Result<Reply> {
    if !db.is_readonly("main")? || req.operation != "getHyperAgent" {
        return Err(denied());
    }
    state(db, req, limits, true)
}

fn state(db: &Connection, req: &Call, limits: &Value, review: bool) -> Result<Reply> {
    let (revision,on,dispatch,max,explicit):(i64,bool,bool,i64,Option<String>)=db.query_row(
        "SELECT version,enabled,dispatch_enabled,ceiling,model_ref FROM zeek_hyper_config WHERE id=1",
        [],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))?;
    let saved = explicit
        .as_deref()
        .map(|s| Explicit::stored(db, revision, s))
        .transpose()?;
    let explicit = saved.as_ref().map(|choice| choice.model_ref.as_str());
    let (effective, status, reason) = if review {
        (None, "unavailable", Some("read_only_review".to_string()))
    } else {
        match selected(db, saved.as_ref()) {
            Ok(None) => (None, "unconfigured", Some("model_not_configured".into())),
            Ok(Some((name, _))) => (Some(name), "ready", None),
            Err(e) => (
                None,
                "unavailable",
                Some(e.details["reason"].as_str().unwrap_or(&e.code).to_owned()),
            ),
        }
    };
    Ok(ok(
        json!({"coordinator_id":"hyperagent","database_epoch":req.epoch,"enabled":on,
        "dispatch_enabled":dispatch && !review,"max_active_work_items":max,"capacity":capacity(db,limits)?,
        "config_revision":revision,"coordinator_model_ref":explicit,"effective_model_ref":effective,
        "model_source":if explicit.is_some(){"explicit"}else{"user_default"},"model_status":status,
        "model_reason":reason,"effective_from":"next_accepted_coordination_job"}),
    )
    .version(revision))
}

fn update(db: &Connection, req: &Call) -> Result<()> {
    let (v,enabled,dispatch,ceiling,model):(i64,bool,bool,i64,Option<String>)=db.query_row(
        "SELECT version,enabled,dispatch_enabled,ceiling,model_ref FROM zeek_hyper_config WHERE id=1",
        [],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))?;
    version(req, v)?;
    let next = match req.body.get("coordinator_model_ref") {
        None => model
            .as_deref()
            .map(|s| Explicit::stored(db, v, s)?.encode())
            .transpose()?,
        Some(Value::Null) => None,
        Some(Value::String(id)) => {
            let binding = providers::load_binding(db, None, id)?;
            Some(
                Explicit {
                    model_ref: id.clone(),
                    provider_id: Some(binding.source().id.clone()),
                }
                .encode()?,
            )
        }
        _ => return Err(invalid("coordinator_model")),
    };
    if enabled && req.body["enabled"] == false {
        execution::fence_coordination(db, req)?;
    }
    let cap = req.body["max_active_work_items"]
        .as_i64()
        .unwrap_or(ceiling);
    db.execute("UPDATE zeek_hyper_config SET enabled=?,dispatch_enabled=?,ceiling=?,model_ref=?,version=version+1 WHERE id=1",
        params![req.body["enabled"].as_bool().unwrap_or(enabled),req.body["dispatch_enabled"].as_bool().unwrap_or(dispatch),
            cap,next])?;
    event(
        db,
        req,
        "hyper.dispatch.changed",
        json!({"config_revision":v+1}),
    )
}

fn intake(db: &Connection, req: &Call) -> Result<Reply> {
    let id = path(req, "workspace_id")?;
    if !db
        .prepare_cached("SELECT 1 FROM zeek_workspaces WHERE id=? AND deleted_at IS NULL")?
        .exists([id])?
    {
        return Err(Error::missing());
    }
    let (mut v, mut name): (i64, String) = db
        .prepare_cached("SELECT version,intake FROM zeek_hyper_intake WHERE workspace_id=?")?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .unwrap_or((1, "inherit".into()));
    if req.operation == "updateHyperWorkspacePolicy" {
        version(req, v)?;
        name = field(&req.body, "intake")?.into();
        v += 1;
        db.execute(
            "INSERT INTO zeek_hyper_intake VALUES(?,?,?) ON CONFLICT(workspace_id) DO UPDATE
            SET version=excluded.version,intake=excluded.intake",
            params![id, v, name],
        )?;
        event(
            db,
            req,
            "hyper.dispatch.changed",
            json!({"workspace_id":id,"version":v}),
        )?;
    }
    Ok(
        ok(json!({"workspace_id":id,"database_epoch":req.epoch,"intake":name,"version":v}))
            .version(v),
    )
}
fn preferences(db: &Connection, req: &Call) -> Result<Reply> {
    let raw: String = db.query_row(
        "SELECT preferences FROM zeek_hyper_config WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    let mut doc: Value = serde_json::from_str(&raw)?;
    let mut v = doc["version"].as_i64().ok_or_else(Error::unavailable)?;
    if req.operation == "updateHyperNotificationPreferences" {
        version(req, v)?;
        v += 1;
        doc["version"] = json!(v);
        let previous_visibility = doc["progress_in_conversation"].as_bool();
        for key in ["stage_badge", "progress_in_conversation"] {
            if let Some(flag) = req.body[key].as_bool() {
                doc[key] = json!(flag);
            }
        }
        db.execute(
            "UPDATE zeek_hyper_config SET preferences=? WHERE id=1",
            [doc.to_string()],
        )?;
        event(
            db,
            req,
            "configuration.changed",
            json!({"resource_kind":"hyper_notification_preferences","resource_id":"hyperagent",
                "version":v,"config_digest":crate::conversations::digest(&doc)?,
                "progress_visibility_changed":previous_visibility != doc["progress_in_conversation"].as_bool()}),
        )?;
    }
    doc["database_epoch"] = json!(req.epoch);
    Ok(ok(doc).version(v))
}

pub(super) fn handle(db: &Connection, req: &Call, limits: &Value) -> Result<Reply> {
    match req.operation.as_str() {
        "getHyperAgent" => state(db, req, limits, false),
        "updateHyperAgent" => {
            update(db, req)?;
            state(db, req, limits, false)
        }
        "getHyperWorkspacePolicy" | "updateHyperWorkspacePolicy" => intake(db, req),
        "getHyperNotificationPreferences" | "updateHyperNotificationPreferences" => {
            preferences(db, req)
        }
        _ => Err(Error::missing()),
    }
}
