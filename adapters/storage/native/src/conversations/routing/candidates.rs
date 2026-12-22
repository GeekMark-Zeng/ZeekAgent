//! Local retrieval only. The model sees bounded, versioned excerpts of
//! user text and recent main replies, never raw tools, traces or attachments.
use super::*;
use crate::conversations::{messages::tokens, workspaces::fold};
use std::collections::{BTreeMap, BTreeSet};

const LIMIT: usize = 12;
const WIDTH: usize = 1000;
const CANDIDATES:&str="
SELECT d.id,d.revision,d.status,json_extract(d.snapshot_json,'$.goal')
FROM zeek_developments d
WHERE d.session_id=?1 AND d.status IN ('completed','cancelled') AND
    (?2=0 OR EXISTS(
        SELECT 1 FROM zeek_development_executions e JOIN zeek_runs r ON r.id=e.run_id AND r.session_id=?1
        JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
        WHERE e.development_id=d.id AND e.epoch=1 AND json_extract(c.snapshot_json,'$.context_epoch')=?2))
ORDER BY json_extract(d.snapshot_json,'$.updated_at') DESC,d.id DESC";
const RECENT:&str="
    SELECT m.id,v.version,v.snapshot_json FROM zeek_session_messages l
    JOIN zeek_messages m ON m.id=l.message_id AND m.owner_session_id=l.session_id
    JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=m.version
    WHERE l.session_id=?1 AND l.context_epoch=?2 AND l.context_visible=1
      AND l.inherited_from IS NULL AND l.frozen_version IS NULL
      AND m.status='completed' AND m.role IN ('user','assistant')
      AND NOT EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=m.invocation_id AND i.parent_id IS NOT NULL)
    ORDER BY l.ordinal DESC LIMIT 4";
const MATCHES:&str="
    SELECT e.development_id,m.id,v.version,v.snapshot_json FROM zeek_message_search
    JOIN zeek_message_versions v ON v.search_id=zeek_message_search.rowid
    JOIN zeek_messages m ON m.id=v.message_id AND m.version=v.version
    JOIN zeek_session_messages l ON l.message_id=m.id AND l.session_id=m.owner_session_id
    JOIN zeek_runs r ON r.turn_id=m.turn_id AND r.session_id=l.session_id
    JOIN zeek_development_executions e ON e.run_id=r.id
    WHERE l.session_id=?1 AND l.context_epoch=?2 AND l.context_visible=1
      AND l.inherited_from IS NULL AND l.frozen_version IS NULL
      AND m.status='completed' AND m.role='user' AND zeek_message_search MATCH ?3
      AND NOT EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=m.invocation_id AND i.parent_id IS NOT NULL)
    ORDER BY bm25(zeek_message_search),l.ordinal DESC LIMIT 64";

fn terms(text: &str) -> BTreeSet<String> {
    tokens(text)
        .into_iter()
        .filter(|s| s.chars().count() > 1 || s.chars().all(char::is_numeric))
        .collect()
}

fn excerpt(text: &str, query: &[String]) -> String {
    if text.chars().count() <= WIDTH {
        return text.into();
    }
    let words = text.split_whitespace().collect::<Vec<_>>();
    if words.len() >= 16 {
        for n in 1..=8 {
            if words.len().is_multiple_of(n)
                && words.iter().enumerate().all(|(i, w)| *w == words[i % n])
            {
                let result = format!(
                    "{} [Repeated {} times.]",
                    words[..n].join(" "),
                    words.len() / n
                );
                if result.chars().count() <= WIDTH {
                    return result;
                }
            }
        }
    }
    let index = fold(text);
    let hit = query
        .iter()
        .filter_map(|t| index.find(t))
        .min()
        .unwrap_or(0);
    let offset = index[..hit].chars().count().saturating_sub(WIDTH / 4);
    let mut out = text.chars().skip(offset).take(WIDTH).collect::<String>();
    if offset > 0 {
        out.insert_str(0, "[Earlier text omitted] ")
    }
    if text.chars().count() > offset + WIDTH {
        out.push_str(" [Later text omitted]")
    }
    out
}

struct Passage {
    id: String,
    version: u64,
    role: String,
    digest: String,
    text: String,
}

