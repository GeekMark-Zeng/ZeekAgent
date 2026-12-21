//! Resolve routing keys in their original scope before deciding which consumers move.
use std::collections::{BTreeMap, BTreeSet};

use rusqlite::Connection;
use serde_json::{Value, json};

use super::{access::selector, catalog::Provider, changed, conflict, field};
use crate::{Result, settings};

#[derive(Default)]
pub(super) struct References {
    pub blockers: BTreeSet<String>,
    pub sessions: Vec<Value>,
    pub settings: BTreeMap<Option<String>, (i64, Value)>,
    pub wrappers: Vec<Provider>,
}

struct Resolver {
    aliases: BTreeMap<Option<String>, BTreeMap<String, String>>,
    source: String,
}

impl Resolver {
    fn matches(&self, reference: &str, owner: &Option<String>) -> bool {
        let key = reference.split_once('/').map_or(reference, |v| v.0);
        let Ok(name) = selector(key) else {
            return false;
        };
        let explicit = self.aliases.get(owner).and_then(|m| m.get(&name));
        let resolved = explicit.or_else(|| self.aliases.get(&None).and_then(|m| m.get(&name)));
        resolved == Some(&self.source)
    }

    fn frozen(&self, value: &Value, owner: &Option<String>) -> bool {
        match value {
            Value::Object(obj) => obj.iter().any(|(key, v)| match key.as_str() {
                "provider_resource_id" | "provider_id" => v == &self.source,
                "model_ref" | "embedding_provider_ref" => {
                    v.as_str().is_some_and(|s| self.matches(s, owner))
                }
                _ => self.frozen(v, owner),
            }),
            Value::Array(items) => items.iter().any(|v| self.frozen(v, owner)),
            _ => false,
        }
    }
}

pub(super) struct Target<'a> {
    pub owner: Option<&'a str>,
    pub id: &'a str,
}

impl References {
    pub fn inspect(db: &Connection, source: &Provider, target: Option<Target<'_>>) -> Result<Self> {
        let mut providers = Vec::new();
        let mut resolver = Resolver {
            aliases: BTreeMap::new(),
            source: source.id.clone(),
        };
        let mut statement=db.prepare_cached(
            "SELECT id FROM zeek_providers WHERE deleted=0 AND
             (workspace_id IS NULL OR workspace_id IN (SELECT id FROM zeek_workspaces WHERE deleted_at IS NULL))
             ORDER BY id"
        )?;
        for id in statement.query_map([], |r| r.get::<_, String>(0))? {
            let provider = Provider::load(db, &id?)?;
            for key in provider.aliases()? {
                if resolver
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
        let mut pending=db.prepare_cached(
            "SELECT 'job:'||id,payload_json,json_extract(payload_json,'$.workspace_id') FROM zeek_jobs
               WHERE status NOT IN ('succeeded','failed','cancelled')
             UNION ALL
             SELECT 'run:'||r.id,c.snapshot_json,s.workspace_id FROM zeek_runs r
               JOIN zeek_config_snapshots c ON r.config_snapshot_id=c.id JOIN zeek_sessions s ON r.session_id=s.id
               WHERE r.status NOT IN ('succeeded','failed','cancelled')"
        )?;
        let mut rows = pending.query([])?;
        while let Some(row) = rows.next()? {
            let data: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
            if resolver.frozen(&data, &row.get(2)?) {
                result.blockers.insert(row.get(0)?);
            }
        }

        let mut update = |slot: &mut Value, owner: &Option<String>, label: String| -> bool {
            let Some(reference) = slot.as_str().filter(|text| resolver.matches(text, owner)) else {
                return false;
            };
            if let Some(current) = &target
                && (current.owner.is_none() || current.owner == owner.as_deref())
            {
                let suffix = reference.find('/').map_or("", |index| &reference[index..]);
                *slot = json!(format!("{}{suffix}", current.id));
                true
            } else {
                result.blockers.insert(label);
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
        Ok(result)
    }
}

pub(super) fn require_unused(db: &Connection, provider: &Provider) -> Result<()> {
    crate::workflows::require_unused(db, "provider", &provider.id)?;
    let references = References::inspect(db, provider, None)?;
    if !references.blockers.is_empty() {
        return Err(conflict("Current resources still reference this provider.")
            .details(json!({"dependencies":references.blockers})));
    }
    Ok(())
}
