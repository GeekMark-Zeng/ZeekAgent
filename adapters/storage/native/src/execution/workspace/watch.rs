use super::{Error, Result, Store, Value, changed, git, json, protected, validate};
use notify::{Event, EventKind, RecommendedWatcher, RecursiveMode, Watcher};
use std::{
    path::{Path, PathBuf},
    time::Duration,
};
use tokio::{
    sync::mpsc,
    time::{Instant, timeout},
};

fn inside(metadata: &Path, file: &Path) -> bool {
    let Ok(path) = file.strip_prefix(metadata) else {
        return false;
    };
    let name = path.to_string_lossy().replace('\\', "/");
    matches!(
        name.as_str(),
        "HEAD" | "index" | "packed-refs" | "config" | "info/exclude"
    ) || name.starts_with("refs/") && !name.ends_with(".lock")
}

fn interesting(root: &Path, metadata: &[PathBuf], event: &Event) -> bool {
    !matches!(event.kind, EventKind::Access(_))
        && (event.paths.is_empty()
            || event.paths.iter().any(|file| {
                if metadata.iter().any(|known| file.starts_with(known)) {
                    return metadata
                        .iter()
                        .any(|folder| inside(folder, file) || folder == file);
                }
                if let Ok(relative) = file.strip_prefix(root) {
                    return !relative
                        .components()
                        .any(|p| p.as_os_str().eq_ignore_ascii_case(".zeek"));
                }
                false
            }))
}

/// At most one invalidation is pending. Paths, renames and contents never
/// leave the observer; the consumer must request another authorized view.
pub struct WorkspaceWatch {
    _native: RecommendedWatcher,
    registered: git::Source,
    epoch: String,
    channel: mpsc::Receiver<()>,
    sequence: u64,
}

impl WorkspaceWatch {
    pub async fn open(store: &Store, id: &str) -> Result<Self> {
        let id = id.to_owned();
        let source = store.read(move |db| git::source(db, &id)).await?;
        store.require_project_root(&source.root)?;
        let denied = protected(store)?;
        let reserved = store.workspace_reservations();
        let epoch = store.epoch().to_owned();
        let watch = tokio::task::spawn_blocking(move || {
            let metadata = zeekagent_processes::git::watch_roots(
                &source.root,
                &source.identity,
                &denied,
                &reserved,
            )
            .map_err(|_| changed())?;
            let mut roots = vec![source.root.clone()];
            let mut candidates = metadata.clone();
            candidates.sort_unstable_by_key(|v| v.components().count());
            for dir in candidates {
                if !roots.iter().any(|known| dir.starts_with(known)) {
                    roots.push(dir);
                }
            }
            let root = source.root.clone();
            let (tx, channel) = mpsc::channel(1);
            let mut native = notify::recommended_watcher(move |record: notify::Result<Event>| {
                if record.is_err()
                    || record
                        .as_ref()
                        .is_ok_and(|v| interesting(&root, &metadata, v))
                {
                    let _ = tx.try_send(());
                }
            })
            .map_err(|_| Error::unavailable())?;
            for path in roots {
                native
                    .watch(&path, RecursiveMode::Recursive)
                    .map_err(|_| Error::unavailable())?;
            }
            Ok::<_, Error>(Self {
                _native: native,
                registered: source,
                epoch,
                channel,
                sequence: 0,
            })
        })
        .await
        .map_err(|_| Error::unavailable())??;
        watch.check(store).await?;
        Ok(watch)
    }

    async fn check(&self, store: &Store) -> Result<()> {
        if self.epoch != store.epoch() {
            return Err(changed());
        }
        validate(store, self.registered.clone(), false).await
    }

    pub async fn next(&mut self, store: &Store) -> Result<Option<Value>> {
        let start = Instant::now();
        if self.sequence != 0 {
            loop {
                match timeout(Duration::from_secs(5), self.channel.recv()).await {
                    Ok(Some(())) => break,
                    Ok(None) => return Err(Error::unavailable()),
                    Err(_) => {
                        self.check(store).await?;
                        if start.elapsed() >= Duration::from_secs(15) {
                            return Ok(None);
                        }
                    }
                }
            }
            tokio::time::sleep(Duration::from_millis(75)).await;
            let _ = self.channel.try_recv();
        }
        self.check(store).await?;
        self.sequence = self
            .sequence
            .checked_add(1)
            .ok_or_else(Error::unavailable)?;
        let event = if self.sequence == 1 {
            "workspace.watch_ready"
        } else {
            "workspace.files_changed"
        };
        Ok(Some(
            json!({"event_id":crate::new_id("file_notification"),"sequence":self.sequence,"type":event,
            "timestamp":crate::utc_now(),"payload":{"workspace_id":self.registered.id}}),
        ))
    }
}
