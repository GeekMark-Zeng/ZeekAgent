//! Export one stable, ordered business row at a time. Retire event-signing
//! material and replace superseded mutation contents with digest receipts.
use super::{
    Error, MAX, Result, assets, digest, field, finish,
    graph::scalar,
    input,
    layout::{self, Layout},
    parse, sha, writer,
};
use base64::{Engine, engine::general_purpose::STANDARD};
use rusqlite::{Connection, Row, types::ValueRef};
use serde::Serialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs::File,
    io::{BufWriter, Write},
    path::Path,
};
use unicode_casefold::UnicodeCaseFold;
use unicode_normalization::UnicodeNormalization;

#[derive(Serialize)]
struct Record<'a> {
    digest: String,
    entity_json: &'a str,
    ordinal: u64,
    table: &'a str,
}

struct Stream {
    sink: BufWriter<File>,
    line: Vec<u8>,
    hash: Sha256,
    counts: BTreeMap<String, u64>,
    identities: Vec<Value>,
    retired: u64,
}

impl Stream {
    fn append(&mut self, table: &str, mut row: Value) -> Result<()> {
        if table == "zeek_service_meta" && row["key"] == "event_signing_key" {
            self.retired += 1;
            if self.retired > 1 {
                return Err(Error::Identity);
            }
            return Ok(());
        }
        verify(table, &row)?;
        if table == "zeek_workspaces" {
            self.identities.push(input::identity(&row)?);
        }
        row.sort_all_objects();
        let text = serde_json::to_string(&row)?;
        let n = self.counts.get_mut(table).ok_or(Error::Revision)?;
        *n += 1;
        let entry = Record {
            digest: sha(&text),
            entity_json: &text,
            ordinal: *n,
            table,
        };
        self.line.clear();
        serde_json::to_writer(&mut self.line, &entry)?;
        self.line.push(b'\n');
        if self.line.len() > MAX {
            return Err(Error::Identity);
        }
        self.hash.update(&self.line);
        self.sink.write_all(&self.line)?;
        Ok(())
    }
}

fn verify(table: &str, row: &Value) -> Result<()> {
    match table {
        "zeek_messages" => {
            if digest(&parse(field(row, "content_json")?)?)? != row["content_digest"] {
                return Err(Error::Identity);
            }
        }
        "zeek_message_versions" => {
            let snap = parse(field(row, "snapshot_json")?)?;
            if snap["id"] != row["message_id"]
                || snap["version"] != row["version"]
                || digest(&snap["content_blocks"])? != snap["content_digest"]
            {
                return Err(Error::Identity);
            }
        }
        "zeek_config_snapshots" => {
            let values = parse(field(row, "snapshot_json")?)?;
            if digest(&values)? != row["digest"] {
                return Err(Error::Identity);
            }
            assets::safe(&values, 0)?;
        }
        "zeek_providers"
        | "zeek_provider_versions"
        | "zeek_credentials"
        | "zeek_settings_views"
        | "zeek_configuration_mutations"
        | "zeek_mcp_connections"
        | "zeek_oauth_credentials" => {
            for (key, value) in row.as_object().ok_or(Error::Identity)? {
                if key.ends_with("_json") && !value.is_null() {
                    assets::safe(&parse(value.as_str().ok_or(Error::Configuration)?)?, 0)?;
                }
            }
        }
        _ => (),
    }
    Ok(())
}

fn binary(table: &str, column: &str, raw: &[u8], row: &Row<'_>) -> Result<Value> {
    match (table, column) {
        ("zeek_configuration_mutations", "content") => {
            let deletion = row.get::<_, bool>("delete_target")?;
            let expected = if deletion {
                if !raw.is_empty() {
                    return Err(Error::Configuration);
                }
                "missing".to_owned()
            } else {
                format!("sha256:{}", sha(raw))
            };
            if expected != row.get::<_, String>("target_digest")? {
                return Err(Error::Configuration);
            }
            return Ok(json!({"$digest":expected,"byte_length":raw.len()}));
        }
        ("store", "value") => {
            parse(std::str::from_utf8(raw).map_err(|_| Error::Identity)?)?;
        }
        ("zeek_credentials", "ciphertext") => (),
        _ => return Err(Error::Identity),
    }
    Ok(json!({"$bytes":STANDARD.encode(raw)}))
}

