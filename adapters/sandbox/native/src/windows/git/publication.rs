//! Publish only objects produced by the isolated repository. No untrusted
//! .git/config, executable, hook or credential helper is loaded at the destination.
use super::{actions::oid, remote::read_branch, *};
use std::io::Write;

pub(super) fn directory(scope: &mut Scope<'_>, base: &Path, path: &Path) -> Local<()> {
    scope.pin(base)?;
    let mut current = base.to_owned();
    for part in path.strip_prefix(base).map_err(|_| DENIED)?.components() {
        let Component::Normal(segment) = part else {
            return Err(DENIED);
        };
        current.push(segment);
        if !present(&current)? {
            match fs::create_dir(&current) {
                Ok(()) => {}
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {}
                Err(e) => return Err(io_status(e)),
            }
        }
        scope.pin(&current)?;
    }
    Ok(())
}

fn regular_object(sub: &str, name: &str) -> bool {
    if sub == "pack" {
        return name
            .strip_prefix("pack-")
            .and_then(|v| v.split_once('.'))
            .is_some_and(|(id, ext)| oid(id) && matches!(ext, "idx" | "pack" | "rev"));
    }
    sub.len() == 2 && oid(&(sub.to_owned() + name))
}

fn copy(from: &Path, to: &Path, size: u64) -> Local<()> {
    let mut source = ordinary(from, false)?;
    if present(to)? {
        let mut existing = ordinary(to, false)?;
        let equal = existing.metadata().map_err(io_status)?.len() == size
            && hash(&mut existing, size)? == hash(&mut source, size)?;
        return if equal { Ok(()) } else { Err(STALE) };
    }
    let mut tmp = tempfile::Builder::new()
        .prefix("zeek-obj-")
        .tempfile_in(to.parent().ok_or(DENIED)?)
        .map_err(io_status)?;
    if io::copy(&mut source.take(size + 1), &mut tmp).map_err(io_status)? != size {
        return Err(STALE);
    }
    tmp.as_file().sync_all().map_err(io_status)?;
    tmp.persist_noclobber(to).map_err(|e| io_status(e.error))?;
    Ok(())
}

fn hash(file: &mut File, size: u64) -> Local<[u8; 32]> {
    let mut sha = Sha256::new();
    if io::copy(&mut file.take(size + 1), &mut sha).map_err(io_status)? != size {
        return Err(STALE);
    }
    Ok(sha.finalize().into())
}

pub(super) fn objects(
    scope: &mut Scope<'_>,
    source: &Path,
    destination: &Path,
    fence: &mut impl FnMut() -> Local<()>,
) -> Local<()> {
    let source = source.join("objects");
    let live = destination.join("objects");
    scope.pin(&live)?;
    let mut count = 0usize;
    let mut left = 512 * 1024 * 1024u64;
    let mut batch = vec![];
    for folder in fs::read_dir(&source).map_err(io_status)? {
        scope.check()?;
        let folder = folder.map_err(io_status)?;
        let sub = folder.file_name().into_string().map_err(|_| DENIED)?;
        if sub == "info" {
            continue;
        }
        if !(sub == "pack" || sub.len() == 2 && sub.bytes().all(|b| b.is_ascii_hexdigit())) {
            return Err(DENIED);
        }
        ordinary(&folder.path(), true)?;
        let root = live.join(&sub);
        for file in fs::read_dir(folder.path()).map_err(io_status)? {
            let file = file.map_err(io_status)?;
            let name = file.file_name().into_string().map_err(|_| DENIED)?;
            if !regular_object(&sub, &name) {
                return Err(DENIED);
            }
            count += 1;
            if count > 50_000 {
                return Err(LIMIT);
            }
            let path = file.path();
            let size = ordinary(&path, false)?.metadata().map_err(io_status)?.len();
            left = left.checked_sub(size).ok_or(LIMIT)?;
            batch.push((name.ends_with(".idx"), path, root.join(name), size));
        }
    }
    // A pack cannot be discovered before its associated file is durable.
    batch.sort_by_key(|entry| entry.0);
    for (n, (_, from, to, size)) in batch.into_iter().enumerate() {
        scope.check()?;
        if n % 128 == 0 {
            fence()?;
        }
        directory(scope, &live, to.parent().ok_or(DENIED)?)?;
        copy(&from, &to, size)?;
    }
    Ok(())
}

pub(super) struct Lock {
    path: PathBuf,
    temporary: Option<PathBuf>,
    file: Option<File>,
}

impl Lock {
    pub fn new(scope: &mut Scope<'_>, base: &Path, name: &str) -> Local<Self> {
        let path = base.join(name);
        let parent = path.parent().ok_or(DENIED)?;
        directory(scope, base, parent)?;
        if present(&path)? {
            ordinary(&path, false)?;
        }
        let lock = base.join(format!("{name}.lock"));
        let file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .share_mode(1)
            .custom_flags(OPEN_REPARSE)
            .open(&lock)
            .map_err(|e| {
                if e.kind() == io::ErrorKind::AlreadyExists {
                    STALE
                } else {
                    io_status(e)
                }
            })?;
        Ok(Self {
            path,
            temporary: Some(lock),
            file: Some(file),
        })
    }
    pub fn publish(mut self, content: &[u8]) -> Local<()> {
        let path = self.temporary.as_ref().ok_or(DENIED)?;
        let mut file = self.file.take().ok_or(DENIED)?;
        file.write_all(content)
            .and_then(|_| file.sync_all())
            .map_err(io_status)?;
        drop(file);
        if bytes(path, content.len() as u64)? != content {
            return Err(STALE);
        }
        fs::rename(path, &self.path).map_err(io_status)?;
        self.temporary = None;
        Ok(())
    }
}

impl Drop for Lock {
    fn drop(&mut self) {
        drop(self.file.take());
        if let Some(path) = self.temporary.take() {
            let _ = fs::remove_file(path);
        }
    }
}

pub(super) fn lock_branch(
    scope: &mut Scope<'_>,
    common: &Path,
    branch: &str,
    expected: Option<&str>,
) -> Local<Lock> {
    let lock = Lock::new(scope, common, &format!("refs/heads/{branch}"))?;
    scope.verify()?;
    if read_branch(scope, common, branch)?.as_deref() != expected {
        return Err(STALE);
    }
    Ok(lock)
}
