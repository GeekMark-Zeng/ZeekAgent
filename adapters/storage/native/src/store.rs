use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use rusqlite::{Connection, OptionalExtension, Transaction, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::Semaphore;

use crate::profile::{APP_ID, Profile, REVISION};
use crate::{
    Call, CommitSignal, Error, Reply, Result, Writer, artifacts, events, new_id, settings, utc_now,
};

const SCHEMA: &str = r#"
CREATE TABLE native_profile (
    id INTEGER PRIMARY KEY CHECK(id=1),
    epoch TEXT UNIQUE NOT NULL,
    signing_key BLOB NOT NULL CHECK(length(signing_key)=32),
    retention_floor INTEGER NOT NULL DEFAULT 0 CHECK(retention_floor>=0)
) STRICT;
CREATE TABLE zeek_idempotency (
    method TEXT NOT NULL,
    normalized_path TEXT NOT NULL,
    key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    response_json TEXT NOT NULL CHECK(json_valid(response_json)),
    created_at TEXT NOT NULL,
    PRIMARY KEY(method, normalized_path, key)
) STRICT;
"#;

const READERS: usize = 8;

struct Readers {
    pool: Mutex<Vec<Connection>>,
    permits: Arc<Semaphore>,
    profile: Arc<Profile>,
}

/// The writer and every active read hold a separate reference to the profile
/// lock. A dropped request or cancelled shutdown cannot release it early.
pub struct Store {
    writer: Writer,
    pub(crate) view: ReadView,
    pub(crate) mcp: crate::configuration::McpSessions,
    pub(crate) memory_capacity: std::sync::OnceLock<Arc<Semaphore>>,
    pub(crate) route_locks: crate::conversations::RoutingLocks,
}

/// Scope-limited history tools can hold a reader without starting a writer,
/// a worker, or an event publisher in the candidate directory.
#[derive(Clone)]
pub(crate) struct ReadView {
    readers: Arc<Readers>,
    epoch: String,
    pub(crate) reservations: Arc<[PathBuf]>,
    pub(crate) documents: Arc<crate::execution::ChangeDocuments>,
}

pub struct RequestKey {
    method: String,
    path: String,
    value: String,
    digest: String,
}

impl RequestKey {
    pub fn new(method: &str, path: &str, key: &str, call: &Call) -> Result<Self> {
        if key.trim().is_empty() || key.chars().count() > 200 {
            return Err(Error::invalid("A valid Idempotency-Key is required."));
        }
        let mut headers = json!({});
        if let Some(version) = call.version {
            headers["if-match"] = Value::String(format!("\"{version}\""));
        }
        let semantics = serde_json::to_vec(&json!({"body": call.body, "headers": headers}))?;
        Ok(Self {
            method: method.to_ascii_uppercase(),
            path: path.trim_end_matches('/').to_owned(),
            value: key.to_owned(),
            digest: hex::encode(Sha256::digest(semantics)),
        })
    }

    pub(crate) fn saved(&self, conn: &Connection) -> Result<Option<Reply>> {
        let record = conn
            .prepare_cached(
                "SELECT request_hash,response_json FROM zeek_idempotency
             WHERE method=? AND normalized_path=? AND key=?",
            )?
            .query_row(params![self.method, self.path, self.value], |row| {
                Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
            })
            .optional()?;
        let Some((digest, result)) = record else {
            return Ok(None);
        };
        if digest != self.digest {
            return Err(Error::new(
                409,
                "idempotency_conflict",
                "This idempotency key was already used for a different request.",
            ));
        }
        let outcome: Reply = serde_json::from_str(&result)?;
        if outcome.body["deleted_resource"] == true {
            return Err(Error::new(
                410,
                "resource_not_found",
                "The resource for this request was deleted.",
            ));
        }
        Ok(Some(outcome))
    }

    /// Only included inside an authenticated, scope-bound recovery envelope.
    pub(crate) fn recovery_parts(&self) -> [String; 4] {
        [
            self.method.clone(),
            self.path.clone(),
            self.value.clone(),
            self.digest.clone(),
        ]
    }

    pub(crate) fn restore(parts: &[String; 4], call: &Call) -> Result<Self> {
        let result = Self::new(&parts[0], &parts[1], &parts[2], call)?;
        if result.digest != parts[3] {
            return Err(Error::unavailable());
        }
        Ok(result)
    }

    pub(crate) fn save(&self, conn: &Connection, result: &Reply) -> Result<()> {
        conn.prepare_cached(
            "INSERT INTO zeek_idempotency(method,normalized_path,key,request_hash,response_json,created_at)
             VALUES(?,?,?,?,?,?)"
        )?.execute(params![
            self.method,self.path,self.value,self.digest,serde_json::to_string(result)?,utc_now()
        ])?;
        Ok(())
    }
}

fn current_epoch(conn: &Connection) -> Result<String> {
    Ok(
        conn.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
            r.get(0)
        })?,
    )
}

