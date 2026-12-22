//! Source capture never invokes a tool or reads media bytes. The historical
//! window and the compression picker use the same visibility boundary.
use super::*;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use zeekagent_context::estimate;
use zeekagent_models::Message;

/// Rows of zeek_message_versions are immutable. Compare membership and the
/// selected version identity as well as the surrounding turn and actor. This
/// makes the writer check independent of tool output size.
pub(crate) fn frontier(db: &Connection, session: &str, epoch: u64) -> Result<String> {
    let mut q=db.prepare_cached("SELECT json_array(l.ordinal,l.link_seq,l.inherited_from,l.context_visible,
        m.id,m.role,m.owner_session_id,m.turn_id,m.invocation_id,i.parent_id,t.status,
        v.search_id,v.version,CASE WHEN l.frozen_version IS NULL THEN m.content_digest END,
        CASE WHEN l.frozen_version IS NULL THEN m.status END)
        FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
        LEFT JOIN zeek_turns t ON t.id=m.turn_id AND t.session_id=m.owner_session_id
        LEFT JOIN zeek_invocations i ON i.id=m.invocation_id
        LEFT JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(l.frozen_version,m.version)
        WHERE l.session_id=? AND l.context_epoch=? ORDER BY l.ordinal")?;
    let mut rows = q.query(params![session, epoch])?;
    let mut hash = Sha256::new();
    while let Some(row) = rows.next()? {
        hash.update(row.get_ref(0)?.as_str().map_err(|_| Error::unavailable())?);
        hash.update(b"\n");
    }
    Ok(format!("sha256:{:x}", hash.finalize()))
}

pub(super) struct Item {
    pub id: String,
    pub version: u64,
    pub digest: String,
    pub user: Option<String>,
    pub tokens: u64,
    pub quote: Value,
    pub group: Option<usize>,
    role: String,
    turn: Option<String>,
    actor: Option<String>,
    done: bool,
}

impl Item {
    pub fn source(&self) -> Value {
        json!({"id":self.id,"version":self.version,"digest":self.digest})
    }
    fn links(&self, kind: &str) -> Option<BTreeMap<&str, Option<&str>>> {
        let mut names = BTreeMap::new();
        for block in self.quote["content"].as_array()? {
            if block["type"] != kind {
                continue;
            }
            let id = block["tool_call_id"].as_str()?;
            let name = block["tool_name"].as_str();
            if id.trim().is_empty()
                || name.is_some_and(|v| v.trim().is_empty())
                || (kind == "tool_call" && name.is_none())
                || names.insert(id, name).is_some()
            {
                return None;
            }
        }
        Some(names)
    }
}

fn source(raw: Value, done: bool) -> Result<Item> {
    let field = |k: &str| raw[k].as_str().map(str::to_owned).ok_or_else(changed);
    let id = field("id")?;
    let role = field("role")?;
    let digest = field("content_digest")?;
    if digest != conversations::digest(&raw["content_blocks"])? {
        return Err(changed());
    }
    let mut text = Vec::new();
    let mut content = Vec::new();
    let mut extra = 0u64;
    for block in raw["content_blocks"].as_array().ok_or_else(changed)? {
        let kind = &block["type"];
        match kind.as_str() {
            Some("text" | "tool_result") => {
                let t = block["text"].as_str().unwrap_or_default();
                text.push(t);
                if kind == "tool_result" {
                    content.push(
                        json!({"type":kind,"text":t,"tool_call_id":block["tool_call_id"],
                         "tool_name":block["tool_name"],"failed":block["data"]["failed"]==true}),
                    );
                } else {
                    content.push(json!({"type":kind,"text":t}));
                }
            }
            Some("image" | "artifact") => {
                let reference = block["artifact_id"].as_str().ok_or_else(changed)?;
                content.push(json!({"type":kind,"artifact_id":reference}));
                extra = extra.saturating_add(if kind == "image" { 1024 } else { 24 });
            }
            Some("tool_call") => {
                let arguments = block["text"]
                    .as_str()
                    .map(Value::from)
                    .unwrap_or_else(|| block["data"].clone());
                let quoted = json!({"type":kind,"tool_call_id":block["tool_call_id"],
                    "tool_name":block["tool_name"],"arguments":arguments});
                extra =
                    extra.saturating_add(estimate(&Message::RuntimeContext(quoted.to_string())));
                content.push(quoted);
            }
            // Internal traces and opaque continuations never enter summary text.
            _ => (),
        }
    }
    let combined = text.join("\n");
    let tokens = estimate(&Message::RuntimeContext(combined.clone())).saturating_add(extra);
    let user = (role == "user").then_some(combined);
    Ok(Item {
        quote: json!({"id":id,"role":role,"content":content}),
        role,
        id,
        version: raw["version"].as_u64().ok_or_else(changed)?,
        digest,
        user,
        tokens,
        group: None,
        turn: raw["turn_id"].as_str().map(str::to_owned),
        actor: raw["invocation_id"].as_str().map(str::to_owned),
        done: done && !content.is_empty() && raw["status"] == "completed",
    })
}

