//! Metadata is committed after immutable bytes have been verified. Track
//! prepared publishers across that interval, including worker cancellation.
//! Only a writer that just checked every durable digest reference can claim
//! an exclusive unlink. Blocking filesystem work stays outside the writer.
use super::{Error, Result, blob_path, fs, plain};
use std::{
    collections::BTreeMap,
    path::{Path, PathBuf},
    sync::{Condvar, Mutex},
    time::Duration,
};

#[derive(Default)]
struct Use {
    readers: usize,
    deleting: bool,
}

static ACTIVE: Mutex<BTreeMap<PathBuf, Use>> = Mutex::new(BTreeMap::new());
static RELEASED: Condvar = Condvar::new();

pub(crate) struct Hold(PathBuf);
pub(crate) struct Reclaim {
    path: PathBuf,
    pub digest: String,
}

impl Hold {
    pub(crate) fn publish(root: &Path, hash: &str) -> Result<Self> {
        let file = path(root, hash)?;
        let guard = ACTIVE.lock().map_err(|_| Error::unavailable())?;
        let (mut uses, _) = RELEASED
            .wait_timeout_while(guard, Duration::from_secs(10), |active| {
                active.get(&file).is_some_and(|state| state.deleting)
            })
            .map_err(|_| Error::unavailable())?;
        let row = uses.entry(file.clone()).or_default();
        if row.deleting {
            return Err(Error::unavailable());
        }
        row.readers = row.readers.checked_add(1).ok_or_else(Error::unavailable)?;
        Ok(Self(file))
    }
}

impl Drop for Hold {
    fn drop(&mut self) {
        if let Ok(mut active) = ACTIVE.lock()
            && let Some(state) = active.get_mut(&self.0)
        {
            state.readers -= 1;
            if state.readers == 0 {
                active.remove(&self.0);
            }
        }
    }
}

impl Reclaim {
    pub(crate) fn reserve(root: &Path, digest: String) -> Result<Option<Self>> {
        let file = path(root, &digest)?;
        let mut active = ACTIVE.lock().map_err(|_| Error::unavailable())?;
        if active.contains_key(&file) {
            return Ok(None);
        }
        active.insert(
            file.clone(),
            Use {
                readers: 0,
                deleting: true,
            },
        );
        Ok(Some(Self { path: file, digest }))
    }

    pub(crate) fn unlink(&self, root: &Path) -> Result<bool> {
        let file = blob_path(root, &self.digest)?;
        if file != self.path {
            return Err(Error::unavailable());
        }
        if !plain(&file, false)? {
            return Ok(false);
        }
        fs::remove_file(file).map_err(|_| Error::unavailable())?;
        Ok(true)
    }
}

impl Drop for Reclaim {
    fn drop(&mut self) {
        if let Ok(mut active) = ACTIVE.lock() {
            active.remove(&self.path);
            RELEASED.notify_all();
        }
    }
}

fn path(root: &Path, digest: &str) -> Result<PathBuf> {
    Ok(root.join("blobs").join(super::blob_name(digest)?))
}
