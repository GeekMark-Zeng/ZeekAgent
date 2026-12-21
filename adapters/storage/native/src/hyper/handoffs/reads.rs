//! A reader gets bytes only after an off-writer hash check and a second
//! verification of the recipient, actor, generation, policy and source.
use super::*;
use base64::{Engine as _, engine::general_purpose::STANDARD};

fn actor(db: &Connection, req: &Call, lease: &Lease, id: &str, name: &str) -> Result<()> {
    execution::validate_lease(db, req, lease)?;
    let selected = execution::get_invocation(db, id)?;
    if selected["run_id"] != lease.run_id
        || selected["generation"] != lease.generation
        || selected["kind"] != "main_agent"
        || selected["status"] != "running"
        || !selected["parent_id"].is_null()
        || !crate::configuration::allowed_tools(db, &lease.configuration)?.contains(name)
        || !available(db, lease)?
    {
        return Err(Error::missing());
    }
    Ok(())
}
pub fn available(db: &Connection, lease: &Lease) -> Result<bool> {
    let Some(input) = lease.configuration["mandate"]["files"]["incoming"].as_array() else {
        return Ok(false);
    };
    if input.is_empty() {
        return Ok(false);
    }
    access::validate_mandate(db, &lease.run, &lease.configuration)?;
    Ok(true)
}

fn listing(db: &Connection, req: &Call, lease: &Lease, id: &str, args: &Value) -> Result<Value> {
    actor(db, req, lease, id, "list_handoffs")?;
    let limit = args
        .get("limit")
        .map(|_| unsigned(args, "limit"))
        .transpose()?
        .unwrap_or(50);
    if !(1..=100).contains(&limit) {
        return Err(invalid("limit"));
    }
    let after = args["after"].as_str();
    let provided = lease.configuration["mandate"]["files"]["incoming"]
        .as_array()
        .ok_or_else(Error::missing)?;
    if after.is_some_and(|item| !provided.iter().any(|row| row["id"] == item)) {
        return Err(invalid("cursor"));
    }
    let mut rows = provided
        .iter()
        .filter(|v| after.is_none_or(|a| v["id"].as_str().is_some_and(|id| id > a)))
        .take(limit as usize + 1)
        .cloned()
        .collect::<Vec<_>>();
    let more = rows.len() > limit as usize;
    rows.truncate(limit as usize);
    Ok(
        json!({"items":rows,"next_cursor":if more{rows.last().and_then(|row|row["id"].as_str())}else{None}}),
    )
}

#[derive(Clone, PartialEq)]
struct Read {
    item: Value,
    permission: u64,
    context: u64,
}
fn select(db: &Connection, req: &Call, lease: &Lease, inv: &str, id: &str) -> Result<Read> {
    actor(db, req, lease, inv, "read_handoff")?;
    let item = access::granted(db, lease, id)?;
    let meta = artifacts::get(db, field(&item, "artifact_id")?)?;
    let source = &item["source"];
    if meta["digest"] != item["digest"]
        || meta["origin"]["run_id"] != source["run_id"]
        || meta["origin"]["operation_id"] != item["operation_id"]
        || meta["origin"]["session_id"] != source["session_id"]
        || meta["byte_length"] != item["byte_length"]
    {
        return Err(Error::missing());
    }
    let (permission, context): (u64, u64) = db
        .prepare_cached(
            "SELECT permission_revision,context_epoch FROM zeek_sessions
        WHERE id=? AND active_run_id=? AND workspace_id=?",
        )?
        .query_row(
            params![lease.session_id, lease.run_id, lease.workspace_id],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )?;
    if lease.configuration["context_epoch"] != context {
        return Err(denied());
    }
    Ok(Read {
        item,
        permission,
        context,
    })
}

struct Page {
    value: Value,
    start: usize,
    end: usize,
}
fn chunk(bytes: &[u8], args: &Value) -> Result<Page> {
    let offset = args
        .get("offset")
        .map(|_| unsigned(args, "offset"))
        .transpose()?
        .unwrap_or(0);
    let count = args
        .get("length")
        .map(|_| unsigned(args, "length"))
        .transpose()?
        .unwrap_or(16384);
    if !(1..=32768).contains(&count) {
        return Err(invalid("handoff_length"));
    }
    let pos = usize::try_from(offset).map_err(|_| invalid("offset"))?;
    let stop = pos
        .checked_add(count as usize)
        .ok_or_else(|| invalid("offset"))?;
    let (mut value, total, start, end) = match args["encoding"].as_str().unwrap_or("utf8") {
        "utf8" => {
            let text = std::str::from_utf8(bytes).map_err(|_| invalid("use_base64"))?;
            let mut chars = text.char_indices();
            let start = chars.nth(pos).map_or(bytes.len(), |x| x.0);
            let end = chars.nth(count as usize - 1).map_or(bytes.len(), |x| x.0);
            (
                json!({"text":&text[start..end]}),
                text.chars().count(),
                start,
                end,
            )
        }
        "base64" => {
            let end = stop.min(bytes.len());
            let range = bytes.get(pos..end).ok_or_else(|| invalid("offset"))?;
            (
                json!({"data":STANDARD.encode(range)}),
                bytes.len(),
                pos,
                end,
            )
        }
        _ => return Err(invalid("encoding")),
    };
    if pos > 0 && pos >= total {
        return Err(invalid("offset"));
    }
    value["total"] = json!(total);
    value["next_offset"] = json!((stop < total).then_some(stop));
    Ok(Page { value, start, end })
}

