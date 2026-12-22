//! Resolve routing keys in their original scope before deciding which consumers move.
use std::collections::{BTreeMap, BTreeSet};

use rusqlite::Connection;
use serde_json::{Value, json};

use super::{
    access::{decoded, id_collision},
    catalog::Provider,
    changed, conflict, field,
};
use crate::{Result, settings};

#[derive(Default)]
pub(super) struct References {
    pub blockers: BTreeSet<String>,
    pub sessions: Vec<Value>,
    pub settings: BTreeMap<Option<String>, (i64, Value)>,
    pub wrappers: Vec<Provider>,
}

#[derive(Default, Clone)]
struct Layers {
    aliases: BTreeMap<Option<String>, BTreeMap<String, String>>,
}

#[derive(PartialEq)]
enum Lookup<'a> {
    Unique(Option<&'a str>),
    Ambiguous([Option<&'a str>; 4]),
}

impl Layers {
    fn get(&self, owner: &Option<String>, key: &str) -> Option<&str> {
        self.aliases.get(owner)?.get(key).map(String::as_str)
    }

    fn lookup(&self, owner: &Option<String>, key: &str, name: Option<&str>) -> Lookup<'_> {
        let literal = (Some(key) != name).then(|| self.get(owner, key)).flatten();
        let user_literal = (Some(key) != name).then(|| self.get(&None, key)).flatten();
        let local = name.and_then(|name| self.get(owner, name));
        let user = name.and_then(|name| self.get(&None, name));
        if literal.is_some()
            || user_literal.is_some()
            || matches!((name, user, local), (Some(key), Some(a), Some(b)) if id_collision(key,a,b))
        {
            return Lookup::Ambiguous([local, user, literal, user_literal]);
        }
        Lookup::Unique(local.or(user))
    }
}

#[derive(PartialEq)]
enum Impact {
    Unchanged,
    Move,
    Block,
}

struct Resolver<'a> {
    before: Layers,
    after: Layers,
    source: &'a str,
    target: Option<Target<'a>>,
}

impl Resolver<'_> {
    /// A project can select a user agent by ID even when its name is
    /// shadowed. Resolve the agent's model in the caller's visible layers.
    fn agents(&self, db: &Connection, blockers: &mut BTreeSet<String>) -> Result<()> {
        let projects = self
            .before
            .aliases
            .keys()
            .chain(self.after.aliases.keys())
            .filter(|id| id.is_some())
            .collect::<BTreeSet<_>>();
        let mut agents = db.prepare_cached(
            "SELECT id,nullif(owner,''),json_extract(snapshot_json,'$.definition.model_ref')
             FROM zeek_config_resources WHERE kind='agent' AND deleted=0 AND blocked=0
               AND enabled_override IS NOT 0 AND json_extract(snapshot_json,'$.enabled')=1
               AND json_type(snapshot_json,'$.definition.model_ref')='text'
               AND (owner='' OR owner IN (SELECT id FROM zeek_workspaces WHERE deleted_at IS NULL))"
        )?;
        let mut rows = agents.query([])?;
        while let Some(row) = rows.next()? {
            let owner: Option<String> = row.get(1)?;
            let reference: String = row.get(2)?;
            if self.impact(&reference, &owner) != Impact::Unchanged
                || owner.is_none()
                    && projects
                        .iter()
                        .any(|scope| self.impact(&reference, scope) != Impact::Unchanged)
            {
                blockers.insert(format!("agent:{}", row.get::<_, String>(0)?));
            }
        }
        Ok(())
    }

    fn dependencies(&self, provider: &Provider, blockers: &mut BTreeSet<String>) {
        let Some(target) = self.target else { return };
        let owner = target.owner.map(String::from);
        for reference in super::migration::routes(&provider.entry) {
            let Some((key, _)) = reference.split_once('/') else {
                continue;
            };
            let name = decoded(key).ok();
            let old = self.before.lookup(&provider.owner, key, name.as_deref());
            let new = self.after.lookup(&owner, key, name.as_deref());
            if old != new || matches!(new, Lookup::Ambiguous(_)) {
                blockers.insert(format!("target_model_dependency:{reference}"));
            }
        }
    }

    /// Resolve both the old and the proposed catalog before touching a
    /// reference. Removing a collision can redirect a previously blocked alias.
    fn impact(&self, reference: &str, owner: &Option<String>) -> Impact {
        let key = reference.split_once('/').map_or(reference, |v| v.0);
        let name = decoded(key).ok();
        let before = self.before.lookup(owner, key, name.as_deref());
        let after = self.after.lookup(owner, key, name.as_deref());
        if before == after {
            return Impact::Unchanged;
        }
        if let Some(target) = &self.target
            && target.id != self.source
            && before == Lookup::Unique(Some(self.source))
            && !matches!(after, Lookup::Ambiguous(_))
            && self.after.lookup(owner, target.id, Some(target.id))
                == Lookup::Unique(Some(target.id))
        {
            return Impact::Move;
        }
        Impact::Block
    }

    fn frozen(&self, value: &Value, owner: &Option<String>) -> bool {
        match value {
            Value::Object(obj) => obj.iter().any(|(key, v)| match key.as_str() {
                "provider_resource_id" | "provider_id" | "model_source_id" => {
                    v == self.source && self.target.as_ref().is_none_or(|t| t.id != self.source)
                }
                "model_ref" | "embedding_provider_ref" => v
                    .as_str()
                    .is_some_and(|s| self.impact(s, owner) != Impact::Unchanged),
                _ => self.frozen(v, owner),
            }),
            Value::Array(items) => items.iter().any(|v| self.frozen(v, owner)),
            _ => false,
        }
    }
}

