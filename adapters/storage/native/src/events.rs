//! Durable replay. Notification signals are only hints that a new read may be useful.

use std::sync::OnceLock;

use rusqlite::{Connection, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::{Call, Error, Result, cursor::Signing, new_id};

pub const SCHEMA: &str = r#"
CREATE TABLE zeek_events(
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    epoch TEXT NOT NULL,
    type TEXT NOT NULL,
    committed_at TEXT NOT NULL,
    session_id TEXT,
    turn_id TEXT,
    run_id TEXT,
    job_id TEXT,
    invocation_id TEXT,
    attempt_id TEXT,
    generation INTEGER CHECK (generation>0),
    payload_json TEXT NOT NULL CHECK (json_type(payload_json)='object')
) STRICT;
CREATE INDEX event_run_sequence ON zeek_events(run_id, sequence);
CREATE INDEX event_session_sequence ON zeek_events(session_id, sequence);
"#;

pub fn emit(
    conn: &Connection,
    req: &Call,
    kind: &str,
    payload: Value,
    scope: Value,
) -> Result<i64> {
    static SCHEMA_DOC: OnceLock<Value> = OnceLock::new();
    let spec = SCHEMA_DOC.get_or_init(|| {
        serde_json::from_str(include_str!(
            "../../../../contracts/events/stored-event.schema.json"
        ))
        .expect("reviewed event schema")
    });
    let names = spec["properties"]["type"]["enum"]
        .as_array()
        .expect("event inventory");
    if !names.iter().any(|n| n == kind)
        || !payload.is_object()
        || !scope.is_object()
        || conn.is_autocommit()
        || req.epoch.is_empty()
    {
        return Err(Error::new(500, "internal_error", "Invalid event draft."));
    }
    let field = |key: &str| -> Result<Option<&str>> {
        match &scope[key] {
            Value::Null => Ok(None),
            Value::String(value) if !value.is_empty() => Ok(Some(value)),
            _ => Err(Error::invalid("Invalid event identity.")),
        }
    };
    let generation = match &scope["generation"] {
        Value::Null => None,
        n => Some(
            n.as_i64()
                .filter(|v| *v > 0)
                .ok_or_else(|| Error::invalid("Invalid generation."))?,
        ),
    };
    let seq = conn.prepare_cached(
        "INSERT INTO zeek_events(event_id, epoch, type, committed_at, session_id, turn_id, run_id, job_id,
          invocation_id, attempt_id, generation, payload_json)
         SELECT ?1,epoch,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12 FROM native_profile WHERE id=1 AND epoch=?2
         RETURNING sequence",
    )?.query_row(params![
        new_id("evt"), req.epoch, kind, req.now, field("session_id")?, field("turn_id")?, field("run_id")?,
        field("job_id")?, field("invocation_id")?, field("attempt_id")?, generation, serde_json::to_string(&payload)?
    ],|row| row.get(0))?;
    Ok(seq)
}

#[derive(Clone, Debug)]
pub struct Subscription {
    session: Option<String>,
    run: Option<String>,
    exclude_deltas: bool,
    digest: String,
}

impl Subscription {
    pub fn new(session: Option<String>, run: Option<String>, exclude_deltas: bool) -> Result<Self> {
        if session.is_some() && run.is_some() {
            return Err(Error::invalid("Use either session_id or run_id."));
        }
        if session
            .iter()
            .chain(&run)
            .any(|key| key.is_empty() || key.len() > 1024)
        {
            return Err(Error::invalid("Invalid event scope."));
        }
        let mut criteria = json!({"session_id": session, "run_id": run});
        if exclude_deltas {
            criteria["exclude_deltas"] = json!(true);
        }
        let digest = hex::encode(Sha256::digest(serde_json::to_vec(&criteria)?));
        Ok(Self {
            session,
            run,
            exclude_deltas,
            digest,
        })
    }

