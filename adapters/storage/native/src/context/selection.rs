//! A preview is for one observed context, not merely the last message.
//! Keep the revision, workspace, current model and all immutable input
//! identities stable across admission, the provider response and apply.
use super::*;
use crate::{hyper::handoffs, providers, settings};
use zeekagent_models::Binding;

type SessionBinding = (
    Option<String>,
    u64,
    u64,
    u64,
    Option<String>,
    Option<String>,
    Option<String>,
    Option<String>,
);

pub(super) struct Session {
    pub id: String,
    pub workspace: Option<String>,
    pub epoch: u64,
    pub revision: u64,
    pub active: Option<String>,
    pub policy: Value,
    permission_revision: u64,
    model: Option<String>,
    effort: Value,
    frozen: Option<Value>,
}

impl Session {
    pub fn load(db: &Connection, id: &str, write: bool) -> Result<Self> {
        conversations::require_session(db, id, write)?;
        let (workspace, epoch, revision, permission_revision, selected, active, snapshot, effort): SessionBinding=db
            .prepare_cached(
                "SELECT s.workspace_id,s.context_epoch,s.context_revision,s.permission_revision,
                 s.model_ref,s.active_run_id,c.snapshot_json,s.reasoning_effort FROM zeek_sessions s
                 LEFT JOIN zeek_runs r ON r.id=s.active_run_id AND r.session_id=s.id
                 LEFT JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
                 WHERE s.id=? AND s.deleted_at IS NULL",
            )?
            .query_row([id], |r| {
                Ok((
                    r.get(0)?,
                    r.get(1)?,
                    r.get(2)?,
                    r.get(3)?,
                    r.get(4)?,
                    r.get(5)?,
                    r.get(6)?,
                    r.get(7)?,
                ))
            })?;
        let frozen = snapshot
            .map(|s| serde_json::from_str::<Value>(&s))
            .transpose()?
            .filter(|v| v["context_epoch"] == epoch);
        let mut policy = settings::read(db)?["context"].clone();
        let override_json:Option<String>=db.prepare_cached(
                "SELECT json_extract(body,'$.context') FROM zeek_workspace_settings WHERE workspace_id=?")?
            .query_row([&workspace],|r|r.get(0)).optional()?.flatten();
        if let Some(raw) = override_json {
            settings::merge(&mut policy, &serde_json::from_str(&raw)?);
        }
        if let Some(value) = frozen
            .as_ref()
            .map(|s| &s["context"])
            .filter(|s| s.is_object())
        {
            settings::merge(&mut policy, value);
        }
        let model = frozen
            .as_ref()
            .and_then(|s| s["model_ref"].as_str())
            .map(str::to_string)
            .or(selected);
        let effort = frozen
            .as_ref()
            .map(|cfg| cfg["reasoning_effort"].clone())
            .unwrap_or_else(|| json!(effort));
        Ok(Self {
            id: id.to_owned(),
            workspace,
            epoch,
            revision,
            permission_revision,
            model,
            effort,
            active: active.filter(|_| frozen.is_some()),
            policy,
            frozen,
        })
    }
    pub fn primary(&self, db: &Connection) -> Result<Binding> {
        let owner = self.workspace.as_deref();
        let name = settings::resolve_model(db, owner, self.model.as_deref())?;
        let binding = providers::load_binding(db, owner, &name)?;
        if self.frozen.as_ref().is_some_and(|cfg| {
            cfg["model_ref"].is_string()
                && (cfg["model_ref"] != name
                    || cfg["model_source_id"] != binding.source().id
                    || cfg["model_revision"] != binding.source().version
                    || cfg["model_binding_digest"] != fingerprint(&binding))
        }) {
            return Err(changed());
        }
        providers::with_effort(binding, &self.effort)
    }
    pub fn live(&self) -> bool {
        self.frozen.as_ref().is_some_and(|cfg| {
            cfg["model_ref"].is_string()
                && cfg["workflow"].is_null()
                && cfg["replay_preview_id"].is_null()
                && cfg["parent_agent_binding"].is_null()
        })
    }
}

pub(super) fn fingerprint(binding: &Binding) -> String {
    format!("sha256:{}", hex::encode(binding.fingerprint()))
}

#[derive(Clone)]
pub(super) struct Selection {
    pub session: String,
    pub workspace: Option<String>,
    pub epoch: u64,
    pub version: u64,
    pub digest: String,
    pub model: Binding,
    pub ttl: i64,
    pub live: bool,
}

impl Selection {
    pub fn capture(db: &Connection, id: &str, version: u64) -> Result<Self> {
        let s = Session::load(db, id, true)?;
        if s.revision != version {
            return Err(changed());
        }
        let context = observed(db, id)?;
        if context["version"] != version {
            return Err(changed());
        }
        if handoffs::has_history(db, id)? {
            return Err(Error::new(
                403,
                "permission_denied",
                "Shared handoff evidence cannot be sent to a summary model.",
            ));
        }
        let primary = s.primary(db)?;
        let model = if let Some(reference) = s.policy["summary_model_ref"].as_str() {
            // A workspace file cannot redirect a private transcript to a
            // different provider by overriding a user-level summary alias.
            let selected = providers::load_binding(db, s.workspace.as_deref(), reference)?;
            if selected.fingerprint() != primary.fingerprint() {
                let user = settings::read(db)?;
                if user["context"]["summary_model_ref"] != reference
                    || selected.fingerprint()
                        != providers::load_binding(db, None, reference)?.fingerprint()
                {
                    return Err(Error::new(
                        403,
                        "permission_denied",
                        "Select this summary model in your user settings first.",
                    ));
                }
            }
            selected
        } else {
            primary.clone()
        };
        crate::inference::direct::history::require_route(db, id, s.epoch, &model)?;
        let digest = conversations::digest(&json!([
            id,
            s.workspace,
            s.epoch,
            s.revision,
            s.permission_revision,
            s.effort,
            s.active,
            s.policy,
            context["id"],
            context["input_digest"],
            fingerprint(&model),
            fingerprint(&primary),
            super::sources::frontier(db, id, s.epoch)?,
            super::summaries::index(db, id, s.epoch)?
        ]))?;
        let live = s.live();
        Ok(Self {
            session: s.id,
            workspace: s.workspace,
            epoch: s.epoch,
            version,
            digest,
            model,
            live,
            ttl: s.policy["preview_ttl_seconds"]
                .as_i64()
                .filter(|v| *v > 0)
                .ok_or_else(Error::unavailable)?,
        })
    }
    pub fn validate(&self, db: &Connection) -> Result<()> {
        let current = Self::capture(db, &self.session, self.version)?;
        if current.digest != self.digest {
            return Err(changed());
        }
        Ok(())
    }
}

impl Selection {
    pub(super) fn target(&self) -> crate::inference::direct::Target {
        let target = self.clone();
        crate::inference::direct::Target {
            kind: crate::inference::direct::Kind::Summary,
            session: self.session.clone(),
            workspace: self.workspace.clone(),
            version: self.version,
            model: self.model.clone(),
            validate: std::sync::Arc::new(move |db, id| pending(db, &target, id)),
        }
    }
}
fn pending(db: &Connection, target: &Selection, preview: &str) -> Result<()> {
    target.validate(db)?;
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_context_previews WHERE id=? AND session_id=? AND context_epoch=? AND
            context_version=? AND capture_digest=? AND status='pending'")?
        .exists(params![preview,target.session,target.epoch,target.version,target.digest])?{
        return Err(changed())
    }
    Ok(())
}