fn project(table: &str, fields: &[&str], row: &Row<'_>, revision: u8) -> Result<Value> {
    let mut value = json!({});
    for (i, &name) in fields.iter().enumerate() {
        let v = row.get_ref(i)?;
        value[name] = match v {
            ValueRef::Blob(bytes) => binary(table, name, bytes, row)?,
            _ => scalar(v)?,
        };
    }
    match table {
        "zeek_configuration_mutations" => {
            if !matches!(value["state"].as_str(), Some("completed" | "conflict"))
                || !value["pending_path"].is_null()
                || !value["content"].is_object()
            {
                return Err(Error::Configuration);
            }
        }
        "zeek_schema_version" => value["version_num"] = json!("current-26"),
        "zeek_service_meta" if revision != 26 && value["key"] == "framework_versions" => {
            // The historical upgrader used spaced separators in this
            // embedded string. Its bytes participate in the row digest.
            value["value_json"] = Value::String(
                layout::versions()
                    .to_string()
                    .replace(':', ": ")
                    .replace(',', ", "),
            );
        }
        "zeek_workspaces" if revision < 20 => {
            if revision < 19 {
                let label: String = field(&value, "display_name")?.nfkc().case_fold().collect();
                value["display_name_key"] =
                    json!(label.split_whitespace().collect::<Vec<_>>().join(" "));
                value["description"] = json!("");
                value["aliases"] = json!("[]");
                value["profile_modified_at"] = Value::Null;
                value["directory_edits"] = json!(0);
                value["location_epoch"] = json!(1);
            }
            value["purpose_revision"] = json!(1);
        }
        "zeek_hyper_inputs" if revision < 19 => {
            value["alias_cutoff"] = json!(0);
            value["profile_edit"] = Value::Null;
        }
        _ => (),
    }
    Ok(value)
}

fn backfill(db: &Connection, revision: u8, table: &str, out: &mut Stream) -> Result<()> {
    if table == "zeek_service_meta"
        && revision < 12
        && !db
            .prepare("SELECT 1 FROM zeek_service_meta WHERE key='hyperagent.coordinator_model'")?
            .exists([])?
    {
        out.append(table,json!({
            "key":"hyperagent.coordinator_model", "value_json":"{\"enabled\":false}", "version":2
        }))?;
    }
    if table == "zeek_hyper_source_spans" && (12..16).contains(&revision) {
        let mut stmt = db.prepare(
            "SELECT objective_id,id,input_revision,text FROM zeek_hyper_inputs
            WHERE issuer_kind='user' ORDER BY rowid",
        )?;
        let mut rows = stmt.query([])?;
        while let Some(row) = rows.next()? {
            let body = row.get::<_, String>(3)?;
            if body.is_empty() {
                continue;
            }
            let parts = zeekagent_verification::portions(&body).map_err(|_| Error::Identity)?;
            for (start, end, _) in parts {
                out.append(table,json!({
                    "objective_id":row.get::<_,String>(0)?,
                    "source_input_id":row.get::<_,String>(1)?,
                    "source_revision":row.get::<_,i64>(2)?,
                    "start_offset":start,"end_offset":end,"plan_revision":null,"owner_index":null,
                    "participant_indices":"[]","joint_required":0,"evidence":null
                }))?;
            }
        }
    }
    Ok(())
}

