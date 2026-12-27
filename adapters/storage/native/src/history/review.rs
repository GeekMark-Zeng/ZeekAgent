//! Bind activation to the exact inventory and reviewed projection. The
//! externally supplied review digest is required before a profile goes live.
use rusqlite::{Connection, OptionalExtension, types::ValueRef};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::path::Path;

use super::{
    hash, invalid,
    package::{Manifest, verify_files},
    parse, stream,
};
use crate::Result;

fn frame(sha: &mut Sha256, tag: u8, bytes: &[u8]) {
    sha.update([tag]);
    sha.update((bytes.len() as u64).to_be_bytes());
    sha.update(bytes);
}

/// A full checkpointed digest rather than a total row count. Table identifiers
/// are from the freshly created or exactly verified native layout only.
pub(super) fn digest(db: &Connection) -> Result<String> {
    projection(db, Contents::Review)
}

/// An active native profile can legitimately have reclaimed old private
/// rows. A backup must bind exactly what remains, including packed blocks
/// that a normal initial conversion checks against its separate manifest.
pub(super) fn backup_digest(db: &Connection) -> Result<String> {
    projection(db, Contents::Backup)
}

/// A partial import may contain only the pristine profile and the rows
/// replayed and authenticated by the two stream readers. In particular,
/// settings, active queues and retention metadata must not have changed.
pub(super) fn baseline(db: &Connection) -> Result<String> {
    projection(db, Contents::Loading)
}

enum Contents {
    Loading,
    Review,
    Backup,
}

impl Contents {
    fn includes(&self, table: &str) -> bool {
        match self {
            Self::Loading => !matches!(
                table,
                "zeek_history_transfer"
                    | "zeek_history_rows"
                    | "zeek_history_owners"
                    | "zeek_history_stream_chunks"
                    | "zeek_history_graph"
                    | "zeek_history_dependencies"
                    | "zeek_history_chunks"
                    | "zeek_history_chunk_references"
            ),
            Self::Review => !matches!(
                table,
                "zeek_backup_review"
                    | "zeek_history_rows"
                    | "zeek_history_chunks"
                    | "zeek_history_transfer"
                    | "zeek_cutover"
                    | "zeek_cutover_history"
            ),
            Self::Backup => table != "zeek_backup_review",
        }
    }
}

fn projection(db: &Connection, scope: Contents) -> Result<String> {
    let mut sha = Sha256::new();
    let mut tables = db.prepare(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'
          AND sql NOT LIKE 'CREATE VIRTUAL TABLE%' ORDER BY name",
    )?;
    for name in tables.query_map([], |r| r.get::<_, String>(0))? {
        let name = name?;
        if !scope.includes(&name) {
            continue;
        }
        if !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
            return Err(invalid());
        }
        frame(&mut sha, b'T', name.as_bytes());
        let mut query = db.prepare(&format!("SELECT * FROM \"{name}\" NOT INDEXED"))?;
        let columns = query.column_count();
        let mut rows = query.query([])?;
        while let Some(row) = rows.next()? {
            sha.update(b"R");
            for i in 0..columns {
                match row.get_ref(i)? {
                    ValueRef::Null => sha.update(b"N"),
                    ValueRef::Integer(v) => frame(&mut sha, b'I', &v.to_be_bytes()),
                    ValueRef::Real(v) => frame(&mut sha, b'F', &v.to_bits().to_be_bytes()),
                    ValueRef::Text(v) => frame(&mut sha, b'S', v),
                    ValueRef::Blob(v) => frame(&mut sha, b'B', v),
                }
            }
        }
    }
    Ok(hex::encode(sha.finalize()))
}

