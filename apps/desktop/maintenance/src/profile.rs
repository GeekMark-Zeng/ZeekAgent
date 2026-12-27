use rusqlite::{Connection, OpenFlags, OptionalExtension};
use std::{
    collections::BTreeSet,
    fs::{self, File},
    io,
    os::windows::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
};

type Result<T> = io::Result<T>;

pub fn reject(reason: &'static str) -> io::Error {
    io::Error::other(reason)
}

pub fn plain(path: &Path) -> Result<bool> {
    match fs::symlink_metadata(path) {
        Ok(m) if m.file_attributes() & 0x400 != 0 => Err(reject("link")),
        Ok(m) if m.is_file() || m.is_dir() => Ok(true),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(false),
        _ => Err(reject("path")),
    }
}

fn check_root(path: &Path) -> Result<()> {
    if !path.is_absolute()
        || path.parent().is_none()
        || path.to_string_lossy().starts_with(r"\\")
        || path
            .components()
            .any(|c| c == std::path::Component::ParentDir)
        || path
            .to_string_lossy()
            .chars()
            .any(|c| c.is_control() || matches!(c, '\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'))
    {
        return Err(reject("root"));
    }
    for p in path.ancestors() {
        if !plain(p)? || !p.is_dir() {
            return Err(reject("root"));
        }
    }
    Ok(())
}

fn scan(path: &Path) -> Result<()> {
    let mut pending = vec![path.to_owned()];
    while let Some(next) = pending.pop() {
        for item in fs::read_dir(next)? {
            let item = item?;
            if item.file_name().eq_ignore_ascii_case(".git") || !plain(&item.path())? {
                return Err(reject("unsafe"));
            }
            if item.file_type()?.is_dir() {
                pending.push(item.path());
            }
        }
    }
    Ok(())
}

pub fn locked(root: &Path) -> Result<File> {
    let path = root.join("service.lock");
    if !plain(&path)? {
        return Err(reject("lock"));
    }
    let lock = File::options()
        .read(true)
        .write(true)
        .share_mode(0)
        .custom_flags(0x00200000)
        .open(path)?;
    lock.try_lock().map_err(|_| reject("busy"))?;
    Ok(lock)
}

#[derive(Debug, PartialEq)]
pub struct Profile {
    pub home: PathBuf,
    pub config: PathBuf,
    pub dev: bool,
    pub custom: bool,
}

#[derive(Debug, PartialEq)]
pub struct Plan {
    pub targets: Vec<PathBuf>,
    pub vault: BTreeSet<String>,
    pub pair: Option<(PathBuf, String, bool)>,
    pub locks: Vec<PathBuf>,
    pub backups: usize,
    pub workspaces: usize,
    pub sessions: usize,
    fingerprint: Vec<(u64, u64, u64)>,
}

fn read(db: &Path) -> Result<Connection> {
    if !plain(db)? {
        return Err(reject("missing database"));
    }
    // The offline guard is held. Immutable SQLite opens cannot replay an
    // outstanding journal. Refuse one instead of reading a stale snapshot.
    for suffix in ["sqlite3-wal", "sqlite3-journal"] {
        let journal = db.with_extension(suffix);
        if plain(&journal)? && fs::metadata(&journal)?.len() != 0 {
            return Err(reject("busy"));
        }
    }
    // Escape the filename, including literal percent and query delimiters.
    // mode=ro alone can create a WAL and shared memory during preview.
    let mut uri = String::from("file:/");
    for byte in db.to_str().ok_or_else(|| reject("path"))?.bytes() {
        match byte {
            b'\\' => uri.push('/'),
            b'/' | b':' | b'-' | b'_' | b'.' => uri.push(byte as char),
            x if x.is_ascii_alphanumeric() => uri.push(x as char),
            x => uri.push_str(&format!("%{x:02X}")),
        }
    }
    uri.push_str("?immutable=1&mode=ro");
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY
        | OpenFlags::SQLITE_OPEN_NOFOLLOW
        | OpenFlags::SQLITE_OPEN_URI;
    let conn = Connection::open_with_flags(uri, flags).map_err(|_| reject("open"))?;
    conn.execute_batch("PRAGMA query_only=ON; PRAGMA trusted_schema=OFF;")
        .map_err(|_| reject("database"))?;
    Ok(conn)
}