fn verify_epoch(conn: &Connection, expected: &str) -> Result<()> {
    if current_epoch(conn)? != expected {
        return Err(Error::new(
            409,
            "dependency_conflict",
            "The database has been restored. Reload the resource.",
        )
        .details(json!({"reason":"database_epoch_changed"})));
    }
    Ok(())
}

pub(crate) fn verify_layout(db: &Connection) -> Result<()> {
    fn catalog(conn: &Connection) -> Result<Vec<(String, String)>> {
        let mut rows=conn.prepare(
            "SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*' ORDER BY name"
        )?;
        Ok(rows
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<rusqlite::Result<_>>()?)
    }
    let memory = Connection::open_in_memory()?;
    initialize(&memory, true, vec![])?;
    if catalog(db)? != catalog(&memory)? {
        return Err(Error::unavailable());
    }
    Ok(())
}

pub(crate) fn initialize(db: &Connection, fresh: bool, origins: Vec<String>) -> Result<String> {
    if fresh {
        let mut key = [0; 32];
        getrandom::fill(&mut key).map_err(|_| Error::unavailable())?;
        db.pragma_update(None, "application_id", APP_ID)?;
        db.pragma_update(None, "user_version", REVISION)?;
        db.execute_batch(SCHEMA)?;
        db.execute(
            "INSERT INTO native_profile(id,epoch,signing_key) VALUES(1,?,?)",
            params![new_id("epoch"), key],
        )?;
        db.execute_batch(events::SCHEMA)?;
        db.execute_batch(artifacts::SCHEMA)?;
        db.execute_batch(crate::conversations::SCHEMA)?;
        db.execute_batch(crate::execution::SCHEMA)?;
        db.execute_batch(crate::context::SCHEMA)?;
        db.execute_batch(crate::history::SCHEMA)?;
        db.execute_batch(crate::providers::SCHEMA)?;
        db.execute_batch(crate::effects::SCHEMA)?;
        db.execute_batch(crate::inference::SCHEMA)?;
        db.execute_batch(crate::verification::SCHEMA)?;
        db.execute_batch(crate::delegations::SCHEMA)?;
        db.execute_batch(crate::hyper::SCHEMA)?;
        db.execute_batch(crate::workflows::SCHEMA)?;
        db.execute_batch(crate::memory::SCHEMA)?;
        settings::initialize(db, origins)?;
        crate::configuration::initialize(db)?;
    }
    if db.query_row("PRAGMA quick_check(1)", [], |r| r.get::<_, String>(0))? != "ok"
        || db.prepare("PRAGMA foreign_key_check")?.exists([])?
    {
        return Err(Error::unavailable());
    }
    current_epoch(db)
}

impl Store {
    pub async fn open(path: PathBuf) -> Result<Self> {
        Self::open_with_origins(path, vec![]).await
    }