fn material(row: &rusqlite::Row<'_>, offset: usize, session: &str) -> Result<Passage> {
    let id: String = row.get(offset)?;
    let version: u64 = row.get(offset + 1)?;
    let raw: Value = serde_json::from_str(&row.get::<_, String>(offset + 2)?)?;
    let role = nonempty(&raw, "role")?.to_owned();
    let blocks = raw["content_blocks"].as_array().ok_or_else(changed)?;
    let checksum = digest(&raw["content_blocks"])?;
    if raw["id"] != id
        || raw["version"] != version
        || raw["session_id"] != session
        || raw["content_digest"] != checksum
        || raw["status"] != "completed"
        || !matches!(role.as_str(), "assistant" | "user")
    {
        return Err(changed());
    }
    let text = blocks
        .iter()
        .filter(|b| b["type"] == "text")
        .filter_map(|b| b["text"].as_str())
        .collect::<Vec<_>>()
        .join("\n");
    Ok(Passage {
        id,
        version,
        role,
        digest: checksum,
        text,
    })
}

/// A goal's first execution is its authority. After a context clear no goal
/// from a previous epoch may re-enter through a local similarity search.
pub(super) fn available(db: &Connection, session: &str, epoch: u64) -> Result<bool> {
    Ok(db
        .prepare_cached(CANDIDATES)?
        .exists(params![session, epoch])?)
}

pub(super) fn data(db: &Connection, session: &str, epoch: u64, body: &Value) -> Result<Value> {
    let blocks = body["input"]["content_blocks"]
        .as_array()
        .ok_or_else(changed)?;
    let query = blocks
        .iter()
        .filter(|b| b["type"] == "text")
        .filter_map(|b| b["text"].as_str())
        .collect::<Vec<_>>()
        .join("\n");
    let requested = terms(&query);
    let mut ranked = requested.iter().cloned().collect::<Vec<_>>();
    ranked.sort_by_key(|s| std::cmp::Reverse(s.chars().count()));
    ranked.truncate(64);
    let mut recent = Vec::new();
    let mut q = db.prepare_cached(RECENT)?;
    let mut rows = q.query(params![session, epoch])?;
    while let Some(row) = rows.next()? {
        let entry = material(row, 0, session)?;
        if !entry.text.is_empty() {
            recent.push(json!({"role":entry.role,"text":entry.text.chars().take(WIDTH).collect::<String>()}))
        }
    }
    recent.reverse();

    let mut evidence = BTreeMap::<String, Vec<Value>>::new();
    if !ranked.is_empty() {
        let filter = ranked
            .iter()
            .map(|s| format!("\"{}\"", s.replace('"', "\"\"")))
            .collect::<Vec<_>>()
            .join(" OR ");
        let mut matches = db.prepare_cached(MATCHES)?;
        let mut found = matches.query(params![session, epoch, filter])?;
        let mut seen = BTreeSet::new();
        while let Some(row) = found.next()? {
            let key: String = row.get(0)?;
            let details = evidence.entry(key).or_default();
            if details.len() >= 2 {
                continue;
            }
            let passage = material(row, 1, session)?;
            if passage.role != "user" || !seen.insert(passage.id.clone()) {
                continue;
            }
            details.push(json!({"message_id":passage.id,"version":passage.version,
                "digest":passage.digest,"text":excerpt(&passage.text,&ranked)}));
        }
    }
    let mut candidates = Vec::new();
    let mut totals = BTreeMap::<String, f64>::new();
    let mut q = db.prepare_cached(CANDIDATES)?;
    let mut rows = q.query(params![session, epoch])?;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let goal: String = row.get(3)?;
        let mut hits = terms(&goal);
        if let Some(items) = evidence.get(&id) {
            for item in items {
                hits.extend(terms(item["text"].as_str().unwrap_or_default()));
            }
        }
        hits.retain(|term| requested.contains(term));
        for token in &hits {
            *totals.entry(token.clone()).or_default() += 1.0;
        }
        let data = json!({"id":id,"revision":row.get::<_,u64>(1)?,"status":row.get::<_,String>(2)?,
           "goal":excerpt(&goal,&ranked)});
        candidates.push((id, hits, data));
    }
    let count = candidates.len();
    let mut ordered = candidates
        .into_iter()
        .map(|(id, terms, entry)| {
            let score = terms
                .iter()
                .map(|term| ((count as f64) / totals[term]).ln_1p())
                .sum::<f64>();
            (score, id, entry)
        })
        .collect::<Vec<_>>();
    ordered.sort_by(|a, b| b.0.total_cmp(&a.0));
    ordered.truncate(LIMIT);
    evidence.retain(|id, values| !values.is_empty() && ordered.iter().any(|v| &v.1 == id));
    Ok(
        json!({"request":query.chars().take(4000).collect::<String>(),
        "image_count":blocks.iter().filter(|b|b["type"]=="image").count(),
        "recent_conversation":recent,"history_search":{"searched_goals":count,"local_matches":evidence},
        "candidates":ordered.into_iter().map(|v|v.2).collect::<Vec<_>>() }),
    )
}
