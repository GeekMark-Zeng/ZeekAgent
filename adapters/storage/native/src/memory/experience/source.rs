//! A report can be quoted only while its original input, run, authorization,
//! model route and workspace identity still agree. A delivery transcript is
//! private, even if its text is identical to an explicit report.
use super::*;
use crate::hyper::{self, handoffs};
use crate::providers;

pub(super) struct Source {
    pub reference: Value,
    pub summary: String,
    pub model: Binding,
    pub coordinator: (String, String),
    pub workspace: String,
    pub basis: Value,
}

pub(crate) fn enqueue(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    // Freeze identifiers only. Neither report text nor a provider request enters
    // the completion event. Select the latest explicit publication of each kind.
    let mut stmt = db.prepare_cached(
        "SELECT p.id,json_extract(p.detail_json,'$.version'),json_extract(p.detail_json,'$.digest'),
                g.control_epoch,g.context_epoch,g.input_revision,t.workspace_id,
                json_extract(t.detail_json,'$.control_epoch'),cfg.version,c.digest,
                json_extract(c.snapshot_json,'$.limits.tool_timeout_seconds')
           FROM zeek_hyper_objectives g
           JOIN zeek_hyper_work_items t ON t.objective_id=g.id AND t.input_revision=g.input_revision
           JOIN zeek_runs r ON r.id=t.run_id AND r.session_id=t.session_id
           JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
           JOIN zeek_hyper_workspace_reports p ON p.run_id=r.id AND p.work_item_id=t.id
             AND p.generation=r.generation AND p.objective_id=g.id
           JOIN zeek_hyper_config cfg ON cfg.id=1 AND cfg.enabled=1
          WHERE g.id=? AND g.intent='active' AND g.closure='completed' AND g.review_required=0
            AND t.management_state='managed' AND t.intent='active'
            AND json_extract(c.snapshot_json,'$.memory.automatic_extraction')=1
            AND p.logical_key GLOB 'tool/*' AND p.kind IN ('result','progress','needs_decision')
            AND NOT EXISTS(SELECT 1 FROM zeek_hyper_workspace_reports n
                WHERE n.work_item_id=t.id AND n.run_id=r.id AND n.generation=r.generation
                  AND n.kind=p.kind AND n.ordinal>p.ordinal)
            AND NOT EXISTS(SELECT 1 FROM zeek_catalog_versions v JOIN zeek_jobs j ON j.id=v.id
                WHERE v.kind='memory_job' AND v.relation=p.id AND v.superseded IS NULL AND j.kind='hyper_experience'
                AND json_extract(j.payload_json,'$.report_id')=p.id
                AND json_extract(j.payload_json,'$.report_version')=json_extract(p.detail_json,'$.version')
                AND json_extract(j.payload_json,'$.report_digest')=json_extract(p.detail_json,'$.digest'))
          ORDER BY p.ordinal")?;
    let mut rows = stmt.query([goal])?;
    while let Some(row) = rows.next()? {
        let claims = json!({
            "objective_id":goal,"epoch":req.epoch,
            "report_id":row.get::<_,String>(0)?,"report_version":row.get::<_,i64>(1)?,
            "report_digest":row.get::<_,String>(2)?,"control_epoch":row.get::<_,i64>(3)?,
            "context_epoch":row.get::<_,i64>(4)?,"input_revision":row.get::<_,i64>(5)?,
            "source_workspace":row.get::<_,String>(6)?,"task_epoch":row.get::<_,i64>(7)?,
            "policy_revision":row.get::<_,i64>(8)?,"configuration_digest":row.get::<_,String>(9)?,
            "timeout_seconds":row.get::<_,Option<u64>>(10)?
        });
        execution::enqueue_job(db, req, KIND, claims, "restart", None)?;
    }
    Ok(())
}

fn authorized_model(
    db: &Connection,
    cfg: &Value,
    coordinator: &Binding,
    run: &str,
) -> Result<Binding> {
    let memory = &cfg["memory"];
    let current = settings::read(db)?;
    let global = &current["memory"];
    let workspace = field(cfg, "workspace_id")?;
    let mut local = global.clone();
    if let Some(raw) = db
        .query_row(
            "SELECT body FROM zeek_workspace_settings WHERE workspace_id=?",
            [workspace],
            |row| row.get::<_, String>(0),
        )
        .optional()?
    {
        let settings: Value = serde_json::from_str(&raw)?;
        if let Some(overrides) = settings.get("memory") {
            settings::merge(&mut local, overrides);
        }
    }
    if [global, &local, memory].iter().any(|m| {
        m["automatic_extraction"] != true
            || m["extraction_model_ref"] != memory["extraction_model_ref"]
    }) {
        return Err(denied());
    }
    let target = if let Some(reference) = memory["extraction_model_ref"].as_str() {
        let binding = providers::load_binding(db, None, reference).map_err(|_| denied())?;
        if cfg["extraction_target"]["fingerprint"] != semantic::signature(&binding) {
            return Err(denied());
        }
        binding
    } else {
        coordinator.clone()
    };
    handoffs::permits_report_model(db, run, coordinator, &target)?;
    Ok(target)
}

pub(super) fn load(db: &Connection, claims: &Value) -> Result<Source> {
    let mut stmt = db.prepare_cached(
        "SELECT p.detail_json,p.summary,p.kind,t.id,r.snapshot_json,c.snapshot_json,w.display_name,
             i.id,i.text,plan.payload_json,s.context_epoch,s.permission_revision,receipt.details_json
          FROM zeek_hyper_workspace_reports p
          JOIN zeek_hyper_work_items t ON t.id=p.work_item_id AND t.objective_id=p.objective_id
            AND t.run_id=p.run_id AND t.intent='active' AND t.management_state='managed'
          JOIN zeek_hyper_objectives g ON g.id=t.objective_id AND g.input_revision=t.input_revision
            AND g.intent='active' AND g.closure='completed' AND g.review_required=0
          JOIN zeek_hyper_conversations h ON h.id=g.conversation_id AND h.deleted_at IS NULL
          JOIN zeek_hyper_inputs i ON i.id=t.source_input_id AND i.objective_id=g.id
            AND i.input_revision=g.input_revision AND i.issuer_kind='user'
            AND json_extract(i.request_json,'$.text')=i.text
          JOIN zeek_jobs plan ON plan.id=json_extract(i.planning_json,'$.job_id')
            AND plan.status='succeeded' AND plan.kind IN ('hyper_coordination','hyper_conversation')
          JOIN zeek_hyper_receipts receipt ON receipt.job_id=plan.id AND receipt.objective_id=g.id
            AND receipt.input_revision=i.input_revision AND receipt.context_epoch=g.context_epoch
          JOIN zeek_runs r ON r.id=t.run_id AND r.generation=p.generation AND r.session_id=t.session_id
            AND r.status='succeeded'
          JOIN zeek_turns u ON u.id=r.turn_id AND u.effective_run_id=r.id
          JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
            AND c.digest=json_extract(r.snapshot_json,'$.config_digest')
          JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.deleted_at IS NULL AND w.archived_at IS NULL
            AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
          JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id
            AND s.deleted_at IS NULL AND s.archived_at IS NULL
          JOIN native_profile n ON n.id=1
          JOIN zeek_hyper_config active ON active.id=1 AND active.enabled=1
         WHERE p.id=? AND g.id=? AND n.epoch=? AND g.control_epoch=? AND g.context_epoch=?
           AND i.input_revision=? AND w.id=? AND json_extract(t.detail_json,'$.control_epoch')=?
           AND c.digest=? AND p.logical_key GLOB 'tool/*' AND p.kind IN ('result','progress','needs_decision')
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_workspace_reports later
             WHERE later.work_item_id=t.id AND later.run_id=r.id AND later.generation=r.generation
               AND later.kind=p.kind AND later.ordinal>p.ordinal)")?;
    let mut rows = stmt.query(params![
        field(claims, "report_id")?,
        field(claims, "objective_id")?,
        field(claims, "epoch")?,
        claims["control_epoch"].as_i64(),
        claims["context_epoch"].as_i64(),
        claims["input_revision"].as_i64(),
        field(claims, "source_workspace")?,
        claims["task_epoch"].as_i64(),
        field(claims, "configuration_digest")?
    ])?;
    let row = rows.next()?.ok_or_else(conflict)?;
    let doc = |index: usize| -> Result<Value> {
        Ok(serde_json::from_str(&row.get::<_, String>(index)?)?)
    };
    let report = doc(0)?;
    let summary = row.get::<_, String>(1)?;
    let run = doc(4)?;
    let mut cfg = doc(5)?;
    if digest(&cfg)? != claims["configuration_digest"] {
        return Err(conflict());
    }
    hyper::handover::restore(db, &run, &mut cfg)?;
    let session = field(&run, "session_id")?;
    if run["execution_limit"]["permission_epoch"] != row.get::<_, u64>(11)?
        || cfg["context_epoch"] != row.get::<_, u64>(10)?
        || run["execution_limit"]["work_item_id"] != report["task_id"]
        || cfg["mandate"]["input_id"] != row.get::<_, String>(7)?
        || handoffs::has_history(db, session)?
    {
        return Err(conflict());
    }
    hyper::validate_mandate(db, &run, &cfg).map_err(|_| conflict())?;
    let digest_expected = digest(&json!([
        report["task_id"],
        run["id"],
        run["generation"],
        report["kind"],
        summary,
        report["workspace_purpose"]
    ]))?;
    if report["version"] != claims["report_version"]
        || report["digest"] != claims["report_digest"]
        || report["digest"] != digest_expected
        || report["id"] != claims["report_id"]
        || report["session_id"] != session
        || report["task_id"] != row.get::<_, String>(3)?
        || report["run_id"] != run["id"]
        || report["generation"] != run["generation"]
        || report["kind"] != row.get::<_, String>(2)?
        || report["summary"] != summary
        || report["workspace_id"] != cfg["workspace_id"]
        || report["workspace_id"] != claims["source_workspace"]
    {
        return Err(conflict());
    }
    let planning = doc(9)?;
    let accepted = doc(12)?;
    let (name, model) = hyper::coordinator(db)?.ok_or_else(denied)?;
    let signature = semantic::signature(&model);
    let input_id = row.get::<_, String>(7)?;
    let input_digest = digest(&json!(row.get::<_, String>(8)?))?;
    if planning["model_ref"] != name
        || planning["fingerprint"] != signature
        || accepted["decision"]["endpoint_ref"] != format!("sha256:{signature}")
        || accepted["decision"]["model_ref"] != name
        || accepted["decision"]["decision_id"] != input_id
        || !accepted["sources"].as_array().is_some_and(|items| {
            items.iter().any(|s| {
                s["kind"] == "user_input"
                    && s["input_id"] == input_id
                    && s["input_digest"] == input_digest
                    && s["included"] == true
            })
        })
    {
        return Err(denied());
    }
    let selected = authorized_model(db, &cfg, &model, field(&run, "id")?)?;
    let mut reference = report;
    reference
        .as_object_mut()
        .ok_or_else(conflict)?
        .retain(|k, _| {
            matches!(
                k.as_str(),
                "id" | "version"
                    | "digest"
                    | "kind"
                    | "task_id"
                    | "workspace_id"
                    | "workspace_name"
                    | "session_id"
                    | "run_id"
                    | "generation"
            )
        });
    let basis = json!({"objective_id":claims["objective_id"],"input_id":input_id,
        "input_revision":claims["input_revision"],"input_digest":input_digest,
        "policy_revision":claims["policy_revision"],"report":reference});
    Ok(Source {
        reference,
        summary,
        coordinator: (name, signature),
        workspace: row.get(6)?,
        model: selected,
        basis,
    })
}