    fn snapshot(&self) -> String {
        let encode = |s: &str| {
            s.as_bytes()
                .iter()
                .map(|&b| {
                    if b.is_ascii_alphanumeric() || b"-._~".contains(&b) {
                        char::from(b).to_string()
                    } else {
                        format!("%{b:02X}")
                    }
                })
                .collect::<String>()
        };
        if let Some(run) = &self.run {
            format!("/api/v1/runs/{}/snapshot", encode(run))
        } else if let Some(session) = &self.session {
            format!("/api/v1/sessions/{}", encode(session))
        } else {
            "/api/v1/sessions".into()
        }
    }

    fn sign(&self, signing: &Signing, sequence: i64) -> Result<String> {
        signing.sign(&json!({"v":1,"epoch":signing.epoch,"scope":self.digest,"sequence":sequence}))
    }

    /// Called in one consistent read transaction. Tail service and session
    /// streams by default, replay the retained history for a run.
    pub fn start(&self, db: &Connection, supplied: Option<&str>) -> Result<Position> {
        if let Some(session) = &self.session {
            crate::conversations::require_session(db, session, false)?;
        } else if let Some(run) = &self.run {
            crate::visible_run(db, run)?;
        }
        let window = Window::read(db)?;
        let mut sequence = if self.run.is_some() {
            window.floor
        } else {
            window.head
        };
        if let Some(token) = supplied {
            if token.len() > 2048 {
                return Err(Error::invalid("Event cursor is too long."));
            }
            let claims = window.key.verify(token, || window.expired(self))?;
            if claims.as_object().map(|v| v.len()) != Some(4) || claims["scope"] != self.digest {
                return Err(Error::invalid("Invalid event cursor for this scope."));
            }
            sequence = claims["sequence"]
                .as_i64()
                .filter(|n| *n >= 0 && *n <= window.head)
                .ok_or_else(|| Error::invalid("Invalid event position."))?;
            if sequence < window.floor {
                return Err(window.expired(self));
            }
        }
        Ok(Position {
            epoch: window.key.epoch,
            scope: self.digest.clone(),
            sequence,
        })
    }

    pub fn tail(&self, db: &Connection) -> Result<String> {
        Ok(self.at_head(db)?.1)
    }

    pub fn at_head(&self, db: &Connection) -> Result<(i64, String)> {
        let window = Window::read(db)?;
        Ok((window.head, self.sign(&window.key, window.head)?))
    }

