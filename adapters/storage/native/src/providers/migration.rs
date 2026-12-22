//! Scope moves are preview-bound. No external I/O is performed within the transaction.
//! Publication, credential copies, consumer rewrites and the replay receipt commit together.
use std::collections::{BTreeMap, BTreeSet};

use rusqlite::{Connection, params};
use serde_json::{Value, json};
use zeekagent_credentials::Kind;

use super::{
    catalog::{Provider, identity, path, root},
    changed, conflict,
    credentials::NewCredential,
    digest, expected, field, fields, invalid, load_binding,
    references::{References, Target},
    secrets::Credential,
    workspace, write_scope,
};
use crate::{Call, Error, Reply, Result, Store, conversations};

const CREDENTIALS: [&str; 2] = ["/credential_ref", "/embedding_profile/credential_ref"];

fn scope(owner: Option<&str>) -> Value {
    json!({"scope":if owner.is_some() {"workspace"} else {"user"},"workspace_id":owner})
}

struct Plan {
    preview: Value,
    source: Provider,
    destination: Provider,
    references: References,
    copies: BTreeMap<String, Credential>,
}

pub(super) fn routes(entry: &Value) -> Vec<&str> {
    let definition = &entry["definition"];
    let mut entries = Vec::new();
    if let Some(fallbacks) = definition["fallback_model_refs"].as_array() {
        entries.extend(fallbacks.iter().filter_map(Value::as_str));
    }
    if let Some(paths) = definition["kalibr"]["paths"].as_object() {
        entries.extend(paths.values().filter_map(Value::as_str));
    }
    if let Some(inner) = definition["spendguard"]["model_ref"].as_str() {
        entries.push(inner);
    }
    entries
}

impl Plan {
    fn build(db: &Connection, req: &Call) -> Result<Self> {
        let owner = write_scope(&req.body)?;
        workspace(db, owner, true)?;
        let source = Provider::load(db, req.parameter("provider_id").ok_or_else(Error::missing)?)?;
        let original = source.owner.as_deref();
        expected(req, &source.snapshot)?;
        if original == owner {
            return Err(invalid("Choose another scope."));
        }
        workspace(db, original, true)?;
        let mut entry = source.entry.clone();
        entry["enabled"] = source.snapshot["enabled"].clone();
        let target = identity(owner, &entry)?;
        let mut references = References::inspect(db, &source, Some(Target { owner, id: &target }))?;
        let blockers = &mut references.blockers;
        let name = field(&entry["definition"], "name")?;
        if db.prepare_cached("SELECT 1 FROM zeek_providers WHERE workspace_id IS ? AND source_key=? AND deleted=0")?
            .exists(params![owner,name])?{
            blockers.insert("target_name_conflict".to_owned());
        }
        if db
            .prepare_cached("SELECT 1 FROM zeek_providers WHERE id=? AND deleted=0")?
            .exists([&target])?
        {
            blockers.insert("target_provider_id_conflict".to_owned());
        }
        let mut copies = BTreeMap::new();
        let mut versions = BTreeMap::new();
        for pointer in CREDENTIALS {
            let Some(id) = entry["definition"].pointer(pointer).and_then(Value::as_str) else {
                continue;
            };
            match Credential::require(db, id, Kind::ProviderApiKey, original) {
                Ok(credential) => {
                    versions.insert(
                        id.to_owned(),
                        json!([credential.revision, credential.workspace_id]),
                    );
                    if credential.workspace_id.as_deref() != owner {
                        copies.insert(id.to_owned(), credential);
                    }
                }
                Err(e) if e.code == "credential_unavailable" || e.code == "permission_denied" => {
                    blockers.insert(format!("credential_unavailable:{id}"));
                }
                Err(e) => return Err(e),
            }
        }
        if entry["enabled"] == true {
            for reference in routes(&entry) {
                // A valid destination is not sufficient: the same spelling
                // may select another account or a different wrapper leaf.
                let stable = load_binding(db, original, reference).and_then(|old| {
                    load_binding(db, owner, reference)
                        .map(|new| old.fingerprint() == new.fingerprint())
                });
                if !matches!(stable, Ok(true)) {
                    blockers.insert(format!("target_model_dependency:{reference}"));
                }
            }
        }

        let target_root = root(db, owner, req)?;
        let mut paths = BTreeSet::new();
        paths.extend(path(&source.root, original));
        paths.extend(path(&target_root, owner));
        for owner in references.settings.keys() {
            paths.extend(path(&root(db, owner.as_deref(), req)?, owner.as_deref()));
        }
        for provider in &references.wrappers {
            paths.extend(path(&provider.root, provider.owner.as_deref()));
        }
        // Pin authoritative settings, overrides and provider versions, including unchanged
        // scopes. A new alias, consumer, or edited destination must invalidate the preview.
        let mut facts = Vec::new();
        let mut stmt=db.prepare_cached(
            "SELECT id,version,deleted,ifnull(activation_digest,'') FROM zeek_providers
             UNION ALL SELECT 'settings',version,0,'' FROM zeek_settings
             UNION ALL SELECT workspace_id,version,0,'workspace' FROM zeek_workspace_settings
             UNION ALL SELECT id,configuration_version,location_epoch,canonical_root FROM zeek_workspaces
                WHERE deleted_at IS NULL ORDER BY 1,4"
        )?;
        for fact in stmt.query_map([], |r| {
            Ok(json!([
                r.get::<_, String>(0)?,
                r.get::<_, i64>(1)?,
                r.get::<_, i64>(2)?,
                r.get::<_, String>(3)?
            ]))
        })? {
            facts.push(fact?);
        }
        let fingerprint = digest(&json!({
            "provider":source.snapshot,"target":scope(owner),"epoch":req.epoch,"inventory":facts,
            "sessions":references.sessions,"credentials":versions,"blockers":blockers,"paths":paths,
        }));
        let preview = json!({
            "provider_id":source.id,"source_scope":scope(original),"target_scope":scope(owner),"digest":fingerprint,
            "credential_copies":copies.keys().collect::<Vec<_>>(),
            "session_ids":references.sessions.iter().map(|s|&s["id"]).collect::<Vec<_>>(),
            "configuration_paths":paths,"blockers":blockers,
        });
        let destination = Provider {
            id: target,
            root: target_root,
            owner: owner.map(str::to_owned),
            entry,
            snapshot: Value::Null,
        };
        Ok(Self {
            preview,
            source,
            destination,
            references,
            copies,
        })
    }