    pub async fn open_with_origins(path: PathBuf, origins: Vec<String>) -> Result<Self> {
        let (profile, admitted) = tokio::task::spawn_blocking(move || {
            let mut profile = crate::history::cutover::claim_service(path)?;
            let admitted = crate::history::cutover::attach(&mut profile).map_err(|err| {
                if profile.studio_source.is_some() && err.details["reason"] != "data_directory_busy"
                {
                    crate::profile::incompatible()
                } else {
                    err
                }
            })?;
            Ok::<_, Error>((Arc::new(profile), admitted))
        })
        .await
        .map_err(|_| Error::unavailable())??;
        let fresh = profile.fresh;
        let writer = Writer::open_owned(
            profile.file.clone(),
            256,
            Duration::from_secs(5),
            Arc::clone(&profile),
        )
        .await?;
        let init = writer
            .transact(move |tx| {
                let epoch = initialize(tx, fresh, origins)?;
                crate::history::ready(tx)?;
                crate::history::cutover::install(tx, admitted)?;
                let reservations = crate::history::cutover::PrivatePaths::load(tx)?.reservations();
                Ok((epoch, reservations))
            })
            .await;
        let (epoch, reservations) = match init {
            Ok(confirmed) => confirmed.value,
            Err(err) => {
                writer.shutdown().await?;
                return Err(err);
            }
        };
        Ok(Self {
            writer,
            view: ReadView::new(profile, epoch, reservations),
            mcp: Default::default(),
            memory_capacity: Default::default(),
            route_locks: Default::default(),
        })
    }

    pub fn epoch(&self) -> &str {
        self.view.epoch()
    }

    pub fn directory(&self) -> &Path {
        self.view.directory()
    }

    /// Immutable names excluded even if the private directory does not yet
    /// exist. Never create, probe or pin paths from this list.
    pub fn workspace_reservations(&self) -> Arc<[PathBuf]> {
        Arc::clone(&self.view.reservations)
    }

    pub fn require_project_root(&self, path: &Path) -> Result<()> {
        self.view.require_project_root(path)
    }

    /// Studio can display the verified sibling without accepting a service-supplied path.
    pub fn paired_profile(&self) -> bool {
        self.view.readers.profile.studio_source.is_some()
    }

    pub fn subscribe(&self) -> CommitSignal {
        self.writer.subscribe()
    }

    pub fn observe_writes(&self) -> Arc<crate::WriteSample> {
        self.writer.samples()
    }

    pub async fn read<R: Send + 'static>(
        &self,
        op: impl FnOnce(&Connection) -> Result<R> + Send + 'static,
    ) -> Result<R> {
        self.view.read(op).await
    }
}

impl ReadView {
    pub(crate) fn new(profile: Arc<Profile>, epoch: String, reservations: Arc<[PathBuf]>) -> Self {
        Self {
            epoch,
            reservations,
            documents: Arc::default(),
            readers: Arc::new(Readers {
                pool: Mutex::new(Vec::new()),
                permits: Arc::new(Semaphore::new(READERS)),
                profile,
            }),
        }
    }

    pub fn epoch(&self) -> &str {
        &self.epoch
    }

    pub fn directory(&self) -> &Path {
        &self.readers.profile.root
    }

    pub(crate) fn require_project_root(&self, path: &Path) -> Result<()> {
        crate::history::cutover::PrivatePaths::require_path(&self.reservations, path)
    }

    /// Every read owns a short, consistent, physically read-only SQLite snapshot.
    pub async fn read<R: Send + 'static>(
        &self,
        op: impl FnOnce(&Connection) -> Result<R> + Send + 'static,
    ) -> Result<R> {
        let readers = Arc::clone(&self.readers);
        let permit = readers
            .permits
            .clone()
            .acquire_owned()
            .await
            .map_err(|_| Error::unavailable())?;
        let epoch = self.epoch.clone();
        tokio::task::spawn_blocking(move || {
            let _permit = permit;
            let idle = readers.pool.lock().map_err(|_| Error::unavailable())?.pop();
            let mut db = match idle {
                Some(db) => db,
                None => Profile::reader(&readers.profile.file)?,
            };
            let snapshot = db.transaction()?;
            verify_epoch(&snapshot, &epoch)?;
            let result = op(&snapshot);
            snapshot.commit()?;
            readers
                .pool
                .lock()
                .map_err(|_| Error::unavailable())?
                .push(db);
            result
        })
        .await
        .map_err(|_| Error::unavailable())?
    }
}

