use super::*;
use crate::{Call, conversations, execution::Lease, new_id};
use rusqlite::params;

// Versions 1 and 2 keep the review path frozen at their original admission.
pub(crate) const SELF_CHECK_VERSION: u64 = 3;

pub(crate) fn single_developer(harness: &Value) -> bool {
    harness["mode"] == "sim" && harness["version"] == SELF_CHECK_VERSION
}

/// The host and the final writer use the same frozen selection. This never
/// authorizes a file, process, handoff or a claim of formal verification.
pub fn self_directed(config: &Value) -> bool {
    single_developer(&config["harness"])
        && config["verification_policy"]["strategy"] == "standard"
        && config["workflow"].is_null()
        && config["workflow_parent"].is_null()
        && config["mandate"]["acceptance"].is_null()
        && config["mandate"]["files"].is_null()
}

/// Only a command bound to this execution may supersede the immutable turn
/// selection. Changing a session default or another run cannot affect it.
pub fn current_policy(
    db: &Connection,
    run: &str,
    generation: i64,
    config: &Value,
) -> Result<Value> {
    let command: Option<String> = db
        .prepare_cached(
            "SELECT p.snapshot_json FROM zeek_policy_commands p JOIN zeek_runs r
           ON r.id=p.run_id AND r.generation=p.generation
         JOIN zeek_developments d ON d.id=p.development_id AND d.session_id=r.session_id
         WHERE p.run_id=? AND p.generation=? AND p.development_id=? AND p.execution_epoch=?
           AND json_extract(p.snapshot_json,'$.revision')=p.revision
           AND json_extract(d.snapshot_json,'$.execution_epoch')=p.execution_epoch
         ORDER BY p.revision DESC LIMIT 1",
        )?
        .query_row(
            params![
                run,
                generation,
                config["development_id"].as_str(),
                config["development_epoch"].as_i64()
            ],
            |r| r.get(0),
        )
        .optional()?;
    if let Some(raw) = command {
        let value: Value = serde_json::from_str(&raw)?;
        if value["revision"].as_u64().unwrap_or(0)
            <= config["verification_policy"]["revision"]
                .as_u64()
                .unwrap_or(0)
            || !matches!(value["strategy"].as_str(), Some("standard" | "goal"))
        {
            return Err(conflict());
        }
        return Ok(value);
    }
    Ok(config["verification_policy"].clone())
}

pub fn live_policy(db: &Connection, lease: &Lease) -> Result<Value> {
    current_policy(db, &lease.run_id, lease.generation, &lease.configuration)
}

