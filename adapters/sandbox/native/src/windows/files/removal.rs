//! A deletion may remove only the approved objects from a complete captured
//! subtree. Never recurse by name while deleting. If another writer adds a
//! file, the final directory removal fails and the new entry is untouched.
use super::*;
use crate::StopToken;
use crate::windows::paths;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{File, OpenOptions},
    io::Read,
    os::windows::fs::OpenOptionsExt,
};
use windows_sys::Win32::{
    Foundation::GENERIC_READ,
    Storage::FileSystem::{
        DELETE, FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ, FILE_SHARE_WRITE, FILE_TRAVERSE,
    },
};

pub struct PreparedRemoval {
    target: Prepared,
    captured: String,
    entries: usize,
}

#[derive(Serialize)]
struct State<'a> {
    byte_length: Option<u64>,
    digest: Option<&'a str>,
    executable: Option<bool>,
    kind: &'static str,
}

#[derive(Serialize)]
struct Item<'a> {
    path: &'a str,
    state: State<'a>,
}

fn capture<'a>(
    folder: &str,
    view: &'a SnapshotManifest,
    files: &Files,
) -> Result<(Vec<Item<'a>>, String)> {
    if folder == "."
        || view.schema_version != 1
        || !files.scope.visible_directory(folder)
        || !files.scope.writable(folder, FileEffect::Delete, true)
    {
        return Err(Error::FileScope);
    }
    let prefix = format!("{folder}/");
    let mut objects = BTreeMap::new();
    for name in view
        .directories
        .iter()
        .filter(|p| *p == folder || p.starts_with(&prefix))
    {
        if objects
            .insert(
                name.as_str(),
                State {
                    kind: "directory",
                    byte_length: None,
                    digest: None,
                    executable: None,
                },
            )
            .is_some()
        {
            return Err(Error::FileConflict);
        }
    }
    if !objects.contains_key(folder) {
        return Err(Error::FileScope);
    }
    for member in view.files.iter().filter(|f| f.path.starts_with(&prefix)) {
        if objects
            .insert(
                member.path.as_str(),
                State {
                    kind: "file",
                    byte_length: Some(member.byte_length),
                    digest: Some(&member.digest),
                    executable: Some(member.executable),
                },
            )
            .is_some()
        {
            return Err(Error::FileConflict);
        }
    }
    if objects.len() > 100_000 {
        return Err(Error::FileLimit);
    }
    for (&path, state) in &objects {
        let dir = state.kind == "directory";
        if path.split('/').any(|n| {
            n.is_empty()
                || n == "."
                || n.eq_ignore_ascii_case(".git")
                || n.eq_ignore_ascii_case(".zeek")
                || n.contains('\\')
        }) || !(if dir {
            files.scope.visible_directory(path)
        } else {
            files.scope.readable(path)
        }) || !files.scope.writable(path, FileEffect::Delete, dir)
        {
            return Err(Error::FileScope);
        }
        if path != folder
            && !path.rsplit_once('/').is_some_and(|(parent, _)| {
                objects.get(parent).is_some_and(|s| s.kind == "directory")
            })
        {
            return Err(Error::FileConflict);
        }
        let target = paths::inside(&files.root.path, Path::new(path))?;
        if files
            .denied
            .iter()
            .any(|item| target.starts_with(&item.path) || item.path.starts_with(&target))
        {
            return Err(Error::FileScope);
        }
    }
    let ordered = objects
        .into_iter()
        .map(|(path, state)| Item { path, state })
        .collect::<Vec<_>>();
    let digest = text::digest(&serde_json::to_vec(&ordered).map_err(io::Error::other)?);
    Ok((ordered, digest))
}

impl Files {
    pub fn prepare_removal(
        &self,
        path: &str,
        expected: Option<&str>,
        view: &SnapshotManifest,
    ) -> Result<PreparedRemoval> {
        let (members, captured) = capture(path, view, self)?;
        if expected.is_some_and(|v| v != captured) {
            return Err(Error::FileConflict);
        }
        let guard = Guard::open(&self.root, &self.denied, path, true, OpenAs::Metadata)?;
        let mut target = self.prepare(
            path,
            guard,
            "delete_directory",
            Effect::FileDelete,
            ("directory-v1", &captured, expected),
        )?;
        target.action.high_risk = true;
        Ok(PreparedRemoval {
            target,
            captured,
            entries: members.len(),
        })
    }
}

