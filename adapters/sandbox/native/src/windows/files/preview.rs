//! Passive workspace viewer. The bound action permits one directory listing
//! or one pinned file read. These controls are never exposed as agent tools.
use super::*;
use std::io::Read;

pub struct PreparedPreview {
    target: Prepared,
    directory: bool,
    limit: usize,
    full: bool,
    identity: [u8; 32],
}

pub enum PreviewResult {
    Directory(Vec<DirectoryEntry>),
    File { size: u64, bytes: Vec<u8> },
}

impl Files {
    pub fn prepare_preview(&self, path: &str, full: bool, limit: usize) -> Result<PreparedPreview> {
        if limit == 0 || limit > 192 * 1024 * 1024 {
            return Err(Error::FileLimit);
        }
        let directory = self.scope.visible_directory(path);
        let readable = self.scope.readable(path);
        if !directory && !readable {
            return Err(Error::FileScope);
        }
        let open = |dir| Guard::open(&self.root, &self.denied, path, dir, OpenAs::Metadata);
        let (guard, folder) = match if directory {
            open(true)
        } else {
            Err(Error::FileScope)
        } {
            Ok(item) => (item, true),
            Err(_) if readable && path != "." => {
                let item = open(false)?;
                if item.existing().is_none() {
                    return Err(io::Error::from(io::ErrorKind::NotFound).into());
                }
                (item, false)
            }
            Err(error) => return Err(error),
        };
        let identity =
            Sha256::digest(serde_json::to_vec(&guard.binding).map_err(io::Error::other)?).into();
        let target = self.prepare(
            path,
            guard,
            if folder {
                "list_directory"
            } else {
                "read_file"
            },
            Effect::FileRead,
            ("workspace-preview-v1", folder, limit, full),
        )?;
        Ok(PreparedPreview {
            target,
            directory: folder,
            limit,
            full,
            identity,
        })
    }
}

impl PreparedPreview {
    pub fn action(&self) -> &ProposedAction {
        &self.target.action
    }
    pub fn identity(&self) -> [u8; 32] {
        self.identity
    }

    pub fn verify_cached(self, grant: AuthorizedAction, live: &Authority) -> Result<()> {
        if self.directory || !self.full {
            return Err(Error::FileScope);
        }
        grant.check_proposal(self.action())?;
        let _guard = self.target.reopen(false, OpenAs::Metadata)?;
        grant.consume(live, self.action())?;
        Ok(())
    }

    pub fn read(
        self,
        grant: AuthorizedAction,
        live: impl FnOnce() -> io::Result<Authority>,
    ) -> Result<PreviewResult> {
        grant.check_proposal(self.action())?;
        let guard = self.target.reopen(self.directory, OpenAs::Read)?;
        grant.consume(&live()?, self.action())?;
        if self.directory {
            let mut items = self
                .target
                .files
                .entries(&self.target.path, &guard, &mut 0)?;
            items.retain(|e| {
                matches!(e.kind, "file" | "directory")
                    && !e
                        .path
                        .split('/')
                        .any(|n| n.eq_ignore_ascii_case(".git") || n.eq_ignore_ascii_case(".zeek"))
            });
            return Ok(PreviewResult::Directory(items));
        }
        let file = guard.existing().ok_or(Error::FileConflict)?;
        let size = file.metadata()?.len();
        let bytes = if self.full {
            guard.bounded_bytes(self.limit)?
        } else {
            let mut bytes = vec![];
            file.take(self.limit as u64).read_to_end(&mut bytes)?;
            if bytes.len() as u64 != size.min(self.limit as u64) {
                return Err(Error::FileConflict);
            }
            guard.verify_replacement()?;
            bytes
        };
        Ok(PreviewResult::File { size, bytes })
    }
}
