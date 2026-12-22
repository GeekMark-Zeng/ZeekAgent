//! Authorization and the durable decision are checked again under the
//! admission transaction. A relationship only selects a development. All
//! model, permission and execution choices remain with the normal caller.
use super::*;
use crate::{providers, settings};
use rusqlite::OptionalExtension;
use zeekagent_models::Binding;

#[derive(Clone)]
pub(super) struct Selection {
    pub session: String,
    pub workspace: Option<String>,
    pub epoch: u64,
    pub stamp: String,
    pub model: Binding,
    pub primary: String,
    revision: u64,
}

fn binding_id(binding: &Binding) -> String {
    format!("sha256:{}", hex::encode(binding.fingerprint()))
}

impl Selection {
    pub fn capture(db: &Connection, session: &str, primary: &str) -> Result<Self> {
        super::super::require_session(db, session, true)?;
        let raw:String=db.prepare_cached("SELECT json_array(s.workspace_id,s.context_epoch,s.permission_revision,
            s.model_ref,s.execution_mode,s.reasoning_effort,s.active_run_id,s.context_revision,s.working_copy_id,
            w.location_epoch,w.configuration_version,c.version,u.version)
            FROM zeek_sessions s LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
            LEFT JOIN zeek_workspace_settings c ON c.workspace_id=s.workspace_id JOIN zeek_settings u ON u.id=1
            WHERE s.id=?")?.query_row([session],|r|r.get(0))?;
        let authority: Value = serde_json::from_str(&raw)?;
        let owner = authority[0].as_str();
        let epoch = authority[1].as_u64().ok_or_else(changed)?;
        let revision = authority[2].as_u64().ok_or_else(changed)?;
        let execution =
            providers::with_effort(providers::load_binding(db, owner, primary)?, &authority[5])?;
        let policy = settings::read(db)?;
        let model = if let Some(name) = policy["pipeline"]["intent_model_ref"].as_str() {
            let selected = providers::load_binding(db, owner, name)?;
            if selected.fingerprint() != execution.fingerprint()
                && selected.fingerprint() != providers::load_binding(db, None, name)?.fingerprint()
            {
                return Err(Error::new(
                    403,
                    "permission_denied",
                    "The intent model belongs to another scope.",
                ));
            }
            selected
        } else {
            execution.clone()
        };
        crate::inference::direct::history::require_route(db, session, epoch, &model)?;
        if execution.fingerprint() != model.fingerprint() {
            crate::inference::direct::history::require_route(db, session, epoch, &execution)?;
        }
        let revisions: String = db
            .prepare_cached(
                "SELECT json_group_array(json_array(id,revision,status)
            ORDER BY id) FROM zeek_developments WHERE session_id=?",
            )?
            .query_row([session], |r| r.get(0))?;
        let stamp = digest(&json!([
            session,
            raw,
            primary,
            binding_id(&execution),
            binding_id(&model),
            revisions,
            crate::context::frontier(db, session, epoch)?
        ]))?;
        Ok(Self {
            session: session.into(),
            workspace: owner.map(str::to_owned),
            epoch,
            stamp,
            model,
            primary: primary.into(),
            revision,
        })
    }
    pub fn validate(&self, db: &Connection) -> Result<()> {
        let current = Self::capture(db, &self.session, &self.primary)?;
        if self.stamp != current.stamp {
            return Err(changed());
        }
        Ok(())
    }
    pub fn target(&self) -> direct::Target {
        let selected = self.clone();
        direct::Target {
            kind: direct::Kind::Development,
            session: self.session.clone(),
            workspace: self.workspace.clone(),
            version: self.revision,
            model: self.model.clone(),
            validate: Arc::new(move |db, id| {
                selected.validate(db)?;
                if !db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_development_routes
                    WHERE id=? AND session_id=? AND capture_digest=? AND status='pending'",
                    )?
                    .exists(params![id, selected.session, selected.stamp])?
                {
                    return Err(changed());
                }
                Ok(())
            }),
        }
    }
}

const SCOPE: &str = "development-relation-v1";

pub(super) fn payload(
    db: &Connection,
    id: &str,
    selected: &Selection,
    body: &str,
    decision: Value,
) -> Result<String> {
    let claims = json!({"primary":selected.primary,"input_digest":body,"decision":decision});
    let token = crate::seal(db, SCOPE, &json!([id, selected.stamp, digest(&claims)?]))?;
    Ok(json!({"token":token,"claims":claims}).to_string())
}

fn proof(db: &Connection, id: &str, session: &str) -> Result<Value> {
    let (stamp, raw): (String, String) = db
        .prepare_cached(
            "SELECT capture_digest,decision FROM zeek_development_routes WHERE
           id=? AND session_id=? AND status='ready'",
        )?
        .query_row(params![id, session], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .ok_or_else(changed)?;
    let payload: Value = serde_json::from_str(&raw)?;
    let claims = &payload["claims"];
    let signed = crate::unseal(db, SCOPE, nonempty(&payload, "token")?).map_err(|_| changed())?;
    if signed != json!([id, stamp, digest(claims)?]) {
        return Err(changed());
    }
    let selected = Selection::capture(db, session, nonempty(claims, "primary")?)?;
    if selected.stamp != stamp {
        return Err(changed());
    }
    direct::verify(db, &selected.target(), id)?;
    Ok(claims.clone())
}

pub(super) fn stage(db: &Connection, id: &str, req: &mut Call) -> Result<()> {
    let claims = proof(db, id, parameter(req, "session_id")?)?;
    if claims["input_digest"] != digest(&req.body)? {
        return Err(changed());
    }
    let result = &claims["decision"];
    if result["confidence"].as_f64().ok_or_else(changed)? < super::CONFIDENCE {
        return Err(conflict(
            "Choose whether this request continues a prior task or starts new work.",
        )
        .details(
            json!({"development_choice_required":true,"development_ids":result["choices"],
            "routing_confidence":result["confidence"],"routing_reason":result["reason"]}),
        ));
    }
    req.body["development_action"] = result["relation"].clone();
    if result["relation"] == "continue" {
        req.body["development_id"] = result["development_id"].clone();
    }
    req.prepared = json!({"relationship":{"id":id,"body":digest(&req.body)?}});
    Ok(())
}

pub(super) fn consume(db: &Connection, req: &Call) -> Result<()> {
    let Some(ticket) = req.prepared.get("relationship").filter(|v| !v.is_null()) else {
        return Ok(());
    };
    let id = nonempty(ticket, "id")?;
    let session = parameter(req, "session_id")?;
    let claims = proof(db, id, session)?;
    let decision = &claims["decision"];
    if ticket["body"] != digest(&req.body)?
        || decision["relation"] != req.body["development_action"]
        || decision["development_id"] != req.body["development_id"]
        || decision["confidence"]
            .as_f64()
            .is_none_or(|v| v < super::CONFIDENCE)
    {
        return Err(changed());
    }
    if db.execute(
        "UPDATE zeek_development_routes SET status='consumed' WHERE id=? AND status='ready'",
        [id],
    )? != 1
    {
        return Err(changed());
    }
    Ok(())
}