// Reconstruct deadlines from current, managed work only. The location
// column and the durable report ledger were added in separate revisions.
fn activity(revision: u8) -> String {
    let epoch = if revision >= 19 {
        "ws.location_epoch"
    } else {
        "1"
    };
    let reports = if revision >= 18 {
        "SELECT work_item_id,run_id,generation,created_at FROM zeek_hyper_workspace_reports
         WHERE kind='result' AND julianday(created_at)>=julianday('now','-30 days') UNION ALL"
    } else {
        ""
    };
    format!("WITH observed(task,run,generation,stamp) AS (
            {reports}
            SELECT json_extract(source_refs,'$.task_id'),json_extract(source_refs,'$.run_id'),
                   json_extract(source_refs,'$.generation'),first_received_at
              FROM zeek_hyper_notifications WHERE purpose='stage_result' AND status IN ('staged','included')
               AND julianday(first_received_at)>=julianday('now','-30 days')
         )
         SELECT ws.id AS workspace_id,{epoch} AS location_epoch,max(stamp) AS last_activity_at,
                strftime('%Y-%m-%dT%H:%M:%f+00:00',max(stamp),'+7 days') AS due_at,
                NULL AS checked_at,NULL AS checked_revision,NULL AS checked_state,NULL AS checked_source_id
         FROM observed JOIN zeek_hyper_work_items w ON w.id=observed.task AND w.management_state='managed'
         JOIN zeek_hyper_assignments a ON a.work_item_id=w.id AND a.run_id=observed.run
            AND a.generation=observed.generation AND a.status='active'
         JOIN zeek_workspaces ws ON ws.id=w.workspace_id
         JOIN zeek_hyper_target_resolutions t ON t.work_item_id=w.id AND t.objective_id=w.objective_id
             AND t.input_revision=w.input_revision
         WHERE ws.archived_at IS NULL AND ws.deleted_at IS NULL
           AND coalesce(json_extract(t.workspace,'$.location_epoch'),1)={epoch} GROUP BY ws.id ORDER BY ws.id")
}

fn select(table: &str, layout: &Layout, since: u8) -> Option<String> {
    let revision = layout.revision;
    let generated = match table {
        "zeek_hyper_conversations" if (12..24).contains(&revision) =>
            "SELECT 'hchat_'||id AS id,id AS first_objective_id,id AS latest_objective_id,
               1 AS objective_count,title,created_at,updated_at FROM zeek_hyper_objectives ORDER BY rowid",
        "zeek_hyper_conversation_objectives" if (12..24).contains(&revision) =>
            "SELECT position,id AS objective_id,'hchat_'||id AS conversation_id,'automatic' AS creation_mode
               FROM zeek_hyper_objectives ORDER BY position",
        "zeek_hyper_conversations" if layout.previous_chats =>
            "SELECT c.id,c.first_objective_id,c.latest_objective_id,c.objective_count,g.title,g.created_at,c.updated_at
             FROM zeek_hyper_conversations c LEFT JOIN zeek_hyper_objectives g ON g.id=c.first_objective_id
             ORDER BY c.rowid",
        "zeek_workspace_profile_checks" if (13..20).contains(&revision) => return Some(activity(revision)),
        _ if since<=revision => return Some(format!("SELECT * FROM \"{table}\" ORDER BY rowid")),
        _ => return None
    };
    Some(generated.into())
}

pub fn write(db: &Connection, layout: &Layout, dir: &Path) -> Result<Value> {
    let mut out = Stream {
        sink: writer(&dir.join("entities.ndjson"))?,
        line: vec![],
        hash: Sha256::new(),
        counts: BTreeMap::new(),
        identities: vec![],
        retired: 0,
    };
    for (table, spec) in &layout.tables {
        if table == "writes" || table == "checkpoints" || table.starts_with("zeek_checkpoint_") {
            continue;
        }
        out.counts.insert(table.clone(), 0);
        if let Some(sql) = select(table, layout, spec.since) {
            let mut q = db.prepare(&sql)?;
            let names = q
                .column_names()
                .into_iter()
                .map(str::to_owned)
                .collect::<Vec<_>>();
            let fields = names.iter().map(String::as_str).collect::<Vec<_>>();
            let mut rows = q.query([])?;
            while let Some(row) = rows.next()? {
                out.append(table, project(table, &fields, row, layout.revision)?)?;
            }
        }
        backfill(db, layout.revision, table, &mut out)?;
    }
    finish(out.sink)?;
    Ok(json!({"counts":out.counts,"identities":out.identities,
              "retired_event_keys":out.retired,"sha256":hex::encode(out.hash.finalize())}))
}