fn valid_id(id: &str) -> bool {
    id.strip_prefix("master_native_")
        .or_else(|| id.strip_prefix("master_"))
        .is_some_and(|s| {
            s.len() == 32
                && s.bytes()
                    .all(|v| v.is_ascii_hexdigit() && !v.is_ascii_uppercase())
        })
}

fn populate(db: &Connection, plan: &mut Plan) -> rusqlite::Result<()> {
    let mut roots = db.prepare("SELECT canonical_root FROM zeek_workspaces")?;
    for entry in roots.query_map([], |row| row.get::<_, String>(0))? {
        let path = entry?;
        let path = Path::new(&path);
        if !path.is_absolute() {
            return Err(rusqlite::Error::InvalidPath(path.to_owned()));
        }
        let workspace = canonical_key(path);
        if plan
            .targets
            .iter()
            .any(|p| workspace.starts_with(canonical_key(p)))
        {
            return Err(rusqlite::Error::InvalidPath(path.to_owned()));
        }
        plan.workspaces += 1;
    }
    plan.sessions += db.query_row("SELECT count(*) FROM zeek_sessions", [], |r| {
        r.get::<_, usize>(0)
    })?;
    if db.query_row(
        "SELECT EXISTS(SELECT 1 FROM zeek_runs WHERE status IN ('running','queued') OR worker_owner IS NOT NULL)",
        [],|r|r.get::<_,bool>(0)
    )? {
        return Err(rusqlite::Error::InvalidQuery);
    }
    let sql = "SELECT key_id FROM zeek_credential_vault WHERE initialized=1";
    for id in db.prepare(sql)?.query_map([], |r| r.get::<_, String>(0))? {
        let id = id?;
        if !valid_id(&id) {
            return Err(rusqlite::Error::InvalidQuery);
        }
        plan.vault.insert(id);
    }
    Ok(())
}

