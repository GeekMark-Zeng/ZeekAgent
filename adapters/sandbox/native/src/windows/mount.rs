//! The service installation remains a denied path, including for programs
//! shipped alongside it. Publish only independently authenticated files to
//! a pinned private directory, once per runtime. No workspace data is cached.
use super::{Error, Image, Pins, Result, Workspace, host::ScriptTool, paths};
use std::{
    collections::BTreeSet,
    fs,
    path::{Path, PathBuf},
    sync::{Mutex, OnceLock},
};

#[derive(Default)]
pub(super) struct Cache {
    sealed: OnceLock<Mount>,
    creating: Mutex<()>,
}

struct Mount {
    image: Image,
    _pins: Pins,
    _owned: tempfile::TempDir,
}

pub(super) struct Mirror {
    root: PathBuf,
    directories: BTreeSet<PathBuf>,
    pins: Pins,
    owner: tempfile::TempDir,
    remaining: u64,
}

impl Mirror {
    fn empty(workspace: &Workspace) -> Result<Self> {
        let mut pins = Pins::default();
        let temp = pins.directory(&std::env::temp_dir())?;
        if std::iter::once(&workspace.root)
            .chain(&workspace.denied)
            .any(|entry| temp.path.starts_with(&entry.path))
        {
            return Err(Error::FileScope);
        }
        let owner = tempfile::Builder::new()
            .prefix("zeek-engine-")
            .tempdir_in(&temp.path)?;
        let root = pins.directory(owner.path())?.path;
        Ok(Self {
            root,
            directories: BTreeSet::new(),
            pins,
            owner,
            remaining: 512 * 1024 * 1024,
        })
    }

    /// Parent directories are pinned by the caller. Copy every source
    /// through its checked handle and hash the immutable destination once.
    pub(super) fn copy(&mut self, base: &Path, source: &Path) -> Result<(paths::Target, [u8; 32])> {
        let mut input = paths::private_asset(source)?;
        let size = input.metadata()?.len();
        self.remaining = self.remaining.checked_sub(size).ok_or(Error::FileLimit)?;
        let name = source.strip_prefix(base).map_err(|_| Error::FileScope)?;
        let mut dir = self.root.clone();
        for part in name.parent().ok_or(Error::FileScope)?.components() {
            dir.push(part);
            if self.directories.insert(dir.clone()) {
                fs::create_dir(&dir)?;
                self.pins.pin_directory(&dir)?;
            }
        }
        let target = paths::inside(&self.root, name)?;
        let mut output = fs::File::create_new(&target)?;
        if std::io::copy(&mut input, &mut output)? != size {
            return Err(Error::FileConflict);
        }
        drop(output);
        self.pins.pin_file(&target, true)
    }

    fn complete(self, image: Image) -> Mount {
        Mount {
            image,
            _pins: self.pins,
            _owned: self.owner,
        }
    }

    fn seal(mut self, base: &Path, source: &Image) -> Result<Mount> {
        let (binary, sha256) = self.copy(base, &source.binary.path)?;
        if source.sha256 != sha256 {
            return Err(Error::FileConflict);
        }
        // An external project's registered interpreter remains at its own
        // location. Only the packaged project worker needs a private image.
        let tools = source
            .tools
            .iter()
            .map(|tool| ScriptTool {
                directory: tool.directory.clone(),
                readable: tool.readable.clone(),
                digest: tool.digest,
            })
            .collect();
        Ok(self.complete(Image {
            binary,
            sha256,
            installation: None,
            bundled_bootstrap: source.bundled_bootstrap,
            tools,
        }))
    }
}

impl Cache {
    fn image(
        &self,
        workspace: &Workspace,
        base: &Path,
        source: impl FnOnce() -> Result<Mount>,
    ) -> Result<&Image> {
        if workspace
            .denied
            .iter()
            .any(|item| item.path != base && super::overlaps(&item.path, base))
        {
            return Err(Error::FileScope);
        }
        if self.sealed.get().is_none() {
            let _guard = self.creating.lock().map_err(|_| Error::Cancelled)?;
            if self.sealed.get().is_none() {
                let runtime = source()?;
                self.sealed.set(runtime).map_err(|_| Error::Cancelled)?;
            }
        }
        self.sealed
            .get()
            .map(|mount| &mount.image)
            .ok_or(Error::Cancelled)
    }
}

impl Workspace {
    pub(super) fn installed(&self, name: &str) -> Result<&Image> {
        let image = self
            .backend
            .programs
            .get(name)
            .ok_or(Error::Invalid("Unregistered program."))?;
        if image.bundled_bootstrap.is_none() {
            return Ok(image);
        }
        let base = self
            .backend
            .broker
            .path
            .parent()
            .ok_or(Error::Unsupported)?;
        self.backend
            .node
            .image(self, base, || Mirror::empty(self)?.seal(base, image))
    }

    pub(super) fn project_worker(&self) -> Result<&Image> {
        let runner = self.backend.project.as_ref().ok_or(Error::Unsupported)?;
        let base = runner
            .image
            .binary
            .path
            .parent()
            .ok_or(Error::Unsupported)?;
        self.backend.worker.image(self, base, || {
            Mirror::empty(self)?.seal(base, &runner.image)
        })
    }

    pub(super) fn webkit_worker(&self) -> Result<&Image> {
        let base = self
            .backend
            .broker
            .path
            .parent()
            .ok_or(Error::Unsupported)?;
        self.backend.webkit.image(self, base, || {
            let mut mirror = Mirror::empty(self)?;
            let image = super::webkit::install(base, &mut mirror)?;
            Ok(mirror.complete(image))
        })
    }
}