#[derive(Clone, Copy)]
pub(super) struct Target<'a> {
    pub owner: Option<&'a str>,
    pub id: &'a str,
}

impl References {
    pub fn inspect(db: &Connection, source: &Provider, target: Option<Target<'_>>) -> Result<Self> {
        let mut providers = Vec::new();
        let mut before = Layers::default();
        let mut statement=db.prepare_cached(
            "SELECT id FROM zeek_providers WHERE deleted=0 AND
             (workspace_id IS NULL OR workspace_id IN (SELECT id FROM zeek_workspaces WHERE deleted_at IS NULL))
             ORDER BY id"
        )?;
        for id in statement.query_map([], |r| r.get::<_, String>(0))? {
            let provider = Provider::load(db, &id?)?;
            for key in provider.aliases()? {
                if before
                    .aliases
                    .entry(provider.owner.clone())
                    .or_default()
                    .insert(key.into(), provider.id.clone())
                    .is_some()
                {
                    return Err(conflict("A provider reference is ambiguous."));
                }
            }
            providers.push(provider);
        }
        let mut result = Self::default();
        let mut after = before.clone();
        let current = after.aliases.get_mut(&source.owner).ok_or_else(changed)?;
        current.retain(|_, id| id != &source.id);
        if let Some(destination) = target {
            let keys = after
                .aliases
                .entry(destination.owner.map(String::from))
                .or_default();
            let mut aliases = source.aliases()?;
            aliases.remove(source.id.as_str());
            aliases.insert(destination.id);
            for key in aliases {
                if keys.insert(key.to_owned(), destination.id.into()).is_some() {
                    result.blockers.insert("target_alias_conflict".into());
                }
            }
        }
        let resolver = Resolver {
            before,
            after,
            source: &source.id,
            target,
        };
        resolver.dependencies(source, &mut result.blockers);
        resolver.agents(db, &mut result.blockers)?;
        if target.is_some_and(|destination| destination.id != source.id) {
            let mut workflows = db.prepare_cached(
                "SELECT u.version_id FROM zeek_workflow_uses u
                 JOIN zeek_workflow_versions v ON v.id=u.version_id
                 JOIN zeek_workflows w ON w.id=v.workflow_id
                 WHERE u.kind='provider' AND u.resource_id=? AND w.deleted=0",
            )?;
            for item in workflows.query_map([&source.id], |row| row.get::<_, String>(0))? {
                result.blockers.insert(format!("workflow:{}", item?));
            }
        }
        let mut pending=db.prepare_cached(
            "SELECT 'job:'||id,payload_json,json_extract(payload_json,'$.workspace_id') FROM zeek_jobs
               WHERE status NOT IN ('succeeded','failed','cancelled')
             UNION ALL
             SELECT 'run:'||r.id,c.snapshot_json,s.workspace_id FROM zeek_runs r
               JOIN zeek_config_snapshots c ON r.config_snapshot_id=c.id JOIN zeek_sessions s ON r.session_id=s.id
               WHERE r.status NOT IN ('succeeded','failed','cancelled')
             UNION ALL
             SELECT 'task:'||d.id,json_object(
                'model_source_id',json_extract(c.snapshot_json,'$.model_source_id'),
                'model_ref',json_extract(c.snapshot_json,'$.model_ref'),
                'fallback_bindings',json_extract(c.snapshot_json,'$.fallback_bindings')
             ),d.workspace_id FROM zeek_delegations d
               JOIN zeek_runs r ON r.id=d.run_id
               JOIN zeek_config_snapshots c ON r.config_snapshot_id=c.id
               WHERE d.status NOT IN ('accepted','cancelled')"
        )?;
        let mut rows = pending.query([])?;
        while let Some(row) = rows.next()? {
            let data: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
            if resolver.frozen(&data, &row.get(2)?) {
                result.blockers.insert(row.get(0)?);
            }
        }

        let mut blocked = BTreeSet::new();
        let mut update = |slot: &mut Value, owner: &Option<String>, label: String| -> bool {
            let Some(reference) = slot.as_str() else {
                return false;
            };
            let impact = resolver.impact(reference, owner);
            if impact == Impact::Unchanged {
                return false;
            }
            if let Some(current) = target
                && impact == Impact::Move
            {
                let suffix = reference.find('/').map_or("", |index| &reference[index..]);
                *slot = json!(format!("{}{suffix}", current.id));
                true
            } else {
                blocked.insert(label);
                false
            }
        };

        let mut sessions = db.prepare_cached(
            "SELECT id,workspace_id,version,model_ref FROM zeek_sessions
             WHERE deleted_at IS NULL AND model_ref IS NOT NULL ORDER BY id",
        )?;
        let mut rows = sessions.query([])?;
        while let Some(row) = rows.next()? {
            let id: String = row.get(0)?;
            let mut reference = json!(row.get::<_, String>(3)?);
            if update(&mut reference, &row.get(1)?, format!("session:{id}")) {
                result
                    .sessions
                    .push(json!({"id":id,"version":row.get::<_,i64>(2)?,"model_ref":reference}));
            }
        }

        let global = settings::read(db)?;
        // A changed user default is already reported once by its own scope.
        // Only a project-specific change can affect an otherwise stable default.
        let inherited = global["default_model_ref"]
            .as_str()
            .filter(|reference| resolver.impact(reference, &None) == Impact::Unchanged)
            .map(str::to_owned);
        let mut scopes = vec![(
            None,
            global["version"].as_i64().ok_or_else(changed)?,
            global,
        )];
        let mut configured = db.prepare_cached(
            "SELECT workspace_id,version,body FROM zeek_workspace_settings
             WHERE workspace_id IN (SELECT id FROM zeek_workspaces WHERE deleted_at IS NULL)",
        )?;
        let mut rows = configured.query([])?;
        while let Some(row) = rows.next()? {
            scopes.push((
                Some(row.get::<_, String>(0)?),
                row.get(1)?,
                serde_json::from_str(&row.get::<_, String>(2)?)?,
            ));
        }
        for (owner, version, mut body) in scopes {
            let label = format!("configuration:{}", owner.as_deref().unwrap_or("user"));
            let mut changed = false;
            if owner.is_some()
                && body["model_ref"].is_null()
                && let Some(reference) = inherited.as_deref()
                && resolver.impact(reference, &owner) != Impact::Unchanged
            {
                // Do not install a new override for an inherited selection.
                // The user can bind an explicit provider before the move.
                result.blockers.insert(label.clone());
            }
            for pointer in [
                "/default_model_ref",
                "/model_ref",
                "/pipeline/intent_model_ref",
                "/context/summary_model_ref",
                "/memory/extraction_model_ref",
                "/memory/embedding_provider_ref",
            ] {
                if let Some(value) = body.pointer_mut(pointer) {
                    changed |= update(value, &owner, label.clone());
                }
            }
            if changed {
                result.settings.insert(owner, (version, body));
            }
        }

        for mut provider in providers {
            if provider.id == source.id {
                continue;
            }
            let owner = &provider.owner;
            let raw = &mut provider.entry["definition"];
            let name = field(raw, "name")?.to_owned();
            let label = owner.as_deref().unwrap_or("user");
            let mut changed = false;
            if let Some(items) = raw["fallback_model_refs"].as_array_mut() {
                for item in items {
                    changed |= update(item, owner, format!("fallback:{label}:{name}"));
                }
            }
            if let Some(items) = raw
                .pointer_mut("/kalibr/paths")
                .and_then(Value::as_object_mut)
            {
                for item in items.values_mut() {
                    changed |= update(item, owner, format!("wrapper:{label}:{name}"));
                }
            }
            if let Some(item) = raw.pointer_mut("/spendguard/model_ref") {
                changed |= update(item, owner, format!("wrapper:{label}:{name}"));
            }
            if changed {
                result.wrappers.push(provider);
            }
        }
        result.blockers.extend(blocked);
        Ok(result)
    }
}

pub(super) fn require_unused(db: &Connection, provider: &Provider) -> Result<()> {
    crate::workflows::require_unused(db, "provider", &provider.id)?;
    require_stable(db, provider, None)
}

pub(super) fn require_safe_rename(db: &Connection, provider: &Provider) -> Result<()> {
    require_stable(
        db,
        provider,
        Some(Target {
            owner: provider.owner.as_deref(),
            id: &provider.id,
        }),
    )
}

fn require_stable(db: &Connection, provider: &Provider, target: Option<Target<'_>>) -> Result<()> {
    let references = References::inspect(db, provider, target)?;
    if !references.blockers.is_empty() {
        return Err(conflict("Current resources still reference this provider.")
            .details(json!({"dependencies":references.blockers})));
    }
    Ok(())
}
