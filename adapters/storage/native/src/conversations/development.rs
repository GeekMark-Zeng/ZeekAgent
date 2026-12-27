//! Development ownership and frozen harness/verification policy are independent
//! of the current session defaults and the next draft's controls.

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{conflict, invalid, nonempty, unavailable};
use crate::{Call, Error, Result, new_id};

pub(super) struct Assignment {
    pub id: String,
    pub epoch: i64,
    pub selected: bool,
    pub harness: Value,
    pub policy: Value,
}

fn choose(conn: &Connection, req: &Call, session: &str) -> Result<Option<Value>> {
    let action = req.body["development_action"].as_str().unwrap_or("auto");
    let requested = req.body["development_id"].as_str();
    if !matches!(action, "auto" | "continue" | "new")
        || (action == "continue" && requested.is_none())
    {
        return Err(invalid("Select the development to continue."));
    }
    if action == "new" && requested.is_some() {
        return Err(conflict(
            "The requested development does not match this conversation.",
        ));
    }
    let mut stmt=conn.prepare_cached(
        "SELECT id FROM zeek_developments WHERE session_id=? AND status NOT IN ('completed','cancelled')
         ORDER BY json_extract(snapshot_json,'$.updated_at') DESC,id DESC",
    )?;
    let open = stmt
        .query_map([session], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    if !open.is_empty()
        && (open.len() != 1 || action == "new" || requested.is_some_and(|v| v != open[0]))
    {
        return Err(conflict(
            "Settle the unfinished development before starting independent work.",
        )
        .details(json!({"development_ids":open})));
    }
    if let Some(id) = requested.or_else(|| open.first().map(String::as_str)) {
        let raw: String = conn
            .query_row(
                "SELECT snapshot_json FROM zeek_developments WHERE id=? AND session_id=?",
                [id, session],
                |r| r.get(0),
            )
            .optional()?
            .ok_or_else(|| {
                conflict("The requested development does not match this conversation.")
            })?;
        let value: Value = serde_json::from_str(&raw)?;
        if value["id"] != id || value["session_id"] != session {
            return Err(conflict("Inconsistent development identity."));
        }
        return Ok(Some(value));
    }
    if action == "auto" && super::routing::visible(conn, session)? {
        // A concurrent completion can change the need for classification
        // after the read preflight. Never invent a decision in the writer.
        return Err(unavailable(
            "The task relationship has not been determined. Retry sending your message.",
        )
        .retryable()
        .details(
            json!({"phase":"task_routing","reason":"routing_changed","turn_submitted":false}),
        ));
    }
    Ok(None)
}

fn policy(req: &Call, previous: Option<&Value>, run: &str) -> Result<Value> {
    let desired = req.body["verification_strategy"].as_str();
    if desired.is_some_and(|v| !matches!(v, "goal" | "standard")) {
        return Err(invalid("Unknown verification strategy."));
    }
    let current = previous.map(|d| &d["verification_policy"]);
    let mut revision = 1;
    let mut source = None;
    if let Some(target) = req
        .body
        .get("verification_policy_target")
        .filter(|v| !v.is_null())
    {
        if desired.is_none()
            || previous.is_none()
            || target["development_id"] != previous.unwrap()["id"]
        {
            return Err(conflict(
                "The Goal selection belongs to another task; refresh and retry.",
            ));
        }
        let actual = current.and_then(|p| p["revision"].as_i64()).unwrap_or(0);
        if target["expected_revision"].as_i64() != Some(actual) {
            return Err(Error::new(412,"version_conflict","The verification policy changed.")
                .details(json!({"expected_revision":target["expected_revision"],"current_revision":actual})));
        }
        revision = actual.checked_add(1).ok_or_else(Error::unavailable)?;
        source = Some(format!("turn:{run}"));
    } else if let Some(policy) = current {
        if desired.is_some_and(|value| policy["strategy"] != value) {
            return Err(conflict(
                "Use a versioned Goal selection to change the existing task's verification policy.",
            )
            .details(json!({"reason":"goal_requires_versioned_control"})));
        }
        return Ok(policy.clone());
    }
    let mut result = json!({
        "format":"zeek.verification-policy/1","strategy":desired.unwrap_or("standard"),"revision":revision
    });
    if let Some(source) = source {
        result["source_id"] = json!(source);
    }
    Ok(result)
}

pub(super) fn route(
    conn: &Connection,
    req: &Call,
    session: &str,
    run: &str,
    configuration: &Value,
    goal: &str,
) -> Result<Assignment> {
    let previous = choose(conn, req, session)?;
    let policy = policy(req, previous.as_ref(), run)?;
    let (mut item, selected) = if let Some(mut old) = previous {
        let changed = old["verification_policy"] != policy;
        let revision = old["revision"]
            .as_i64()
            .and_then(|i| i.checked_add(if changed { 2 } else { 1 }))
            .ok_or_else(Error::unavailable)?;
        let epoch = old["execution_epoch"]
            .as_i64()
            .and_then(|i| i.checked_add(1))
            .ok_or_else(Error::unavailable)?;
        if matches!(old["status"].as_str(), Some("completed" | "cancelled")) {
            old["status"] = json!("open");
            old["baseline_refresh_required"] = json!(true);
        }
        old["revision"] = json!(revision);
        old["execution_epoch"] = json!(epoch);
        old["updated_at"] = json!(req.now);
        old["completed_at"] = Value::Null;
        (old, false)
    } else {
        let harness = &configuration["harness"];
        if !configuration["available_harness_modes"]
            .as_array()
            .is_some_and(|list| list.contains(&harness["mode"]))
        {
            return Err(conflict("The requested execution harness is unavailable.")
                .details(json!({"reason":"sim_unavailable"})));
        }
        (
            json!({
                "id":new_id("development"),"session_id":session,"goal":goal.chars().take(32768).collect::<String>(),
                "acceptance_criteria":[],"status":"open","revision":2,"execution_epoch":1,
                "active_run_id":null,"created_at":req.now,"updated_at":req.now,
                "completed_at":null,"baseline_refresh_required":false,"module_pipeline":null,
                "automatic_repair_limit":null,"automatic_repair_receipts":[],"harness":harness
            }),
            harness["source"] == "draft",
        )
    };
    if !policy.is_null() {
        item["verification_policy"] = policy.clone();
    }
    let id = nonempty(&item, "id")?.to_owned();
    let epoch = item["execution_epoch"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    let harness = if item["harness"].is_null() {
        crate::execution::legacy::original_harness(conn, &id, session)?
    } else {
        item["harness"].clone()
    };
    if crate::verification::single_developer(&harness) && policy["strategy"] == "goal" {
        return Err(conflict("Start a new Standard task to use Goal.")
            .details(json!({"reason":"goal_requires_standard"})));
    }
    if harness["mode"] == "sim"
        && req.body["input"]["mentioned_agents"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
    {
        return Err(
            Error::new(403, "permission_denied", "Sim uses one development agent.")
                .details(json!({"reason":"sim_single_agent"})),
        );
    }
    let stored=conn.execute(
        "INSERT INTO zeek_developments(id,session_id,status,revision,snapshot_json) VALUES(?,?,?,?,?)
         ON CONFLICT(id) DO UPDATE SET status=excluded.status,revision=excluded.revision,
            snapshot_json=excluded.snapshot_json
         WHERE zeek_developments.session_id=excluded.session_id AND zeek_developments.revision<excluded.revision",
        params![id,session,nonempty(&item,"status")?,item["revision"].as_i64(),item.to_string()]
    )?;
    if stored != 1 {
        return Err(conflict("The development changed during admission."));
    }
    conn.execute(
        "INSERT INTO zeek_development_executions(run_id,development_id,epoch,status) VALUES(?,?,?,'queued')",
        params![run,id,epoch]
    )?;
    Ok(Assignment {
        id,
        epoch,
        selected,
        harness,
        policy,
    })
}
