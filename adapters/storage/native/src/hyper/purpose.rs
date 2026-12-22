//! A report can propose a description. Only the user can apply it. An older
//! observation cannot attest a moved directory or a subsequent revision.
use super::*;
use crate::conversations::digest;
use std::collections::BTreeMap;
use time::{Duration, OffsetDateTime, format_description::well_known::Rfc3339};

struct Profile {
    id: String,
    description: String,
    version: i64,
    revision: i64,
    location: i64,
}

fn load(db: &Connection, id: &str) -> Result<Profile> {
    db.prepare_cached(
        "SELECT description,version,purpose_revision,location_epoch FROM zeek_workspaces
         WHERE id=? AND archived_at IS NULL AND deleted_at IS NULL",
    )?
    .query_row([id], |r| {
        Ok(Profile {
            id: id.into(),
            description: r.get(0)?,
            version: r.get(1)?,
            revision: r.get(2)?,
            location: r.get(3)?,
        })
    })
    .optional()?
    .ok_or_else(Error::missing)
}

pub(super) fn capture(db: &Connection, details: &Value) -> Result<()> {
    let Some(description) = details["workspace_purpose"].as_str().map(str::trim) else {
        return Ok(());
    };
    let ws = load(db, field(details, "workspace_id")?)?;
    let fact = digest(&json!([description, details["summary"]]))?;
    let fact = fact.trim_start_matches("sha256:");
    let identity = digest(&json!([ws.id, ws.location, ws.revision, fact]))?;
    let id = format!("hpurpose_{}", identity.trim_start_matches("sha256:"));
    db.execute("INSERT INTO zeek_workspace_purpose_claims(report_id,workspace_id,location_epoch,purpose_revision,
        suggestion_id,fact_digest,description) VALUES(?,?,?,?,?,?,?)",
        params![field(details,"id")?,ws.id,ws.location,ws.revision,id,fact,description])?;
    Ok(())
}

pub(super) fn restore(db: &Connection) -> Result<()> {
    crate::history::retained(db, "zeek_workspace_purpose_claims", |c| {
        db.execute("INSERT INTO zeek_workspace_purpose_claims(report_id,workspace_id,location_epoch,purpose_revision,
            suggestion_id,fact_digest,description) SELECT r.id,?, ?,?,?,?,? FROM zeek_hyper_workspace_reports r
            WHERE r.id=? AND json_extract(r.detail_json,'$.workspace_id')=?",
            params![field(&c,"workspace_id")?,c["location_epoch"].as_i64(),c["purpose_revision"].as_i64(),
                field(&c,"suggestion_id")?,field(&c,"fact_digest")?,field(&c,"description")?,
                field(&c,"report_id")?,field(&c,"workspace_id")?])?;
        Ok(())
    })?;
    crate::history::retained(db, "zeek_workspace_purpose_decisions", |c| {
        db.execute("INSERT INTO zeek_workspace_purpose_decisions(suggestion_id,workspace_id,source_id,source_version,
            source_digest,request_epoch,request_version,decision,workspace_version,applied_revision,decided_at)
            SELECT suggestion_id,workspace_id,report_id,?,?,?,?,?,?,?,? FROM zeek_workspace_purpose_claims
            WHERE suggestion_id=? AND report_id=? AND workspace_id=?",
            params![c["source_version"].as_i64(),field(&c,"source_digest")?,field(&c,"request_epoch")?,
             c["request_version"].as_i64(),field(&c,"decision")?,c["workspace_version"].as_i64(),
             c["applied_revision"].as_i64(),field(&c,"decided_at")?, field(&c,"suggestion_id")?,
             field(&c,"source_id")?,field(&c,"workspace_id")?])?;
        Ok(())
    })?;
    crate::history::retained(db, "zeek_workspace_profile_checks", |c| {
        db.execute("INSERT INTO zeek_workspace_profile_checks(workspace_id,location_epoch,checked_at,checked_revision,
            checked_state,checked_source_id) SELECT id,?,?,?,?,? FROM zeek_workspaces WHERE id=?",
            params![c["location_epoch"].as_i64(),c["checked_at"].as_str(),c["checked_revision"].as_i64(),
                c["checked_state"].as_str(),c["checked_source_id"].as_str(),field(&c,"workspace_id")?])?;
        Ok(())
    })
}