pub(crate) fn goal_command(
    db: &Connection,
    req: &Call,
    session: &str,
    args: &Value,
) -> Result<Value> {
    let id = field(args, "development_id")?;
    let action = args
        .get("action")
        .and_then(Value::as_str)
        .unwrap_or("status");
    conversations::require_session(db, session, action != "status")?;
    let raw: String = db
        .prepare_cached("SELECT snapshot_json FROM zeek_developments WHERE id=? AND session_id=?")?
        .query_row([id, session], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    let mut dev: Value = serde_json::from_str(&raw)?;
    if dev["id"] != id || dev["session_id"] != session {
        return Err(conflict());
    }
    let active:Option<String>=db.prepare_cached(
        "SELECT r.snapshot_json FROM zeek_development_executions x JOIN zeek_runs r ON r.id=x.run_id
         WHERE x.development_id=? AND x.epoch=? AND r.session_id=?"
    )?.query_row(params![id,dev["execution_epoch"].as_i64(),session],|r|r.get(0)).optional()?;
    let snapshot = active
        .map(|s| serde_json::from_str::<Value>(&s))
        .transpose()?
        .unwrap_or_default();
    let mut effective = "next_safe_boundary";
    if action != "status" {
        let key = field(args, "run_id")?;
        let revision = args["expected_policy_revision"]
            .as_u64()
            .ok_or_else(conflict)?;
        let current = dev["verification_policy"]["revision"].as_u64().unwrap_or(0);
        let generation = args["expected_generation"].as_i64().ok_or_else(conflict)?;
        if key != snapshot["id"]
            || snapshot["generation"] != generation
            || snapshot["development_id"] != id
            || !snapshot["workflow_version_id"].is_null()
            || !snapshot["execution_limit"].is_null()
            || matches!(dev["status"].as_str(), Some("completed" | "cancelled"))
        {
            return Err(conflict());
        }
        if snapshot["status"] == "succeeded"
            && dev["status"] == "paused"
            && dev["active_run_id"].is_null()
        {
            effective = "next_explicit_task";
        } else if snapshot["phases"].as_array().is_some_and(|v| {
            v.iter().any(|phase| {
                phase["phase"] == "response"
                    && (phase["generation"].is_null() || phase["generation"] == generation)
            })
        }) || db
            .prepare_cached("SELECT 1 FROM zeek_run_dispositions WHERE run_id=? AND generation=?")?
            .exists(params![key, generation])?
        {
            return Err(conflict());
        }
        if current != revision {
            return Err(Error::new(
                412,
                "version_conflict",
                "The task policy was updated.",
            ));
        }
        if action == "on" && single_developer(&dev["harness"]) {
            return Err(Error::new(
                409,
                "dependency_conflict",
                "Start a new Standard task to use Goal.",
            )
            .details(json!({"reason":"goal_requires_standard"})));
        }
        let prior = dev["revision"].as_i64().ok_or_else(conflict)?;
        let next = revision.checked_add(1).ok_or_else(conflict)?;
        let strategy = match action {
            "on" => "goal",
            "off" => "standard",
            _ => return Err(conflict()),
        };
        dev["revision"] = json!(prior.checked_add(1).ok_or_else(conflict)?);
        dev["updated_at"] = json!(req.now);
        dev["verification_policy"] = json!({"format":"zeek.verification-policy/1","strategy":strategy,
            "revision":next,"source_id":new_id("command")});
        if db.execute(
            "UPDATE zeek_developments SET revision=revision+1,snapshot_json=?
           WHERE id=? AND revision=? AND session_id=?",
            params![dev.to_string(), id, prior, session],
        )? != 1
        {
            return Err(conflict());
        }
        if effective == "next_safe_boundary" {
            db.execute(
                "INSERT INTO zeek_policy_commands(run_id,generation,development_id,execution_epoch,
               revision,snapshot_json) VALUES(?,?,?,?,?,?)",
                params![
                    key,
                    generation,
                    id,
                    dev["execution_epoch"].as_i64(),
                    next,
                    dev["verification_policy"].to_string()
                ],
            )?;
        }
    }
    let admissions:i64=db.query_row(
        "SELECT (SELECT count(*) FROM zeek_verification_admissions a
                  JOIN zeek_development_executions x ON x.run_id=a.run_id
                  WHERE x.development_id=?1 AND a.action IN ('independent_review','final_read_only_review'))
              + (SELECT coalesce(sum(CASE WHEN lease_epoch>0 THEN lease_epoch
                    WHEN status NOT IN ('cancelled','failed') THEN 1 ELSE 0 END),0) FROM zeek_delegations
                  WHERE development_id=?1 AND json_extract(snapshot_json,'$.contract.purpose')='verification'
                    AND json_extract(snapshot_json,'$.command_check') IS NULL)",
        [id],|r|r.get(0))?;
    let report = if let Some(key) = snapshot["id"].as_str() {
        checkpoint(db, key)?
    } else {
        Value::Null
    };
    let checked = &report["reports"]["acceptance"]["report"];
    let rows = checked["acceptance_items"]
        .as_array()
        .map(Vec::as_slice)
        .unwrap_or_default();
    let total = |status: &str| rows.iter().filter(|v| v["status"] == status).count();
    Ok(
        json!({"development_id":id,"policy":dev["verification_policy"],"admissions_used":admissions,
        "effective_at":effective,"progress":{"status":dev["status"],
        "verification":checked["status"].as_str().unwrap_or("pending"),"total":rows.len(),
        "passed":total("passed"),"blocked":total("blocked")}}),
    )
}
