//! Fold one unique attempt at a time. Missing provider counts and costs
//! remain unknown; cached and reasoning tokens are subsets, not extra use.
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{conflict, field, runs::Run};
use crate::{Call, Error, Result, emit, new_id};

pub(super) const COUNTS: [&str; 6] = [
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cache_read_tokens",
    "cache_creation_tokens",
    "reasoning_tokens",
];

pub(super) fn empty() -> Value {
    json!({"input_tokens":null,"output_tokens":null,"total_tokens":null,"cost_amount":null,"currency":null,
           "estimated":false,"source":"unavailable"})
}

fn invalid() -> Error {
    Error::new(422, "invalid_request", "The usage record is inconsistent.")
}

pub(super) fn measured(raw: Option<&Value>) -> Result<Value> {
    let Some(source) = raw else {
        return Ok(empty());
    };
    if !source["estimated"].is_boolean()
        || !matches!(
            source["source"].as_str(),
            Some("provider" | "unavailable" | "local_estimate")
        )
    {
        return Err(invalid());
    }
    let mut record = empty();
    for key in COUNTS {
        if !source[key].is_null() {
            let n = source[key].as_u64().ok_or_else(invalid)?;
            record[key] = json!(n);
        }
    }
    for (part, total) in [
        ("cache_read_tokens", "input_tokens"),
        ("cache_creation_tokens", "input_tokens"),
        ("reasoning_tokens", "output_tokens"),
    ] {
        if let (Some(p), Some(n)) = (record[part].as_u64(), record[total].as_u64())
            && p > n
        {
            return Err(invalid());
        }
    }
    if !source["cost_amount"].is_null() && !source["cost_amount"].as_f64().is_some_and(|n| n >= 0.)
        || !source["currency"].is_null() && !source["currency"].is_string()
    {
        return Err(invalid());
    }
    for key in ["estimated", "source", "cost_amount", "currency"] {
        record[key] = source[key].clone();
    }
    Ok(record)
}

fn aggregate(previous: Option<&Value>, usage: &Value) -> Result<Value> {
    let Some(prior) = previous else {
        let mut first = usage.clone();
        if usage["cost_amount"].is_null() || usage["currency"].is_null() {
            first["cost_amount"] = Value::Null;
            first["currency"] = Value::Null;
        }
        return Ok(first);
    };
    let mut result = empty();
    for key in COUNTS {
        if let (Some(a), Some(b)) = (prior[key].as_u64(), usage[key].as_u64()) {
            result[key] = json!(a.checked_add(b).ok_or_else(invalid)?);
        }
    }
    if let (Some(a), Some(b)) = (prior["cost_amount"].as_f64(), usage["cost_amount"].as_f64())
        && !usage["currency"].is_null()
        && prior["currency"] == usage["currency"]
    {
        if !(a + b).is_finite() {
            return Err(invalid());
        }
        result["cost_amount"] = json!(a + b);
        result["currency"] = usage["currency"].clone();
    }
    result["estimated"] = json!(prior["estimated"] == true || usage["estimated"] == true);
    let sources = [prior["source"].as_str(), usage["source"].as_str()];
    result["source"] = json!(if sources.contains(&Some("unavailable")) {
        "unavailable"
    } else if sources.contains(&Some("local_estimate")) {
        "local_estimate"
    } else {
        "provider"
    });
    Ok(result)
}

pub(super) fn record(
    db: &Connection,
    req: &Call,
    run: &mut Run,
    invocation: &Value,
    attempt: &Value,
    actual: Value,
) -> Result<()> {
    let target = field(invocation, "id")?;
    let attempt_id = field(attempt, "id")?;
    let prior: (bool, bool) = db.query_row(
        "SELECT EXISTS(SELECT 1 FROM zeek_usage_records WHERE run_id=?1),
                EXISTS(SELECT 1 FROM zeek_usage_records WHERE run_id=?1 AND invocation_id=?2)",
        [&run.id, target],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    let cumulative = aggregate(prior.0.then_some(&run.snapshot["usage"]), &actual)?;
    let own = aggregate(prior.1.then_some(&invocation["usage"]), &actual)?;
    let id = new_id("usage");
    db.execute(
        "INSERT INTO zeek_usage_records(id,attempt_id,run_id,invocation_id,model_ref,usage_json) VALUES(?,?,?,?,?,?)",
        params![id,attempt_id,run.id,target,attempt["model_ref"].as_str(),actual.to_string()]
    )?;
    if db.execute(
        "UPDATE zeek_invocations SET version=version+1,updated_at=?1,snapshot_json=json_set(
            snapshot_json,'$.version',version+1,'$.updated_at',?1,'$.usage',json(?2))
         WHERE id=?3 AND run_id=?4 AND generation=?5 AND version=?6",
        params![
            req.now,
            own.to_string(),
            target,
            run.id,
            run.generation,
            invocation["version"].as_i64()
        ],
    )? != 1
    {
        return Err(conflict(
            "The invocation changed before its usage was recorded.",
        ));
    }
    run.snapshot["usage"] = cumulative;
    run.save(db, req)?;
    let mut scope = run.scope();
    scope["invocation_id"] = json!(target);
    scope["attempt_id"] = json!(attempt_id);
    observe_context(db, req, &scope, &actual)?;
    emit(
        db,
        req,
        "token.usage",
        json!({
            "usage_record_id":id,"usage":actual,"cumulative":false,"model_ref":attempt["model_ref"]
        }),
        scope,
    )?;
    Ok(())
}

// Attach the provider's measurement to the captured input, without
// replacing the original estimate or reviving a cleared context.
fn observe_context(db: &Connection, req: &Call, scope: &Value, usage: &Value) -> Result<()> {
    let attempt = field(scope, "attempt_id")?;
    let actor = field(scope, "invocation_id")?;
    let session = field(scope, "session_id")?;
    let version: Option<i64> = db
        .prepare_cached(
            "UPDATE zeek_sessions SET context_revision=context_revision+1
         WHERE id=?1 AND deleted_at IS NULL AND context_epoch=(
           SELECT context_epoch FROM zeek_contexts
           WHERE session_id=?1 AND invocation_id=?2 AND attempt_id=?3)
         RETURNING context_revision",
        )?
        .query_row([session, actor, attempt], |r| r.get(0))
        .optional()?;
    let Some(version) = version else {
        return Ok(());
    };
    let id: String = db
        .prepare_cached(
            "UPDATE zeek_contexts SET version=?1, snapshot_json=json_set(
            snapshot_json,'$.version',?1,'$.updated_at',?2,'$.usage',json(?3))
         WHERE attempt_id=?4 AND version=json_extract(snapshot_json,'$.version')
           AND id=json_extract(snapshot_json,'$.id') RETURNING id",
        )?
        .query_row(params![version, req.now, usage.to_string(), attempt], |r| {
            r.get(0)
        })?;
    emit(
        db,
        req,
        "context.changed",
        json!({
            "context_id":id, "version":version, "reason":"usage_observed",
            "tokens_after":usage["input_tokens"]
        }),
        scope.clone(),
    )?;
    Ok(())
}