#[derive(Default)]
struct Observations {
    pending: BTreeMap<String, Value>,
    confirmation: Option<Value>,
}
fn current(db: &Connection, profile: &Profile) -> Result<Observations> {
    let mut stmt=db.prepare_cached(
        "SELECT c.suggestion_id,c.description,r.detail_json,r.objective_id,c.fact_digest
         FROM zeek_workspace_purpose_claims c JOIN zeek_hyper_workspace_reports r ON c.report_id=r.id
         JOIN zeek_hyper_work_items t ON t.id=r.work_item_id AND t.run_id=r.run_id AND t.workspace_id=c.workspace_id
         JOIN zeek_hyper_objectives g ON g.id=t.objective_id AND g.id=r.objective_id
         JOIN zeek_hyper_conversations h ON h.id=g.conversation_id AND h.deleted_at IS NULL
         JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id
         JOIN zeek_runs u ON u.session_id=s.id AND u.id=r.run_id AND u.generation=r.generation
         JOIN zeek_turns z ON z.id=u.turn_id AND z.effective_run_id=u.id
         LEFT JOIN zeek_workspace_purpose_decisions d ON d.suggestion_id=c.suggestion_id
         WHERE t.management_state='managed' AND t.intent<>'stopped'
           AND s.deleted_at IS NULL AND s.archived_at IS NULL AND c.workspace_id=?1 AND c.location_epoch=?2
           AND ((c.purpose_revision=?3 AND d.suggestion_id IS NULL)
                OR (d.source_id=r.id AND d.applied_revision=?3 AND d.decision='accept'
                    AND d.source_version=json_extract(r.detail_json,'$.version')
                    AND d.source_digest=json_extract(r.detail_json,'$.digest')))
           AND NOT EXISTS(SELECT 1 FROM zeek_hyper_workspace_reports n
             LEFT JOIN zeek_workspace_purpose_claims b ON b.report_id=n.id
             WHERE n.work_item_id=t.id AND n.run_id=r.run_id AND n.generation=r.generation
               AND (json_extract(n.detail_json,'$.created_at'),n.id)>(json_extract(r.detail_json,'$.created_at'),r.id)
               AND ((b.report_id IS NULL AND n.kind='result' AND r.kind='result') OR b.fact_digest<>c.fact_digest))
           ORDER BY json_extract(r.detail_json,'$.created_at'),r.id")?;
    let mut rows = stmt.query(params![profile.id, profile.location, profile.revision])?;
    let mut review = Observations::default();
    let mut seen = std::collections::BTreeSet::new();
    while let Some(r) = rows.next()? {
        let id: String = r.get(0)?;
        let desc: String = r.get(1)?;
        let report: Value = serde_json::from_str(&r.get::<_, String>(2)?)?;
        let mut evidence = reports::reference(&report);
        evidence["objective_id"] = json!(r.get::<_, String>(3)?);
        evidence["reported_at"] = report["created_at"].clone();
        evidence["summary"] = report["summary"].clone();
        if desc == profile.description {
            if seen.insert(r.get::<_, String>(4)?) {
                review.confirmation = Some(evidence);
            }
        } else {
            review
                .pending
                .entry(id.clone())
                .or_insert(json!({"id":id,"description":desc,"source":evidence}));
        }
    }
    Ok(review)
}

fn time(text: &str) -> Result<OffsetDateTime> {
    OffsetDateTime::parse(text, &Rfc3339).map_err(|_| Error::unavailable())
}
fn review(db: &Connection, req: &Call, ws: &Profile) -> Result<Reply> {
    let verified = current(db, ws)?;
    let state = if !verified.pending.is_empty() {
        let mut values = verified.pending.values();
        let first = values.next().ok_or_else(Error::unavailable)?;
        if verified.confirmation.is_some()
            || values.any(|c| c["description"] != first["description"])
        {
            "conflicting"
        } else {
            "review_needed"
        }
    } else if let Some(proof) = &verified.confirmation {
        if time(field(proof, "reported_at")?)? < time(&req.now)? - Duration::days(30) {
            "stale"
        } else {
            "verified"
        }
    } else {
        "unverified"
    };
    let verified_id = verified
        .confirmation
        .as_ref()
        .and_then(|p| p["id"].as_str());
    let last=db.query_row("SELECT checked_at,CASE WHEN checked_revision=? AND checked_source_id IS ?
            THEN checked_state END FROM zeek_workspace_profile_checks WHERE workspace_id=? AND location_epoch=?",
        params![ws.revision,verified_id,ws.id,ws.location],
        |r| Ok((r.get::<_,Option<String>>(0)?,r.get::<_,Option<String>>(1)?))).optional()?.unwrap_or_default();
    let result = page(db, req, verified.pending.into_values().collect())?;
    Ok(ok(json!({"workspace_id":ws.id,"version":ws.version,"database_epoch":req.epoch,"description":ws.description,
        "state":state,"verified_source":verified.confirmation,"suggestions":result["items"],
        "checked_at":last.0,"checked_state":last.1,"next_cursor":result["next_cursor"]})).version(ws.version))
}

fn decide(db: &Connection, req: &Call, ws: &Profile) -> Result<Reply> {
    let id = path(req, "suggestion_id")?;
    let decision = field(&req.body, "decision")?;
    let source = field(&req.body, "source_id")?;
    let hash = field(&req.body, "source_digest")?;
    let revision = req.body["source_version"]
        .as_i64()
        .ok_or_else(|| invalid("source_version"))?;
    let stale = || conflict("purpose_source_changed");
    let prior = db
        .query_row(
            "SELECT decision=?1 AND source_id=?2 AND source_digest=?3 AND source_version=?4
           AND request_epoch=?5 AND request_version=?6,workspace_version,decided_at
           FROM zeek_workspace_purpose_decisions WHERE workspace_id=?7 AND suggestion_id=?8",
            params![
                decision,
                source,
                hash,
                revision,
                req.epoch,
                req.version,
                ws.id,
                id
            ],
            |r| {
                Ok((
                    r.get::<_, bool>(0)?,
                    r.get::<_, i64>(1)?,
                    r.get::<_, String>(2)?,
                ))
            },
        )
        .optional()?;
    let receipt = |ver: i64, when: &str| {
        ok(
            json!({"suggestion_id":id,"workspace_id":ws.id,"version":ver,
        "decision":decision,"source_id":source,"decided_at":when}),
        )
        .version(ver)
    };
    if let Some((same, ver, when)) = prior {
        return same.then(|| receipt(ver, &when)).ok_or_else(stale);
    }
    version(req, ws.version)?;
    let facts = current(db, ws)?;
    let selected = facts.pending.get(id).ok_or_else(stale)?;
    let address = &selected["source"];
    if address["id"] != source || address["digest"] != hash || address["version"] != revision {
        return Err(stale());
    }
    let (ver, next) = match decision {
        "accept" => {
            let mut patch = Call::new("patchWorkspace");
            patch.path.insert("workspace_id".into(), ws.id.clone());
            patch.epoch.clone_from(&req.epoch);
            patch.now.clone_from(&req.now);
            patch.version = req.version;
            patch.body = json!({"description":selected["description"]});
            let result = crate::conversations::handle(db, &patch)?;
            (
                result.body["version"].as_i64().ok_or_else(stale)?,
                Some(ws.revision + 1),
            )
        }
        "ignore" => (ws.version, None),
        _ => return Err(invalid("purpose_decision")),
    };
    db.execute("INSERT INTO zeek_workspace_purpose_decisions(suggestion_id,workspace_id,source_id,
         source_version,source_digest,request_epoch,request_version,decision,workspace_version,applied_revision,decided_at)
         VALUES(?,?,?,?,?,?,?,?,?,?,?)",params![id,ws.id,source,revision,hash,req.epoch,ws.version,decision,ver,next,req.now])?;
    event(
        db,
        req,
        "configuration.changed",
        json!({"resource_kind":"workspace_profile","resource_id":ws.id,"version":ver,
                "config_digest":digest(&json!([id,decision,hash]))?}),
    )?;
    Ok(receipt(ver, &req.now))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let profile = load(db, path(req, "workspace_id")?)?;
    if req.operation == "getHyperWorkspaceProfile" {
        review(db, req, &profile)
    } else {
        decide(db, req, &profile)
    }
}