fn union(previous: Vec<[usize; 2]>, range: [usize; 2], size: usize) -> Result<Vec<[usize; 2]>> {
    let mut values = previous;
    values.push(range);
    values.sort_unstable();
    let mut output: Vec<[usize; 2]> = vec![];
    for [from, to] in values {
        if from > to || to > size {
            return Err(denied());
        }
        if let Some(last) = output.last_mut().filter(|v| v[1] >= from) {
            last[1] = last[1].max(to);
        } else {
            output.push([from, to]);
        }
    }
    if output.len() > 4096 {
        return Err(invalid("too_many_noncontiguous_ranges"));
    }
    Ok(output)
}

fn confirm(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    inv: &str,
    read: Read,
    page: Page,
) -> Result<Value> {
    let id = field(&read.item, "id")?;
    if db.is_autocommit() || select(db, req, lease, inv, id)? != read {
        return Err(Error::missing());
    }
    let old:Option<(String,String,bool)>=db.prepare_cached(
      "SELECT id,ranges,complete FROM zeek_hyper_handoff_reads WHERE grant_id=? AND run_id=? AND generation=?
         AND session_id=? AND turn_id=? AND permission_revision=? AND context_epoch=? AND grant_digest=?"
    )?.query_row(params![id,lease.run_id,lease.generation,lease.session_id,lease.turn_id,
        read.permission,read.context,digest(&read.item)],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
    let size = unsigned(&read.item, "byte_length")? as usize;
    let mut changed = false;
    let receipt = if let Some((receipt, raw, previous)) = old {
        if !previous {
            let ranges = union(serde_json::from_str(&raw)?, [page.start, page.end], size)?;
            let complete = ranges == [[0, size]];
            let update = serde_json::to_string(&ranges)?;
            if raw != update {
                db.execute(
                    "UPDATE zeek_hyper_handoff_reads SET ranges=?,complete=? WHERE id=?",
                    params![update, complete, receipt],
                )?;
                changed = complete;
            }
        }
        receipt
    } else {
        let receipt = new_id("hread");
        let ranges = union(vec![], [page.start, page.end], size)?;
        db.execute("INSERT INTO zeek_hyper_handoff_reads(id,grant_id,session_id,turn_id,run_id,generation,invocation_id,
             permission_revision,context_epoch,grant_digest,ranges,complete,created_at)
             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            params![receipt,id,lease.session_id,lease.turn_id,lease.run_id,lease.generation,inv,read.permission,
                read.context,digest(&read.item),serde_json::to_string(&ranges)?,ranges==[[0,size]],req.now])?;
        changed = true;
        receipt
    };
    if changed {
        let state = if db
            .prepare_cached("SELECT 1 FROM zeek_hyper_handoff_reads WHERE id=? AND complete=1")?
            .exists([&receipt])?
        {
            "read"
        } else {
            "available"
        };
        let edge = field(&read.item, "edge_id")?;
        let target = field(&read.item, "recipient_task_id")?;
        let goal = field(&read.item, "objective_id")?;
        if db.execute(
            "UPDATE zeek_hyper_dependencies SET evidence_json=json_set(evidence_json,
            '$.state',?,'$.receipt_id',?) WHERE id=? AND downstream=? AND objective_id=?
             AND json_extract(evidence_json,'$.handoff.id')=?",
            params![state, receipt, edge, target, goal, id],
        )? != 1
        {
            return Err(denied());
        }
        db.execute(
            "UPDATE zeek_hyper_work_items SET version=version+1 WHERE id=?",
            [target],
        )?;
        event(
            db,
            req,
            "hyper.task.changed",
            json!({"task_id":target,"objective_id":goal}),
        )?;
        objectives::changed(db, req, goal)?;
    }
    let mut output = page.value;
    output["path"] = read.item["path"].clone();
    output["digest"] = read.item["digest"].clone();
    output["receipt_id"] = json!(receipt);
    Ok(output)
}

pub async fn tool(
    store: &Store,
    lease: Arc<Lease>,
    actor: &str,
    name: &str,
    args: Value,
) -> Result<Value> {
    let mut req = Call::new("readHandoff");
    req.epoch = store.epoch().into();
    let actor = actor.to_owned();
    match name {
        "list_handoffs" => {
            return store
                .read(move |db| listing(db, &req, &lease, &actor, &args))
                .await;
        }
        "read_handoff" => {}
        _ => return Err(denied()),
    }
    let id = field(&args, "handoff_id")?.to_owned();
    let inv = actor.clone();
    let owner = lease.clone();
    let issued = store
        .read(move |db| select(db, &req, &owner, &inv, &id))
        .await?;
    let dir = store.directory().to_owned();
    let hash = field(&issued.item, "digest")?.to_owned();
    let length = unsigned(&issued.item, "byte_length")?;
    let page = tokio::task::spawn_blocking(move || {
        let bytes = artifacts::load_blob(&dir, &hash, length, 64 * 1024 * 1024)?;
        chunk(&bytes, &args)
    })
    .await
    .map_err(|_| Error::unavailable())??;
    let mut req = Call::new("confirmHandoff");
    req.epoch = store.epoch().into();
    store
        .write(move |db| confirm(db, &req, &lease, &actor, issued, page))
        .await
}