pub(super) fn check_marker(db: &Connection, expected: Option<&str>) -> Result<()> {
    let marker:Option<(String,String,String,String)>=db.prepare_cached(
        "SELECT manifest_digest,manifest_json,review_digest,review_json FROM zeek_history_transfer WHERE id=1"
    )?.query_row([],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?))).optional()?;
    match marker {
        None if expected.is_none() => Ok(()),
        Some((anchor, manifest, review, report))
            if hash(&manifest) == anchor
                && hash(&report) == review
                && expected.is_none_or(|d| d == review) =>
        {
            let report = parse(&report)?;
            if report["manifest_sha256"] != anchor {
                return Err(invalid());
            }
            super::probes::verify_marker(db, &report)
        }
        _ => Err(invalid()),
    }
}

pub(super) fn validate(db: &Connection, target: &Path, expected: &str) -> Result<Value> {
    let report = validate_stage(db, target, expected, "review")?;
    crate::hyper::verify_settings(db)?;
    if !report["blockers"]
        .as_array()
        .is_some_and(|issues| issues.iter().any(|v| v == "provider_source_conflict"))
    {
        crate::configuration::verify_user_catalog(db, target)?;
    }
    Ok(report)
}

/// Retirement checks the exact historical bytes even if their projection
/// would no longer be eligible for admission by this service.
pub(super) fn validate_stage(
    db: &Connection,
    target: &Path,
    expected: &str,
    stage: &str,
) -> Result<Value> {
    check_marker(db, Some(expected))?;
    let (manifest, report): (String, String) = db
        .query_row(
            "SELECT manifest_json,review_json FROM zeek_history_transfer WHERE stage=? AND id=1",
            [stage],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?
        .ok_or_else(invalid)?;
    let manifest: Manifest = serde_json::from_value(parse(&manifest)?)?;
    manifest.validate()?;
    let report = parse(&report)?;
    if report["projection_sha256"] != digest(db)? {
        return Err(invalid());
    }
    verify_files(db, target, &manifest)?;
    stream::verify(db, &manifest)?;
    integrity(db)?;
    Ok(report)
}

pub(super) fn integrity(db: &Connection) -> Result<()> {
    if db.query_row("PRAGMA integrity_check(1)", [], |r| r.get::<_, String>(0))? != "ok"
        || db.prepare("PRAGMA foreign_key_check")?.exists([])?
    {
        return Err(invalid().details(json!({"check":"database_integrity"})));
    }
    Ok(())
}

/// A private profile reader. It cannot create commands, invoke the model,
/// ask for permissions, load live file contents, or recover running work.
pub struct Inspection {
    view: crate::store::ReadView,
    limits: Value,
    _pin: std::fs::File,
}

const CONVERSATIONS: &[&str] = &[
    "getWorkspace",
    "listWorkspaces",
    "getSession",
    "getSessionTree",
    "getSessionActivity",
    "listSessions",
    "getWorkingCopy",
    "listMessages",
    "searchMessages",
    "getMessage",
    "getTurn",
    "listTurns",
    "listSessionRuns",
    "listTurnRuns",
    "listSessionDevelopments",
    "getRunSnapshot",
];
const EXECUTION: &[&str] = &[
    "listCheckpoints",
    "getChangeSet",
    "listChangeSets",
    "listChangeFiles",
    "getRunMetrics",
    "getRunOutputRate",
    "getCheckpointDetails",
    "getInvocation",
    "listRunQuestions",
    "listAttempts",
    "listRunInputs",
    "listInvocations",
];
const COORDINATION: &[&str] = &[
    "listHyperConversations",
    "getHyperConversation",
    "listHyperConversationTurns",
    "listHyperConversationInputs",
    "listHyperObjectives",
    "getHyperObjective",
    "listHyperObjectiveInputs",
    "listHyperRequirements",
    "getHyperObjectiveProgress",
    "listHyperTasks",
    "getHyperTask",
    "listHyperTaskInstructions",
    "getHyperInstructionSource",
    "listHyperTaskDependencies",
    "listHyperTaskReports",
    "getHyperLatestProgressReport",
    "listHyperDeliveryOutcomes",
    "listHyperJointAttempts",
    "getHyperReportReview",
    "getHyperRestoreReview",
    "listHyperNotifications",
    "listHyperNotificationSources",
    "listHyperTargetResolutions",
];

impl Inspection {
    /// Only these data projections may be exposed by the maintenance listener.
    /// Artifact exports, secrets, live files, model lookup and controls are excluded.
    pub const READS: &[&[&str]] = &[
        CONVERSATIONS,
        EXECUTION,
        COORDINATION,
        crate::execution::CHANGE_READS,
        &["getRun", "getHyperAgent"],
    ];

    pub fn open(target: &Path, expected: &str) -> Result<Self> {
        let target = super::package::location(target, false)?;
        if !crate::profile::plain(&target.join("native.sqlite3"), false)? {
            return Err(invalid());
        }
        let profile = std::sync::Arc::new(crate::profile::Profile::claim(target)?);
        // Windows keeps the verified file read-only until the last reader
        // of this inactive candidate has drained.
        let mut options = std::fs::File::options();
        options.read(true);
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            options.share_mode(1).custom_flags(0x00200000);
        }
        let pin = options.open(&profile.file).map_err(|_| invalid())?;
        crate::profile::one_link(&pin)?;
        let mut db = crate::profile::Profile::reader(&profile.file)?;
        let tx = db.transaction()?;
        if super::backup::marker(&tx)?.is_some() {
            super::backup::verify(&tx, &profile.root, expected)?;
        } else {
            validate(&tx, &profile.root, expected)?;
        }
        let epoch = tx.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
            r.get(0)
        })?;
        let limits: String = tx.query_row(
            "SELECT json_extract(body,'$.limits') FROM zeek_settings WHERE id=1",
            [],
            |r| r.get(0),
        )?;
        let limits = parse(&limits)?;
        let reservations = super::cutover::PrivatePaths::load(&tx)?.reservations();
        tx.commit()?;
        Ok(Self {
            view: crate::store::ReadView::new(profile, epoch, reservations),
            limits,
            _pin: pin,
        })
    }

    pub fn limits(&self) -> &Value {
        &self.limits
    }

    /// This sealed profile has no event publisher. A dormant subscription
    /// validates the same scope and cursor as the live service without
    /// exposing archived logs or manufacturing new business events.
    pub async fn subscribe(
        &self,
        scope: crate::events::Subscription,
        cursor: Option<String>,
    ) -> Result<()> {
        self.view
            .read(move |db| scope.start(db, cursor.as_deref()).map(|_| ()))
            .await
    }

    pub async fn read(&self, mut request: crate::Call) -> Result<crate::Reply> {
        use crate::{conversations, execution};
        if request.body != Value::Null
            || request.version.is_some()
            || request.prepared != Value::Null
        {
            return Err(invalid());
        }
        request.now = crate::utc_now();
        request.epoch = self.view.epoch().to_owned();
        if execution::CHANGE_READS.contains(&request.operation.as_str()) {
            return execution::inspect_changes(&self.view, request).await;
        }
        let limits = self.limits.clone();
        execution::inspect_with_delivery(&self.view, request, move |db, request| {
            match request.operation.as_str() {
                op if CONVERSATIONS.contains(&op) => conversations::handle(db, request),
                op if EXECUTION.contains(&op) || op == "listRunArtifacts" => {
                    execution::handle(db, request)
                }
                op if COORDINATION.contains(&op) => crate::hyper::handle(db, request, &limits),
                "getHyperAgent" => crate::hyper::inspect_state(db, request, &limits),
                "getRun" => {
                    let id = request
                        .parameter("run_id")
                        .ok_or_else(crate::Error::missing)?;
                    crate::visible_run(db, id)?;
                    let run = conversations::current(db, "run", id)?;
                    let version = run["version"].as_i64().ok_or_else(invalid)?;
                    Ok(crate::Reply::json(200, run).version(version))
                }
                _ => Err(crate::Error::new(
                    403,
                    "permission_denied",
                    "Only retained history is available during review.",
                )),
            }
        })
        .await
    }
}