    fn authorized(db: &Connection, req: &Call) -> Result<Self> {
        fields(
            &req.body,
            &["write_scope", "preview_digest", "copy_credentials"],
        )?;
        let expected = field(&req.body, "preview_digest")?;
        let plan = Self::build(db, req)?;
        if plan.preview["digest"] != expected {
            return Err(Error::new(
                412,
                "version_conflict",
                "Migration inputs changed. Preview the migration again.",
            ));
        }
        if !plan.references.blockers.is_empty() {
            return Err(conflict("Resolve the listed dependencies first.")
                .details(json!({"dependencies":plan.references.blockers})));
        }
        if req
            .body
            .get("copy_credentials")
            .is_some_and(|v| !v.is_boolean())
            || (!plan.copies.is_empty() && req.body["copy_credentials"] != true)
        {
            return Err(invalid(
                "Explicitly confirm copying credentials to the destination scope.",
            )
            .details(json!({"credential_copies":plan.preview["credential_copies"]})));
        }
        if db
            .prepare_cached(
                "SELECT 1 FROM zeek_operations WHERE status IN ('running','unknown')
             UNION ALL SELECT 1 FROM zeek_processes WHERE status NOT IN ('exited','failed')
             UNION ALL SELECT 1 FROM zeek_jobs WHERE status='running'
             UNION ALL SELECT 1 FROM zeek_runs WHERE status='running' LIMIT 1",
            )?
            .exists([])?
        {
            return Err(conflict("Scope migration requires an idle service.")
                .retryable()
                .details(json!({"reason":"migration_service_busy"})));
        }
        Ok(plan)
    }

