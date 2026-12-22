//! Decode a historical coordinator choice without consulting a live provider.
//! A missing owner on an explicit choice is preserved for reselection.
use super::*;

pub(in crate::hyper) const COORDINATOR_SETTING: &str = "hyperagent.coordinator_model";

pub(in crate::hyper) struct Original {
    version: i64,
    pub(super) pin: Option<Explicit>,
    enabled: bool,
    dispatch: bool,
    ceiling: i64,
}

fn bad() -> Error {
    invalid("coordinator_model")
}

#[derive(serde::Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Previous {
    model_ref: Option<String>,
    provider_id: Option<String>,
    enabled: bool,
    dispatch_enabled: bool,
    activation_epoch: i64,
    max_active_work_items: i64,
}

impl Default for Previous {
    fn default() -> Self {
        Self {
            model_ref: None,
            provider_id: None,
            enabled: true,
            dispatch_enabled: false,
            activation_epoch: 1,
            max_active_work_items: 5,
        }
    }
}

impl Original {
    pub(in crate::hyper) fn read(row: &Value) -> Result<Self> {
        let doc = match &row["value_json"] {
            Value::String(data) => zeekagent_domain::strict_json(data).map_err(|_| bad())?,
            value => value.clone(),
        };
        if !doc.is_object() {
            return Err(bad());
        }
        let saved: Previous = serde_json::from_value(doc).map_err(|_| bad())?;
        if saved.max_active_work_items <= 0
            || saved.activation_epoch <= 0
            || saved
                .provider_id
                .as_deref()
                .is_some_and(|id| id.trim().is_empty() || id.chars().any(char::is_control))
        {
            return Err(bad());
        }
        let pin = match (saved.model_ref, saved.provider_id) {
            (None, None) => None,
            (Some(model_ref), provider_id) => {
                if model_ref.chars().any(char::is_control)
                    || !model_ref.split_once('/').is_some_and(|(provider, model)| {
                        !provider.trim().is_empty() && !model.trim().is_empty()
                    })
                {
                    return Err(bad());
                }
                Some(Explicit {
                    model_ref,
                    provider_id,
                })
            }
            _ => return Err(bad()),
        };
        let version = row["version"]
            .as_i64()
            .filter(|v| (1..i64::MAX).contains(v))
            .ok_or_else(bad)?;
        Ok(Self {
            version,
            pin,
            ceiling: saved.max_active_work_items,
            enabled: saved.enabled,
            dispatch: saved.dispatch_enabled,
        })
    }

    /// Only the authenticated, pre-upgrade revision determines whether a
    /// missing choice meant implicit coordination. Dispatch was always opt-in.
    pub(in crate::hyper) fn from_source(db: &Connection, saved: Option<Self>) -> Result<Self> {
        let source: String = db.query_row(
            "SELECT json_extract(manifest_json,'$.source_revision') FROM zeek_history_transfer WHERE id=1",
            [],
            |row| row.get(0),
        )?;
        let existing = match source
            .strip_prefix("current-")
            .and_then(|v| v.parse::<u32>().ok())
        {
            Some(10 | 11) => false,
            Some(12..=26) => true,
            _ => return Err(bad()),
        };
        match saved {
            Some(s) if !existing && (s.enabled || s.dispatch || s.pin.is_some()) => Err(bad()),
            Some(s) => Ok(s),
            None => Ok(Self {
                version: 1,
                pin: None,
                ceiling: Previous::default().max_active_work_items,
                enabled: existing,
                dispatch: false,
            }),
        }
    }

    pub(in crate::hyper) fn install(&self, db: &Connection) -> Result<()> {
        let stored = self.pin.as_ref().map(Explicit::encode).transpose()?;
        db.execute(
            "UPDATE zeek_hyper_config SET version=?,enabled=?,dispatch_enabled=?,ceiling=?,model_ref=? WHERE id=1",
            params![self.version, self.enabled, self.dispatch, self.ceiling, stored],
        )?;
        Ok(())
    }

    pub(in crate::hyper) fn confirm(&self, db: &Connection) -> Result<()> {
        let stored: Option<String> = db.query_row(
            "SELECT model_ref FROM zeek_hyper_config
             WHERE id=1 AND version=? AND enabled=? AND dispatch_enabled=? AND ceiling=?",
            params![self.version, self.enabled, self.dispatch, self.ceiling],
            |r| r.get(0),
        )?;
        let matches = match (stored.as_deref(), self.pin.as_ref()) {
            (None, None) => true,
            (Some(text), Some(pin)) => match text.strip_prefix(PIN_FORMAT) {
                Some(data) => Explicit::decode(data)? == *pin,
                // Early projections kept only the reference. The matching
                // source row above still supplies the sole possible owner.
                None => text == pin.model_ref,
            },
            _ => false,
        };
        if !matches {
            return Err(bad());
        }
        Ok(())
    }
}
