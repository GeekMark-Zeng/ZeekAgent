//! Inspect one suspended legacy owner. This is a reducer over signed data,
//! not a scheduler: a result never authorizes a process, request or file.
use super::*;

pub enum Pending {
    Paused,
    Question {
        id: String,
        proposal: Value,
        answer: Option<Box<AnswerStep>>,
    },
    Approval {
        id: String,
        operation: String,
        proposal: Value,
    },
}

pub struct Recovery {
    pub boundary: Boundary,
    pub actor: Option<String>,
    pub pending: Pending,
    pub completed: Vec<RetainedEffect>,
}

fn paused(db: &Connection, source: &Boundary) -> Result<()> {
    let key = &source.checkpoint;
    let raw:Vec<u8>=db.query_row(
        "SELECT source FROM zeek_history_records WHERE kind='checkpoint' AND owner=? AND namespace='' ORDER BY id DESC LIMIT 1",
        [&key.thread_id],|r|r.get(0)
    ).optional()?.ok_or(Error::Identity)?;
    let Record::Checkpoint {
        key: actual,
        payload,
        ..
    } = stored(db, &raw)?
    else {
        return Err(Error::Identity);
    };
    let values = &payload.value["channel_values"];
    if &actual != key
        || values["config_digest"] != source.config_digest
        || values["run_id"] != source.run_id
        || values["generation"] != source.generation
        || values["execution_finished"] == true
        || values["__pregel_tasks"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
    {
        return Err(Error::Identity);
    }
    let mut stmt=db.prepare("SELECT source FROM zeek_history_records WHERE kind='write' AND owner=? AND namespace='' AND id=?")?;
    let mut rows = stmt.query([&key.thread_id, &key.checkpoint_id])?;
    if let Some(row) = rows.next()? {
        let Record::Write {
            key: actual,
            channel,
            index: -1,
            ..
        } = stored(db, row.get_ref(0)?.as_blob().map_err(|_| Error::Identity)?)?
        else {
            return Err(Error::Blocked);
        };
        if &actual != key || channel != "__error__" || rows.next()?.is_some() {
            return Err(Error::Blocked);
        }
    }
    Ok(())
}

fn approval(
    db: &Connection,
    src: &Boundary,
    snapshot: &Value,
    interrupt: &Value,
    proposal: &Value,
    actor: &str,
) -> Result<Pending> {
    let key = id(interrupt, "approval_id")?;
    let item = fact(db, "approval", &src.run_id, key)?;
    let op_id = id(&item, "operation_id")?;
    let op = fact(db, "operation", &src.run_id, op_id)?;
    if interrupt["kind"] != "approval"
        || exactly_one(&snapshot["pending_approval_ids"])? != key
        || !list(&snapshot["pending_input_ids"])?.is_empty()
        || item["status"] != "pending"
        || op["status"] != "not_started"
        || op["invocation_id"] != actor
        || item["request_version"] != op["version"]
        || item["generation"] != src.generation
        || op["generation"] != src.generation
        || !digest(id(&op, "action_digest")?)
        || !op["job_id"].is_null()
        || !item["job_id"].is_null()
        || ["action_digest", "normalized_action", "target"]
            .iter()
            .any(|k| op[*k] != item[*k])
        || op["normalized_action"]["tool"] != proposal["name"]
    {
        return Err(Error::Blocked);
    }
    let normalized = op["normalized_action"]["arguments"]
        .as_object()
        .ok_or(Error::Blocked)?;
    if proposal["args"]
        .as_object()
        .ok_or(Error::Blocked)?
        .iter()
        .any(|(k, v)| normalized.get(k) != Some(v))
    {
        return Err(Error::Identity);
    }
    Ok(Pending::Approval {
        id: key.into(),
        operation: op_id.into(),
        proposal: proposal.clone(),
    })
}

pub(super) fn inspect(db: &Connection, session: &str, run: &str) -> Result<Recovery> {
    let (source, snapshot, held) = read_run(db, session, run)?;
    if held
        || source.graph_version != "zeek-agent-v2"
        || snapshot["checkpoint_sync"] != "confirmed"
        || !snapshot["workflow_version_id"].is_null()
        || snapshot["awaiting_children"] == true
        || !snapshot["execution_limit"].is_null()
        || !snapshot["pending_hyper_adoption"].is_null()
    {
        return Err(Error::Blocked);
    }
    let has_dispatch = db
        .prepare_cached("SELECT 1 FROM zeek_history_records WHERE kind='continuation' AND owner=?")?
        .exists([run])?;
    if snapshot["status"] == "paused" {
        if has_dispatch
            || !list(&snapshot["pending_approval_ids"])?.is_empty()
            || !list(&snapshot["pending_input_ids"])?.is_empty()
        {
            return Err(Error::Blocked);
        }
        paused(db, &source)?;
        return Ok(Recovery {
            completed: ledger(db, &source, None)?,
            boundary: source,
            actor: None,
            pending: Pending::Paused,
        });
    }
    let root = waiting_node(db, &source.checkpoint.thread_id, "")?;
    let values = &root.channels;
    let actor = id(values, "invocation_id")?;
    let invocation = fact(db, "invocation", run, actor)?;
    let child = waiting_node(
        db,
        &source.checkpoint.thread_id,
        &format!("agent:{}", root.task),
    )?;
    if root.key != source.checkpoint
        || values["run_id"] != run
        || values["generation"] != source.generation
        || values["config_digest"] != source.config_digest
        || values.get("branch:to:agent").is_none()
        || invocation["kind"] != "main_agent"
        || invocation["generation"] != source.generation
        || invocation["status"] != snapshot["status"]
        || !invocation["parent_id"].is_null()
        || child.channels["zeek_invocation_id"] != actor
        || child.interrupt != root.interrupt
    {
        return Err(Error::Identity);
    }
    let tool = waiting_call(&child)?;
    let interrupt = &root.interrupt["value"];
    let pending = match snapshot["status"].as_str() {
        Some("waiting_input") => {
            let key = id(interrupt, "question_id")?;
            let question = fact(db, "question", run, key)?;
            if interrupt["kind"] != "question"
                || tool["name"] != "ask_user"
                || question["prompt"] != tool["args"]["prompt"]
                || question["generation"] != source.generation
                || !list(&snapshot["pending_approval_ids"])?.is_empty()
            {
                return Err(Error::Identity);
            }
            let answer = if has_dispatch {
                Some(Box::new(answer(db, &source)?))
            } else if question["status"] == "pending"
                && question["input_id"].is_null()
                && list(&snapshot["pending_input_ids"])?.is_empty()
            {
                None
            } else {
                return Err(Error::Blocked);
            };
            Pending::Question {
                id: key.into(),
                proposal: tool.clone(),
                answer,
            }
        }
        Some("waiting_approval") if !has_dispatch => {
            approval(db, &source, &snapshot, interrupt, tool, actor)?
        }
        _ => return Err(Error::Blocked),
    };
    let exception = match &pending {
        Pending::Approval { id, operation, .. } => Some((id.as_str(), operation.as_str())),
        _ => None,
    };
    let completed = ledger(db, &source, exception)?;
    Ok(Recovery {
        boundary: source,
        actor: Some(actor.into()),
        pending,
        completed,
    })
}

impl History {
    pub fn recoverable(&self, session: &str, run: &str) -> Result<Recovery> {
        let tx = self.db.unchecked_transaction()?;
        if data_version(&tx)? != self.verified_version {
            return Err(Error::Integrity);
        }
        inspect(&tx, session, run)
    }
}