impl Item<'_> {
    /// The validated parent is held open without FILE_SHARE_DELETE.
    fn verify(&self, root: &Path, stop: &StopToken) -> Result<File> {
        let path = paths::inside(root, Path::new(self.path))?;
        let directory = self.state.kind == "directory";
        let mut file = OpenOptions::new()
            .access_mode(
                DELETE
                    | if directory {
                        FILE_TRAVERSE | FILE_READ_ATTRIBUTES
                    } else {
                        GENERIC_READ
                    },
            )
            .custom_flags(
                FILE_FLAG_OPEN_REPARSE_POINT
                    | if directory {
                        FILE_FLAG_BACKUP_SEMANTICS
                    } else {
                        0
                    },
            )
            .share_mode(FILE_SHARE_READ | if directory { FILE_SHARE_WRITE } else { 0 })
            .open(&path)?;
        if directory {
            paths::identity(&file, true)?;
        } else {
            paths::unique_file(&file)?;
            let bytes = self.state.byte_length.ok_or(Error::FileConflict)?;
            if bytes != file.metadata()?.len() {
                return Err(Error::FileConflict);
            }
            let mut hash = Sha256::new();
            let mut buf = [0u8; 16384];
            let mut count = 0u64;
            loop {
                if stop.is_cancelled() {
                    return Err(Error::Cancelled);
                }
                let read = file.read(&mut buf)?;
                if read == 0 {
                    break;
                }
                count += read as u64;
                if count > bytes {
                    return Err(Error::FileConflict);
                }
                hash.update(&buf[..read]);
            }
            if count != bytes
                || self.state.digest != Some(&format!("sha256:{}", hex::encode(hash.finalize())))
            {
                return Err(Error::FileConflict);
            }
        }
        if paths::absolute(&path.canonicalize()?)? != path {
            return Err(Error::FileScope);
        }
        Ok(file)
    }
}

impl PreparedRemoval {
    pub fn action(&self) -> &ProposedAction {
        &self.target.action
    }
    pub fn digest(&self) -> &str {
        &self.captured
    }
    pub fn entries(&self) -> usize {
        self.entries
    }
    /// The caller has durably recorded the exact before-image. After taking
    /// the first irreversible step, every interruption requires reconciliation.
    pub fn apply(
        self,
        grant: AuthorizedAction,
        view: &SnapshotManifest,
        stop: &StopToken,
        mut live: impl FnMut() -> io::Result<Authority>,
    ) -> Result<()> {
        grant.verify(&live()?, self.action())?;
        let files = &self.target.files;
        let folder = &self.target.path;
        let (members, digest) = capture(folder, view, files)?;
        if digest != self.captured || members.len() != self.entries {
            return Err(Error::FileConflict);
        }
        let parent = folder.rsplit_once('/').map_or(".", |(p, _)| p);
        let _pinned = Guard::open(&files.root, &files.denied, parent, true, OpenAs::Metadata)?;
        let mut held = Vec::with_capacity(members.len());
        let mut names = BTreeSet::new();
        for entry in &members {
            if stop.is_cancelled() {
                return Err(Error::Cancelled);
            }
            let file = entry.verify(&files.root.path, stop)?;
            if entry.path == folder {
                if self.target.binding.directory_identity() != Some(&paths::identity(&file, true)?)
                {
                    return Err(Error::FileConflict);
                }
            } else {
                names.insert(entry.path);
            }
            held.push(file);
        }
        // A capture may intentionally hide private files or ignored paths.
        // Their mere presence makes recursive removal ineligible.
        for dir in members
            .iter()
            .filter(|entry| entry.state.kind == "directory")
        {
            if stop.is_cancelled() {
                return Err(Error::Cancelled);
            }
            for row in fs::read_dir(files.root.path.join(dir.path))? {
                let name = row?
                    .file_name()
                    .into_string()
                    .map_err(|_| Error::FileScope)?;
                let child = format!("{}/{name}", dir.path);
                if !names.remove(child.as_str()) {
                    return Err(Error::FileScope);
                }
            }
        }
        if !names.is_empty() {
            return Err(Error::FileConflict);
        }
        let mut changed = false;
        let remove = || -> Result<()> {
            while let Some(file) = held.pop() {
                if stop.is_cancelled() {
                    return Err(Error::Cancelled);
                }
                if held.is_empty() {
                    grant.consume(&live()?, self.action())?;
                    return atomic::remove(&file);
                }
                grant.verify(&live()?, self.action())?;
                atomic::remove(&file)?;
                changed = true;
            }
            Err(Error::FileConflict)
        };
        match remove() {
            Err(_) if changed => Err(Error::FileRecoveryRequired),
            other => other,
        }
    }
}