    pub fn read(&self, db: &Connection, from: &Position) -> Result<Batch> {
        let window = Window::read(db)?;
        if from.epoch != window.key.epoch || from.sequence < window.floor {
            return Err(window.expired(self));
        }
        if from.scope != self.digest || from.sequence > window.head {
            return Err(Error::invalid("Invalid event scope or sequence."));
        }
        let predicate = match (&self.run, &self.session) {
            (Some(_), _) => "AND run_id = ?3",
            (_, Some(_)) => "AND session_id = ?3",
            _ => "AND ?3 IS NULL",
        };
        let mut query = db.prepare_cached(&format!(
            "SELECT sequence, event_id, type, committed_at, session_id, turn_id, run_id, job_id,
              invocation_id, attempt_id, generation, payload_json FROM zeek_events
             WHERE sequence > ?1 AND epoch = ?2 {predicate} AND (?4 = 0 OR type NOT LIKE '%.delta')
             AND (session_id IS NULL OR EXISTS (
               SELECT 1 FROM zeek_sessions s LEFT JOIN zeek_workspaces w ON s.workspace_id=w.id
               WHERE s.id=zeek_events.session_id AND (type='configuration.changed' OR
                 (s.deleted_at IS NULL AND (s.workspace_id IS NULL OR (w.id IS NOT NULL AND w.deleted_at IS NULL)))))
             )
             AND (run_id IS NULL OR EXISTS(
               SELECT 1 FROM zeek_runs r JOIN zeek_sessions sr ON sr.id=r.session_id
               LEFT JOIN zeek_workspaces wr ON wr.id=sr.workspace_id
               WHERE r.id=zeek_events.run_id AND (zeek_events.session_id IS NULL OR r.session_id=zeek_events.session_id)
                 AND sr.deleted_at IS NULL AND (sr.workspace_id IS NULL OR (wr.id IS NOT NULL AND wr.deleted_at IS NULL))))
             ORDER BY sequence LIMIT 128"
        ))?;
        let mut rows = query.query(params![
            from.sequence,
            window.key.epoch,
            self.run.as_ref().or(self.session.as_ref()),
            self.exclude_deltas
        ])?;
        let mut frames = Vec::new();
        let mut last = from.sequence;
        let mut bytes = 0;
        let mut scanned = 0;
        while let Some(row) = rows.next()? {
            scanned += 1;
            last = row.get(0)?;
            let kind = row.get::<_, String>(2)?;
            let raw = row.get::<_, String>(11)?;
            bytes += raw.len();
            let payload = serde_json::from_str::<Value>(&raw)?;
            let mut event = json!({
                "sequence": last, "event_id": row.get::<_, String>(1)?, "type":kind,
                "timestamp":row.get::<_, String>(3)?, "schema_version":"1.0",
                "session_id":row.get::<_, Option<String>>(4)?, "turn_id":row.get::<_,Option<String>>(5)?,
                "run_id":row.get::<_,Option<String>>(6)?, "job_id":row.get::<_,Option<String>>(7)?,
                "invocation_id":row.get::<_,Option<String>>(8)?, "attempt_id":row.get::<_,Option<String>>(9)?,
                "generation":row.get::<_,Option<i64>>(10)?, "payload":payload
            });
            if kind == "process.output" {
                let scoped = self.run.is_some() || self.session.is_some();
                if !crate::artifacts::process_output::project(db, &mut event, scoped)? {
                    // Advance past retired sources, even when a whole page is no longer visible.
                    continue;
                }
                bytes += event["payload"]["text"].as_str().map_or(0, str::len);
            }
            frames.push(Frame {
                token: self.sign(&window.key, last)?,
                kind,
                data: event,
            });
            if bytes >= 256 * 1024 {
                break;
            }
        }
        let more = scanned == 128 || bytes >= 256 * 1024;
        let next = Position {
            sequence: if more { last } else { window.head },
            ..from.clone()
        };
        Ok(Batch { next, frames, more })
    }
}

#[derive(Clone, Debug)]
pub struct Position {
    sequence: i64,
    epoch: String,
    scope: String,
}

pub struct Frame {
    pub token: String,
    pub kind: String,
    pub data: Value,
}

pub struct Batch {
    pub next: Position,
    pub frames: Vec<Frame>,
    pub more: bool,
}

struct Window {
    key: Signing,
    floor: i64,
    head: i64,
}

impl Window {
    fn read(conn: &Connection) -> Result<Self> {
        let key = Signing::load(conn)?;
        let (floor,head) = conn.query_row(
            "SELECT retention_floor, COALESCE((SELECT seq FROM sqlite_sequence WHERE name='zeek_events'),0)
             FROM native_profile WHERE id=1",
            [],
            |r| Ok((r.get::<_,i64>(0)?,r.get::<_,i64>(1)?)),
        )?;
        if floor < 0 || floor > head {
            return Err(Error::unavailable());
        }
        Ok(Self { key, floor, head })
    }

    fn expired(&self, scope: &Subscription) -> Error {
        let Ok(cursor) = scope.sign(&self.key, self.floor) else {
            return Error::unavailable();
        };
        Error::new(
            410,
            "event_cursor_expired",
            "The event cursor has expired. Reload the scope snapshot.",
        )
        .details(json!({"snapshot_url":scope.snapshot(), "earliest_cursor":cursor}))
    }
}
