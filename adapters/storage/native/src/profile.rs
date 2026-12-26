//! Profile admission runs before SQLite can create a WAL or touch an old service database.

use std::fs::{self, File, OpenOptions};
use std::io::ErrorKind;
use std::path::{Path, PathBuf};

use rusqlite::{Connection, OpenFlags};
use serde_json::json;

use crate::{Error, Result};

pub(crate) const APP_ID: i64 = 0x5a414732;
pub(crate) const REVISION: i64 = 1;
const FILENAME: &str = "native.sqlite3";

pub(crate) struct Profile {
    pub root: PathBuf,
    pub file: PathBuf,
    pub fresh: bool,
    _lock: File,
    pub(crate) switch_pins: Vec<File>,
    pub(crate) studio_source: Option<PathBuf>,
}

pub(crate) fn incompatible() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "Use a separate native profile or perform offline migration.",
    )
    .details(json!({"reason":"database_incompatible"}))
}

fn busy() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "Another service owns this data directory.",
    )
    .details(json!({"reason":"data_directory_busy"}))
}

pub(crate) fn require_single_link(path: &Path) -> Result<()> {
    let file = File::open(path).map_err(|_| incompatible())?;
    one_link(&file)
}

pub(crate) fn one_link(file: &File) -> Result<()> {
    #[cfg(windows)]
    let links = winapi_util::file::information(file)
        .map_err(|_| incompatible())?
        .number_of_links();
    #[cfg(unix)]
    let links = {
        use std::os::unix::fs::MetadataExt;
        file.metadata().map_err(|_| incompatible())?.nlink()
    };
    #[cfg(not(any(unix, windows)))]
    let links = 0;
    if links != 1 {
        return Err(incompatible());
    }
    Ok(())
}

pub(crate) fn regular_metadata(meta: &fs::Metadata, dir: bool) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if meta.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    !meta.is_symlink() && if dir { meta.is_dir() } else { meta.is_file() }
}

pub(crate) fn pin_directory(path: &Path) -> Result<File> {
    if !plain(path, true)? {
        return Err(incompatible());
    }
    let mut open = OpenOptions::new();
    open.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        const OPEN_REPARSE_POINT: u32 = 0x00200000;
        const BACKUP_SEMANTICS: u32 = 0x02000000;
        const TRAVERSE_ATTRIBUTES: u32 = 0x20 | 0x80;
        // Deny deletion or renaming of every parent. Replacing a child uses
        // FILE_ADD_FILE on the parent, which requires write sharing on Windows.
        open.access_mode(TRAVERSE_ATTRIBUTES)
            .share_mode(3)
            .custom_flags(OPEN_REPARSE_POINT | BACKUP_SEMANTICS);
    }
    let file = open.open(path).map_err(|_| incompatible())?;
    if !regular_metadata(&file.metadata().map_err(|_| incompatible())?, true) {
        return Err(incompatible());
    }
    Ok(file)
}

pub(crate) fn plain(path: &Path, directory: bool) -> Result<bool> {
    let meta = match fs::symlink_metadata(path) {
        Ok(meta) => meta,
        Err(err) if err.kind() == ErrorKind::NotFound => return Ok(false),
        Err(_) => return Err(Error::unavailable()),
    };
    if !regular_metadata(&meta, directory) {
        return Err(incompatible());
    }
    Ok(true)
}

pub(crate) fn service_lock(root: &Path) -> Result<File> {
    let path = root.join("service.lock");
    plain(&path, false)?;
    let mut options = OpenOptions::new();
    options.create(true).read(true).write(true).truncate(false);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        options.share_mode(0).custom_flags(0x00200000);
    }
    let lock = options.open(path).map_err(|err| {
        if matches!(err.raw_os_error(), Some(32 | 33)) {
            busy()
        } else {
            Error::unavailable()
        }
    })?;
    lock.try_lock().map_err(|_| busy())?;
    one_link(&lock)?;
    Ok(lock)
}

impl Profile {
    pub fn claim(root: PathBuf) -> Result<Self> {
        Self::claim_for(root, None)
    }

    /// Redirection may only open an existing, independently prepared database.
    pub(crate) fn claim_for(root: PathBuf, studio_source: Option<PathBuf>) -> Result<Self> {
        if !root.is_absolute() || root.parent().is_none() {
            return Err(incompatible());
        }
        if !plain(&root, true)? {
            if studio_source.is_some() {
                return Err(incompatible());
            }
            fs::create_dir_all(&root).map_err(|_| Error::unavailable())?;
        }
        let root = fs::canonicalize(&root).map_err(|_| Error::unavailable())?;
        if root.parent().is_none() || !plain(&root, true)? {
            return Err(incompatible());
        }
        let file = root.join(FILENAME);
        let fresh = !plain(&file, false)?;
        if studio_source.is_some() && fresh {
            return Err(incompatible());
        }
        Self::validate_paths(&root, fresh)?;
        let lock = service_lock(&root)?;
        Self::validate_paths(&root, fresh)?;
        if !fresh {
            let db = Self::reader(&file).map_err(|_| incompatible())?;
            let (app, version) = db.query_row(
                "SELECT application_id,user_version FROM pragma_application_id,pragma_user_version",
                [],
                |r| Ok((r.get::<_,i64>(0)?,r.get::<_,i64>(1)?)),
            ).map_err(|_| incompatible())?;
            if (app, version) != (APP_ID, REVISION) {
                return Err(incompatible());
            }
            crate::store::verify_layout(&db).map_err(|_| incompatible())?;
        }
        Ok(Self {
            root,
            file,
            fresh,
            _lock: lock,
            switch_pins: vec![],
            studio_source,
        })
    }

    fn validate_paths(root: &Path, fresh: bool) -> Result<()> {
        for path in fs::read_dir(root).map_err(|_| Error::unavailable())? {
            let entry = path.map_err(|_| Error::unavailable())?;
            let name = entry.file_name().to_string_lossy().to_ascii_lowercase();
            if name == "service.lock" {
                continue;
            }
            if fresh || name.starts_with("zeek.db") || name.contains("restore") {
                return Err(incompatible());
            }
            if name.starts_with(FILENAME) {
                plain(&entry.path(), false)?;
                require_single_link(&entry.path())?;
            }
        }
        Ok(())
    }

    pub fn reader(path: &Path) -> Result<Connection> {
        let db = Connection::open_with_flags(
            path,
            OpenFlags::SQLITE_OPEN_READ_ONLY
                | OpenFlags::SQLITE_OPEN_NO_MUTEX
                | OpenFlags::SQLITE_OPEN_NOFOLLOW,
        )?;
        db.pragma_update(None, "query_only", true)?;
        db.pragma_update(None, "trusted_schema", false)?;
        db.busy_timeout(std::time::Duration::from_secs(5))?;
        Ok(db)
    }
}