    fn commit(
        mut self,
        db: &Connection,
        req: &Call,
        copies: BTreeMap<String, NewCredential>,
    ) -> Result<Reply> {
        if !self.copies.keys().eq(copies.keys()) {
            return Err(changed());
        }
        let mut copied = Vec::new();
        for (previous, copy) in copies {
            if copy.workspace_id != self.destination.owner {
                return Err(changed());
            }
            for pointer in CREDENTIALS {
                if let Some(slot) = self.destination.entry["definition"].pointer_mut(pointer)
                    && *slot == previous
                {
                    *slot = json!(copy.id);
                }
            }
            copied.push(copy.id.clone());
            copy.save(db, req)?;
        }
        let destination = self.destination.write(db, req, false, true)?;
        self.source.write(db, req, true, false)?;
        for provider in self.references.wrappers {
            let authorized = provider.snapshot["enabled"] == true;
            provider.write(db, req, false, authorized)?;
        }
        // References in settings are projected from the same confirmed file batch.
        for change in self.references.sessions {
            let mut patch = Call::new("patchSession");
            patch
                .path
                .insert("session_id".into(), field(&change, "id")?.into());
            patch.epoch = req.epoch.clone();
            patch.now = req.now.clone();
            patch.body = json!({"model_ref":change["model_ref"]});
            patch.version = change["version"].as_i64();
            conversations::handle(db, &patch)?;
        }
        let id = field(&destination, "id")?;
        if destination["enabled"] == true {
            let owner = destination["source"]["scope_id"].as_str();
            for model in destination["definition"]["model_profiles"]
                .as_array()
                .ok_or_else(changed)?
            {
                load_binding(db, owner, &format!("{id}/{}", field(model, "name")?))?;
            }
            for reference in routes(&destination) {
                load_binding(db, owner, reference)?;
            }
        }
        let result = json!({
            "provider":destination,"previous_provider_id":self.preview["provider_id"],
            "updated_session_ids":self.preview["session_ids"],"copied_credential_ids":copied,
        });
        Ok(Reply::json(200, result)
            .version(destination["version"].as_i64().ok_or_else(changed)?)
            .location(format!("/api/v1/providers/{id}")))
    }
}

pub(super) fn preview(db: &Connection, req: &Call) -> Result<Reply> {
    fields(&req.body, &["write_scope"])?;
    Ok(Reply::json(200, Plan::build(db, req)?.preview))
}

pub(crate) async fn stage_migration(store: &Store, req: Call) -> Result<Call> {
    let (mut req, owner, credentials) = store
        .read(move |db| {
            let plan = Plan::authorized(db, &req)?;
            Ok((req, plan.destination.owner, plan.copies))
        })
        .await?;
    let copies = tokio::task::spawn_blocking(move || {
        credentials
            .into_iter()
            .map(|(id, credential)| Ok((id, credential.copy_to(owner.clone())?)))
            .collect::<Result<BTreeMap<_, _>>>()
    })
    .await
    .map_err(|_| Error::unavailable())??;
    // The only credential material here is already bound ciphertext. The entire
    // write intent is protected again before it is stored for crash recovery.
    req.prepared["copies"] = serde_json::to_value(copies)?;
    Ok(req)
}

pub(super) fn commit(db: &Connection, req: &Call) -> Result<Reply> {
    let plan = Plan::authorized(db, req)?;
    plan.commit(
        db,
        req,
        serde_json::from_value(req.prepared["copies"].clone())?,
    )
}

/// Map each authorized configuration scope to its optional settings patch.
/// The empty key denotes the user profile. Only include it when the plan does.
pub(crate) fn rewrites(db: &Connection, req: &Call) -> Result<BTreeMap<String, Option<Value>>> {
    let plan = Plan::authorized(db, req)?;
    let mut changes = BTreeMap::new();
    for provider in [&plan.source, &plan.destination]
        .into_iter()
        .chain(&plan.references.wrappers)
    {
        changes.insert(provider.owner.clone().unwrap_or_default(), None);
    }
    for (owner, (_, body)) in plan.references.settings {
        let previous = if let Some(ws) = owner.as_deref() {
            let raw: String = db.query_row(
                "SELECT body FROM zeek_workspace_settings WHERE workspace_id=?",
                [ws],
                |r| r.get(0),
            )?;
            serde_json::from_str(&raw)?
        } else {
            crate::settings::read(db)?
        };
        let mut patch = json!({});
        for (key, name) in [
            ("default_model_ref", None),
            ("model_ref", None),
            ("pipeline", Some("intent_model_ref")),
            ("context", Some("summary_model_ref")),
            ("memory", Some("extraction_model_ref")),
            ("memory", Some("embedding_provider_ref")),
        ] {
            if let Some(field) = name {
                if previous[key][field] != body[key][field] {
                    patch[key][field] = body[key][field].clone();
                }
            } else if previous[key] != body[key] {
                patch[key] = body[key].clone();
            }
        }
        changes.insert(owner.unwrap_or_default(), Some(patch));
    }
    Ok(changes)
}