impl Store {
    pub async fn write<R: Send + 'static>(
        &self,
        op: impl FnOnce(&Transaction<'_>) -> Result<R> + Send + 'static,
    ) -> Result<R> {
        self.schedule(crate::Priority::Normal, op).await
    }

    pub async fn schedule<R: Send + 'static>(
        &self,
        priority: crate::Priority,
        op: impl FnOnce(&Transaction<'_>) -> Result<R> + Send + 'static,
    ) -> Result<R> {
        let epoch = self.view.epoch.clone();
        self.writer
            .scheduled(priority, move |tx| {
                verify_epoch(tx, &epoch)?;
                op(tx)
            })
            .await
            .map(|committed| committed.value)
    }

    /// Replays must precede preparations that might depend on a file which has since moved.
    /// Recheck under the write lock so concurrent requests cannot both publish a result.
    pub async fn mutate(
        &self,
        mut call: Call,
        key: RequestKey,
        prepare: impl FnOnce(&Connection, &mut Call) -> Result<()> + Send + 'static,
        apply: impl FnOnce(&Connection, &Call) -> Result<Reply> + Send + 'static,
    ) -> Result<Reply> {
        let admitted = self
            .read(move |conn| {
                if !call.epoch.is_empty() {
                    verify_epoch(conn, &call.epoch)?;
                }
                if let Some(result) = key.saved(conn)? {
                    return Ok(Err(result));
                }
                call.epoch = current_epoch(conn)?;
                prepare(conn, &mut call)?;
                Ok(Ok((key, call)))
            })
            .await?;
        let (key, mut call) = match admitted {
            Ok(pending) => pending,
            Err(result) => return Ok(result),
        };
        let priority = match call.operation.as_str() {
            "cancelRun"
            | "cancelJob"
            | "stopProcess"
            | "stopSession"
            | "revokeGrant"
            | "resolveOperation"
            | "pauseHyperTask"
            | "pauseHyperObjective"
            | "stopHyperTask"
            | "stopHyperObjective"
            | "detachHyperTask"
            | "updateHyperAgent"
            | "updateHyperWorkspacePolicy"
            | "updateHyperTaskExecutionSettings"
            | "patchSession"
            | "deleteSession"
            | "deleteWorkspace"
            | "deleteHyperConversation" => crate::Priority::Control,
            "createSessionFromMessage" | "createTurn" | "submitRunInput" | "decideApproval" => {
                crate::Priority::Ready
            }
            _ => crate::Priority::Normal,
        };
        self.schedule(priority, move |tx| {
            if let Some(result) = key.saved(tx)? {
                return Ok(result);
            }
            call.now = utc_now();
            let result = apply(tx, &call)?;
            key.save(tx, &result)?;
            Ok(result)
        })
        .await
    }

    pub async fn shutdown(self) -> Result<()> {
        self.mcp.shutdown();
        // The final SQLite connection must be writable for the normal close checkpoint.
        // Drain all currently leased snapshots and stop any late clone reopening the pool.
        let _all = self
            .view
            .readers
            .permits
            .clone()
            .acquire_many_owned(READERS as u32)
            .await
            .map_err(|_| Error::unavailable())?;
        self.view.readers.permits.close();
        self.view
            .readers
            .pool
            .lock()
            .map_err(|_| Error::unavailable())?
            .clear();
        self.writer.shutdown().await?;
        Ok(())
    }
}