/// Mark atomic exchanges independently. A dangling earlier proposal must
/// neither masquerade as a success nor hide a later, unrelated result.
fn mark(items: &mut [Item]) {
    let end = items.iter().rposition(|i| i.role == "user").unwrap_or(0);
    let mut i = 0;
    while i < end {
        let owner = &items[i];
        if !owner.done || owner.role == "tool" {
            i += 1;
            continue;
        }
        let Some(mut calls) = owner.links("tool_call") else {
            i += 1;
            continue;
        };
        let Some(answers) = owner.links("tool_result") else {
            i += 1;
            continue;
        };
        if !answers.is_empty() || !calls.is_empty() && owner.role != "assistant" {
            i += 1;
            continue;
        }
        let mut j = i + 1;
        if !calls.is_empty() {
            while j < end {
                let item = &items[j];
                if item.role != "tool" || item.actor != owner.actor || item.turn != owner.turn {
                    break;
                }
                let Some(answers) = item.links("tool_result") else {
                    break;
                };
                if !item.done
                    || answers.is_empty()
                    || answers.iter().any(|(id, name)| {
                        calls
                            .get(id)
                            .is_none_or(|expected| name.is_some() && expected != name)
                    })
                    || item.links("tool_call").is_none_or(|c| !c.is_empty())
                {
                    break;
                }
                for key in answers.keys() {
                    calls.remove(key);
                }
                j += 1;
                if calls.is_empty() {
                    break;
                }
            }
        }
        if calls.is_empty() {
            for item in &mut items[i..j] {
                item.group = Some(i);
            }
        }
        i = j;
    }
}

const LOG:&str="
WITH RECURSIVE ancestry(id) AS (
  SELECT parent_session_id FROM zeek_sessions WHERE id=?1
  UNION SELECT s.parent_session_id FROM zeek_sessions s JOIN ancestry a ON s.id=a.id
)
SELECT v.snapshot_json,m.id,v.version,m.owner_session_id,m.role,
       (l.inherited_from IS NOT NULL OR (m.status='completed' AND t.status='completed')),
       CASE WHEN l.inherited_from IS NULL THEN m.content_digest END,m.invocation_id,
       CASE WHEN l.inherited_from IS NULL THEN m.turn_id END
FROM zeek_session_messages l
JOIN zeek_sessions child ON child.id=l.session_id
JOIN zeek_messages m ON m.id=l.message_id
JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(l.frozen_version,m.version)
LEFT JOIN zeek_turns t ON t.id=m.turn_id AND t.session_id=m.owner_session_id
LEFT JOIN zeek_turns active ON active.id=?3 AND active.session_id=?1
WHERE l.session_id=?1 AND l.context_epoch=?2 AND l.context_visible=1
 AND ((l.inherited_from=child.parent_session_id AND l.frozen_version IS NOT NULL
        AND m.owner_session_id<>?1 AND m.owner_session_id IN (SELECT id FROM ancestry))
    OR (l.inherited_from IS NULL AND l.frozen_version IS NULL AND m.owner_session_id=?1
        AND (?3 IS NULL OR t.ordinal<=active.ordinal)))
 AND m.role IN ('user','assistant','tool')
 AND NOT EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=m.invocation_id AND i.parent_id IS NOT NULL)
ORDER BY l.inherited_from IS NULL,CASE WHEN l.inherited_from IS NULL THEN t.ordinal END,l.ordinal";

pub(super) fn log(
    db: &Connection,
    session: &str,
    epoch: u64,
    active: Option<&str>,
) -> Result<Vec<Item>> {
    let mut q = db.prepare_cached(LOG)?;
    let mut rows = q.query(params![session, epoch, active])?;
    let mut items = Vec::new();
    while let Some(row) = rows.next()? {
        let raw: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        if raw["id"] != row.get::<_, String>(1)?
            || raw["version"] != row.get::<_, u64>(2)?
            || raw["session_id"] != row.get::<_, String>(3)?
            || raw["role"] != row.get::<_, String>(4)?
            || raw["invocation_id"].as_str() != row.get::<_, Option<String>>(7)?.as_deref()
            || row
                .get::<_, Option<String>>(8)?
                .is_some_and(|id| raw["turn_id"] != id)
            || row
                .get::<_, Option<String>>(6)?
                .is_some_and(|d| raw["content_digest"] != d)
        {
            return Err(changed());
        }
        items.push(source(raw, row.get(5)?)?);
    }
    mark(&mut items);
    Ok(items)
}

/// A version reference alone cannot detect damaged archived bytes. Recheck
/// the content and exact ordered eligibility on the read pool both before
/// publication and before applying a saved preview. Writer CAS checks the
/// immutable versions and current membership again without reading bodies.
pub(super) fn verify_bytes(
    db: &Connection,
    session: &str,
    epoch: u64,
    expected: &[Value],
) -> Result<()> {
    conversations::require_session(db, session, true)?;
    let items = log(db, session, epoch, None)?;
    if !items
        .iter()
        .filter(|v| v.group.is_some())
        .map(Item::source)
        .eq(expected.iter().cloned())
    {
        return Err(changed());
    }
    Ok(())
}
