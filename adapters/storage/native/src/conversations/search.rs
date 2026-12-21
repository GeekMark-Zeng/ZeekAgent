//! BM25 over the authorized point-in-time corpus. SQLite's built-in bm25()
//! uses global, live statistics even when the query is restricted to one
//! workspace. Read occurrences from the same contentless FTS index instead.
//! Only IDs and counts participate in ranking. Load text for one result page.
use std::{
    cmp::Reverse,
    collections::{BTreeMap, BTreeSet},
};

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

use super::{
    invalid,
    messages::{cjk, role, text, tokens},
    pages::Page,
};
use crate::{Call, Error, Reply, Result};

const RANK_SQL: &str = r#"
WITH scope AS MATERIALIZED (
    SELECT sm.session_id,sm.ordinal,v.search_id,v.token_count
    FROM zeek_session_messages sm
    JOIN zeek_sessions s ON s.id=sm.session_id
    LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
    JOIN zeek_messages m ON m.id=sm.message_id
    JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(
        sm.frozen_version,(SELECT v2.version FROM zeek_message_versions v2
            WHERE v2.message_id=m.id AND v2.search_id<=?2 ORDER BY v2.search_id DESC LIMIT 1))
    WHERE v.search_id<=?2 AND sm.link_seq<=?3
    AND s.deleted_at IS NULL AND w.deleted_at IS NULL AND (s.workspace_id IS NULL OR w.id IS NOT NULL)
    AND (?4 IS NULL OR m.role=?4)
    AND (?5 IS NULL OR (s.workspace_id=?5 AND EXISTS (
        SELECT 1 FROM zeek_catalog_versions c WHERE c.kind='session' AND c.id=sm.session_id
        AND c.owner=?5 AND c.deleted=0 AND c.revision<=?8 AND (c.superseded IS NULL OR c.superseded>?8))))
    AND (?6 IS NULL OR sm.session_id=?6) AND (?7 IS NULL OR m.agent_name=?7)
),
docs AS MATERIALIZED (SELECT DISTINCT search_id,token_count FROM scope),
stats AS (SELECT count(*) AS size,sum(token_count) AS total FROM docs),
frequencies AS (
    SELECT v.doc,v.term,q.value AS weight,count(*) AS freq,count(*) OVER (PARTITION BY v.term) AS matches
    FROM json_each(?1) q
    CROSS JOIN zeek_search_occurrences v ON v.term=q.key
    JOIN docs d ON d.search_id=v.doc
    GROUP BY v.term,v.doc
),
hits AS (
    SELECT doc,json_group_array(json_array(freq,matches,weight) ORDER BY term) AS factors
    FROM frequencies GROUP BY doc HAVING count(*)=?9
)
SELECT s.search_id,s.session_id,s.ordinal,s.token_count,stats.size,stats.total,h.factors
FROM hits h JOIN scope s ON s.search_id=h.doc CROSS JOIN stats
"#;

// This tokenizer only sees the user's query. No corpus data is copied into
// the scratch connection and no persistent reader ever becomes a writer.
fn normalized(query: &str) -> Result<BTreeMap<String, usize>> {
    let words = tokens(query);
    if words
        .iter()
        .all(|word| word.chars().all(|c| c.is_ascii() || cjk(c)))
    {
        return Ok(words.into_iter().map(|term| (term, 1)).collect());
    }
    let scratch = Connection::open_in_memory()?;
    scratch.execute_batch(
        "CREATE VIRTUAL TABLE terms USING fts5(words,content='',tokenize='unicode61 remove_diacritics 2');
         CREATE VIRTUAL TABLE occurrences USING fts5vocab(terms,instance);"
    )?;
    scratch.execute("INSERT INTO terms(words) VALUES(?)", [words.join(" ")])?;
    let mut stmt = scratch.prepare("SELECT term,count(*) FROM occurrences GROUP BY term")?;
    let pairs = stmt.query_map([], |row| Ok((row.get(0)?, row.get(1)?)))?;
    Ok(pairs.collect::<rusqlite::Result<_>>()?)
}

fn score(length: f64, size: f64, total: f64, factors: &str) -> Result<f64> {
    let denominator = 1.2 * (0.25 + 0.75 * length / (total / size));
    let mut result = 0.;
    for [frequency, matches, weight] in serde_json::from_str::<Vec<[f64; 3]>>(factors)? {
        let idf = ((size - matches + 0.5) / (matches + 0.5)).ln();
        let idf = if idf <= 0. { 1e-6 } else { idf };
        result += weight * idf * (frequency * 2.2 / (frequency + denominator));
    }
    if !result.is_finite() || result <= 0. {
        return Err(Error::unavailable());
    }
    Ok(result)
}

// The exact bit pattern of a positive score is monotone, and serializing
// it as an integer avoids floating point rounding at page boundaries.
type Key = (Reverse<u64>, String, i64, i64);

pub(super) fn page(conn: &Connection, req: &Call) -> Result<Reply> {
    let query = req
        .query
        .get("query")
        .ok_or_else(|| invalid("Enter a searchable keyword."))?;
    let terms = normalized(query)?;
    if terms.is_empty() {
        return Err(invalid("Enter a searchable keyword."));
    }
    let role = role(req)?;
    let workspace = req.query.get("workspace_id");
    let session = req.query.get("session_id");
    let agent = req.query.get("agent_name");
    let page = Page::start(conn, req, json!([query, role, workspace, session, agent]))?;
    let after: Option<Key> = if page.position.is_empty() {
        None
    } else {
        Some(serde_json::from_str(&page.position)?)
    };
    let mut statement = conn.prepare_cached(RANK_SQL)?;
    let mut rows = statement.query(params![
        serde_json::to_string(&terms)?,
        page.version(),
        page.membership(),
        role,
        workspace,
        session,
        agent,
        page.catalog(),
        terms.len()
    ])?;
    let mut top = BTreeSet::<Key>::new();
    while let Some(row) = rows.next()? {
        let relevance = score(
            row.get(3)?,
            row.get(4)?,
            row.get(5)?,
            row.get_ref(6)?.as_str().map_err(|_| Error::unavailable())?,
        )?;
        let key = (
            Reverse(relevance.to_bits()),
            row.get(1)?,
            row.get(2)?,
            row.get(0)?,
        );
        if after.as_ref().is_some_and(|k| *k >= key) {
            continue;
        }
        top.insert(key);
        if top.len() > page.limit() + 1 {
            top.pop_last();
        }
    }
    let next = if top.len() > page.limit() {
        top.pop_last();
        Some((
            serde_json::to_string(top.last().ok_or_else(Error::unavailable)?)?,
            String::new(),
        ))
    } else {
        None
    };
    let mut result = Vec::with_capacity(top.len());
    let mut lookup =
        conn.prepare_cached("SELECT snapshot_json FROM zeek_message_versions WHERE search_id=?")?;
    for (Reverse(bits), _, _, search_id) in top {
        let body = lookup
            .query_row([search_id], |row| row.get::<_, String>(0))
            .optional()?
            .ok_or_else(|| Error::new(410, "snapshot_expired", "The list snapshot expired."))?;
        let message: Value = serde_json::from_str(&body)?;
        let snippet = text(&message)?.chars().take(500).collect::<String>();
        let mut hit = json!({"snippet":snippet,"score":f64::from_bits(bits)});
        hit["message"] = message;
        result.push(hit);
    }
    page.finish(conn, result, next)
}
