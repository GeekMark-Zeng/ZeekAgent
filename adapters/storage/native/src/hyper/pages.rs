use super::*;
use crate::cursor::Signing;
use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD};
use sha2::{Digest, Sha256};
pub(super) fn query<'a>(req: &'a Call, name: &str) -> Option<&'a str> {
    req.query.get(name).map(String::as_str)
}
pub(super) fn flag(req: &Call, key: &str) -> Result<bool> {
    Ok(crate::conversations::pages::flag(req, key)?.unwrap_or(false))
}
/// Bind the cursor to the normalized query, epoch and ordered row identities.
/// A mutation that invalidates the selection requires a fresh first page.
pub(super) fn page(db: &Connection, req: &Call, mut data: Vec<Value>) -> Result<Value> {
    if query(req, "limit") == Some("0") && req.operation == "listHyperNotifications" {
        return Ok(json!({"items":[],"next_cursor":null}));
    }
    let size = query(req, "limit")
        .unwrap_or("50")
        .parse::<usize>()
        .ok()
        .filter(|n| *n > 0 && *n <= 200)
        .ok_or_else(|| invalid("page_size"))?;
    let mut params = req.query.clone();
    params.remove("cursor");
    params.remove("limit");
    let ids = data
        .iter()
        .map(|row| {
            (
                &row["id"],
                &row["session_id"],
                &row["version"],
                &row["semantic_revision"],
                &row["state"],
                &row["digest"],
                &row["process_id"],
                &row["task_id"],
                &row["snapshot_id"],
            )
        })
        .collect::<Vec<_>>();
    let signing = Signing::load(db)?;
    let signature = URL_SAFE_NO_PAD.encode(Sha256::digest(serde_json::to_vec(&(
        &req.operation,
        &req.path,
        &params,
        ids,
    ))?));
    let expired = || Error::new(410, "snapshot_expired", "The original list has changed.");
    let (start, size) = if let Some(cursor) = query(req, "cursor") {
        let decoded = signing.verify(cursor, expired)?;
        if decoded["h"] != signature {
            return Err(expired());
        }
        let size = if query(req, "limit").is_some() {
            size
        } else {
            decoded["n"].as_u64().ok_or_else(expired)? as usize
        };
        (
            decoded["i"]
                .as_u64()
                .and_then(|n| usize::try_from(n).ok())
                .filter(|n| *n < data.len())
                .ok_or_else(expired)?,
            size,
        )
    } else {
        (0, size)
    };
    let end = data.len().min(start + size);
    let cursor = if end < data.len() {
        Some(signing.sign(&json!({"v":1,"epoch":signing.epoch,"h":signature,"i":end,"n":size}))?)
    } else {
        None
    };
    let selected = data.drain(start..end).collect();
    let mut page = json!({"next_cursor":cursor});
    page["items"] = Value::Array(selected);
    Ok(page)
}