fn canonical_key(path: &Path) -> PathBuf {
    let p = path.canonicalize().unwrap_or_else(|_| path.to_owned());
    PathBuf::from(
        p.to_string_lossy()
            .trim_start_matches(r"\\?\")
            .to_lowercase(),
    )
}

impl Plan {
    fn add(&mut self, path: PathBuf, dir: bool) -> Result<()> {
        if !plain(&path)? {
            return Ok(());
        }
        if path.is_dir() != dir {
            return Err(reject("type"));
        }
        if dir {
            scan(&path)?;
        }
        self.remember(&path)?;
        self.targets.push(path);
        Ok(())
    }
    fn remember(&mut self, path: &Path) -> Result<()> {
        let m = fs::symlink_metadata(path)?;
        self.fingerprint
            .push((m.creation_time(), m.last_write_time(), m.file_size()));
        Ok(())
    }
}

impl Profile {
    pub fn inspect(&self) -> Result<Plan> {
        check_root(&self.home)?;
        if plain(&self.config)? {
            check_root(&self.config)?;
        } else {
            check_root(self.config.parent().ok_or_else(|| reject("config"))?)?;
        }
        let mut plan = Plan {
            targets: vec![],
            locks: vec![],
            pair: None,
            vault: BTreeSet::new(),
            backups: 0,
            sessions: 0,
            workspaces: 0,
            fingerprint: vec![],
        };
        let name = if self.dev { "core-dev" } else { "core" };
        let client = if self.dev { "electron-dev" } else { "electron" };
        let source = self.home.join(name);
        let paired = self.home.join(format!("{name}.native"));
        if !plain(&source)? || !source.is_dir() {
            return Err(reject("missing profile"));
        }
        let has_pair = plain(&paired)?;
        if has_pair && !paired.is_dir() {
            return Err(reject("invalid candidate"));
        }
        let native = if has_pair { &paired } else { &source };
        let db = native.join("native.sqlite3");
        if !plain(&db)? || !plain(&native.join("service.lock"))? {
            return Err(reject("unrecognized"));
        }
        plan.locks.push(native.clone());
        if has_pair {
            plan.locks.push(source.clone());
        }
        let _locks = plan
            .locks
            .iter()
            .map(|p| locked(p))
            .collect::<Result<Vec<_>>>()?;
        if plain(&source.join("restore.pending.json"))? != has_pair
            || plain(&source.join("zeek.db"))? != has_pair
        {
            return Err(reject("unexpected migration"));
        }
        plan.add(source.clone(), true)?;
        if has_pair {
            plan.add(paired.clone(), true)?;
        }
        let browser = self.home.join(client);
        if !plain(&browser)? || !plain(&browser.join("Local State"))? {
            return Err(reject("client"));
        }
        plan.add(browser, true)?;
        let sibling = if self.dev { "core" } else { "core-dev" };
        let shared = plain(&self.home.join(sibling))?
            || plain(&self.home.join(format!("{sibling}.native")))?;
        if !shared {
            plan.add(self.config.join("connection.json"), false)?;
            plan.add(self.home.join("client-state-transfer.json"), false)?;
            if !self.custom {
                plan.add(self.home.join("EBWebView"), true)?;
            }
        }
        let logs = self.home.join("logs");
        if plain(&logs)? {
            let studio = if self.dev { "studio-dev" } else { "studio" };
            for prefix in [
                format!("{studio}.log"),
                format!("{name}.log"),
                format!("{studio}.log.process.log"),
            ] {
                for suffix in ["", ".1", ".2", ".3", ".previous"] {
                    plan.add(logs.join(format!("{prefix}{suffix}")), false)?;
                }
            }
            for entry in fs::read_dir(&logs)? {
                let item = entry?;
                let id = item.file_name();
                let label = id.to_string_lossy();
                if label
                    .strip_prefix(&format!("{studio}.log.process.log."))
                    .and_then(|s| {
                        s.strip_suffix(".shutdown.ready")
                            .or_else(|| s.strip_suffix(".shutdown"))
                    })
                    .is_some_and(|s| {
                        s.bytes()
                            .all(|b| b.is_ascii_hexdigit() || matches!(b, b'.' | b'-'))
                    })
                {
                    plan.add(item.path(), false)?;
                }
            }
        }
        let scratch = self.home.join("tmp").join("browser-previews");
        if plain(&self.home.join("tmp"))? && plain(&scratch)? {
            plan.add(scratch.join(client), true)?;
        }
        let mut bindings = BTreeSet::new();
        let backups = self.home.join("backups");
        if plain(&backups)? {
            let prefix = if self.dev { "dev-cutover-" } else { "cutover-" };
            for item in fs::read_dir(&backups)? {
                let path = item?.path();
                let Some(label) = path.file_name().and_then(|s| s.to_str()) else {
                    continue;
                };
                let migration = label.strip_prefix(prefix).is_some_and(|s| {
                    !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit() || b == b'-')
                });
                let upgrade = label
                    .strip_prefix(&format!("{name}-before-current"))
                    .is_some_and(|s| {
                        !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit() || b == b'-')
                    });
                if !(migration || upgrade) || !plain(&path)? {
                    continue;
                }
                if migration && plain(&path.join("prepared.json"))? && plain(&path.join("cold.db"))?
                {
                    let receipt: serde_json::Value =
                        serde_json::from_reader(File::open(path.join("prepared.json"))?)?;
                    if let Some(binding) = receipt["binding_sha256"].as_str() {
                        bindings.insert(binding.to_owned());
                    } else {
                        return Err(reject("receipt"));
                    }
                } else if !upgrade
                    || !plain(&path.join("inventory.json"))?
                    || !plain(&path.join("maintenance-result.json"))?
                {
                    continue;
                }
                plan.add(path, true)?;
                plan.backups += 1;
            }
        }
        let conn = read(&db)?;
        populate(&conn, &mut plan).map_err(|_| reject("workspace or active task"))?;
        if shared {
            plan.vault.clear();
        }
        let binding = conn
            .query_row(
                "SELECT digest, phase, closed_at IS NOT NULL FROM zeek_cutover WHERE id=1",
                [],
                |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, bool>(2)?,
                    ))
                },
            )
            .optional()
            .map_err(|_| reject("migration"))?;
        if has_pair {
            let Some((digest, phase, closed)) = binding else {
                return Err(reject("migration"));
            };
            if phase != "active"
                || digest.len() != 64
                || !digest.bytes().all(|b| b.is_ascii_hexdigit())
                || !bindings.contains(&digest)
            {
                return Err(reject("migration receipt"));
            }
            plan.pair = Some((paired.clone(), digest, closed));
        } else if binding.is_some() {
            return Err(reject("unverified binding"));
        }
        conn.close().map_err(|_| reject("connection"))?;
        plan.remember(&db)?;
        plan.targets.sort();
        Ok(plan)
    }
}
