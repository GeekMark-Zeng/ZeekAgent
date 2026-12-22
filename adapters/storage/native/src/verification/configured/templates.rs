//! Verification templates have their own pins. They are not mentions, task
//! grants or user-provided replacement prompts.
use super::*;

const FIELD: &str = "verification_templates";

fn authorized(db: &Connection, frozen: &Value, reference: &str) -> Result<Option<Value>> {
    let policy = &frozen["agent_binding"]["definition"]["delegation"];
    if policy["enabled"] != true {
        return Ok(None);
    }
    let mut matches = policy["template_refs"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .filter(|v| *v == reference || v.rsplit(':').next() == Some(reference));
    let Some(target) = matches.next() else {
        return Ok(None);
    };
    if matches.next().is_some() {
        return Ok(None);
    }
    let owner = frozen["workspace_id"].as_str();
    let binding = match configuration::bind_template(db, owner, target) {
        Ok(binding) => binding,
        Err(err) if (400..500).contains(&err.status) => return Ok(None),
        Err(err) => return Err(err),
    };
    if binding["definition"]["model_ref"].is_string()
        && binding["definition"]["model_ref"] != frozen["model_ref"]
    {
        return Ok(None);
    }
    Ok(Some(binding))
}

pub(crate) fn freeze(db: &Connection, frozen: &mut Value) -> Result<()> {
    if frozen["workspace_id"].is_null() || !effective::enabled(frozen) {
        return Ok(());
    }
    let mut pins = BTreeMap::new();
    for rule in declarations(frozen)?.values() {
        if rule["enabled"] == false || rule["executor"] == "command" {
            continue;
        }
        if let Some(reference) = rule["template_ref"].as_str()
            && !pins.contains_key(reference)
            && let Some(approved) = authorized(db, frozen, reference)?
        {
            pins.insert(reference.to_owned(), digest(&approved));
        }
    }
    if !pins.is_empty() {
        frozen[FIELD] = json!(pins);
    }
    Ok(())
}

pub(super) fn resolve(db: &Connection, frozen: &Value, reference: &str) -> Result<Option<Value>> {
    let Some(expected) = frozen[FIELD][reference].as_str() else {
        return Ok(None);
    };
    Ok(authorized(db, frozen, reference)?.filter(|binding| digest(binding) == expected))
}

pub(crate) fn verify(db: &Connection, frozen: &Value) -> Result<()> {
    if let Some(record) = frozen.get(FIELD) {
        for reference in record
            .as_object()
            .filter(|v| v.len() <= 32)
            .ok_or_else(conflict)?
            .keys()
        {
            if resolve(db, frozen, reference)?.is_none() {
                return Err(conflict());
            }
        }
    }
    Ok(())
}

pub(super) fn retain(next: &mut Value, source: &Value, native: bool) {
    let Some(mut pins) = next.as_object_mut().and_then(|obj| obj.remove(FIELD)) else {
        return;
    };
    if native && let Some(items) = pins.as_object_mut() {
        items.retain(|name, identity| source[FIELD][name.as_str()] == *identity);
        if !items.is_empty() {
            next[FIELD] = pins;
        }
    }
}

#[test]
fn a_legacy_or_missing_pin_does_not_inherit_today_s_template_authorization() {
    let current = json!({"verification_templates":{"allowed":"one","changed":"new","extra":"two"}});
    let source = json!({"verification_templates":{"allowed":"one","changed":"old"}});
    let mut legacy = current.clone();
    retain(&mut legacy, &source, false);
    assert!(legacy.get(FIELD).is_none());
    let mut native = current.clone();
    retain(&mut native, &source, true);
    assert_eq!(native[FIELD], json!({"allowed":"one"}));
    let mut missing = current;
    retain(&mut missing, &json!({}), true);
    assert!(missing.get(FIELD).is_none());
}
