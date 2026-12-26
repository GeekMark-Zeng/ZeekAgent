//! Each handoff retains one flat proof per retired generation. Directory
//! names come only from stripping the fixed suffix on the physical target.
use super::*;

pub(super) fn inherited(report: &Value) -> Result<&[Value]> {
    match report["origin"].get("ancestors") {
        None => Ok(&[]),
        Some(records) => records.as_array().map(Vec::as_slice).ok_or_else(denied),
    }
}

pub(super) fn predecessors(db: &Connection) -> Result<Vec<Value>> {
    let Some(summary) = super::super::marker(db)? else {
        return Ok(vec![]);
    };
    if summary["stage"] != "activated" {
        return Err(denied());
    }
    let report = &summary["review"];
    let Some(fence) = report.get("owner_fence") else {
        return Ok(vec![]);
    };
    let origin = &report["origin"];
    let mut first = json!({
        "owner_fence":fence,
        "source_identity":text(origin, "source_identity")?,
        "source_epoch":text(origin, "source_epoch")?,
        "source_contents":text(origin, "source_contents")?
    });
    if origin.get("retired_stamp").is_some() {
        first["retired_stamp"] = json!(text(origin, "retired_stamp")?);
    }
    let mut chain = vec![first];
    chain.extend_from_slice(inherited(report)?);
    Ok(chain)
}

pub(super) fn pin(db: &Connection, root: &Path, offline: bool) -> Result<Vec<File>> {
    let mut directory = root.to_owned();
    let mut epoch: String =
        db.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
            r.get(0)
        })?;
    let mut epochs = BTreeSet::from([epoch.clone()]);
    let mut pins = Vec::new();
    let chain = predecessors(db)?;
    if !chain.is_empty() {
        let summary = super::super::marker(db)?.ok_or_else(denied)?;
        bind(db, root, &summary["review"])?;
    }
    for item in chain {
        directory = parent(&directory)?;
        epoch = text(&item, "source_epoch")?.to_owned();
        if !epochs.insert(epoch.clone()) {
            return Err(denied());
        }
        let marker = cutover::fence(&directory, text(&item, "owner_fence")?, false)?;
        let file = pin_source(&directory, &item)?;
        super::super::closed(&directory)?;
        // Early v1 reviews have the complete content digest but no fast
        // stamp. Verify the full inventory on every start for those owners.
        if offline || item.get("retired_stamp").is_none() {
            if !profile::plain(&directory.join("service.lock"), false)? {
                return Err(denied());
            }
            pins.push(profile::service_lock(&directory)?);
            let content = super::super::inventory_of(&directory, true)?;
            if item["source_contents"] != hash(serde_json::to_vec(&content)?) {
                return Err(denied());
            }
        }
        pins.extend([marker, file]);
    }
    pins.extend(cutover::pin_previous(db, &directory, &epoch, offline)?);
    Ok(pins)
}
