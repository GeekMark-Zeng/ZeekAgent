use crate::profile::{Plan, Profile, locked, plain, reject};
use std::{
    fs, io,
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::Command,
};

fn finish_pair(helper: &Path, path: &Path, digest: &str, closed: bool) -> io::Result<()> {
    if !plain(helper)? {
        return Err(reject("missing migration tool"));
    }
    let run = |op: &str| -> io::Result<serde_json::Value> {
        let mut command = Command::new(helper);
        command
            .creation_flags(0x08000000)
            .arg(op)
            .arg("--target")
            .arg(path);
        if op == "cutover-complete" {
            command.arg("--binding-sha256").arg(digest);
        }
        let result = command.output()?;
        if !result.status.success() {
            return Err(reject("migration review failed"));
        }
        let state: serde_json::Value = serde_json::from_slice(&result.stdout)?;
        if state["stage"] != "active" || state["binding_sha256"] != digest {
            return Err(reject("pair changed"));
        }
        Ok(state)
    };
    let current = run("cutover-status")?;
    let result = if closed {
        current
    } else {
        run("cutover-complete")?
    };
    if !result["log"]
        .as_array()
        .is_some_and(|events| events.iter().any(|v| v["reason"] == "observation_complete"))
    {
        return Err(reject("programs still reserved"));
    }
    Ok(())
}

// Stage on the original volume. A failed rename must never destroy the other half
// of a pair. Persist the directories until the entire move has succeeded.
struct Staged(Vec<(PathBuf, PathBuf)>);
impl Staged {
    fn move_all(paths: &[PathBuf]) -> io::Result<Self> {
        let mut staged = Self(vec![]);
        for path in paths {
            let base = path.parent().ok_or_else(|| reject("parent"))?;
            let tmp = tempfile::Builder::new()
                .prefix(".studio-reset-")
                .tempdir_in(base)?;
            let dest = tmp.path().join("data");
            if !plain(path)? {
                return Err(reject("changed"));
            }
            fs::rename(path, &dest)?;
            staged.0.push((path.clone(), tmp.keep()));
        }
        Ok(staged)
    }
    fn purge(mut self) -> io::Result<()> {
        let mut failed = false;
        for (_, dir) in self.0.drain(..) {
            failed |= fs::remove_dir_all(dir).is_err();
        }
        if failed {
            return Err(reject("cleanup incomplete"));
        }
        Ok(())
    }
}
impl Drop for Staged {
    fn drop(&mut self) {
        for (path, tmp) in self.0.iter().rev() {
            if fs::rename(tmp.join("data"), path).is_ok() {
                let _ = fs::remove_dir(tmp);
            }
        }
    }
}

pub fn apply(profile: &Profile, plan: &Plan, migrate: &Path) -> io::Result<()> {
    if profile.inspect()? != *plan {
        return Err(reject("changed"));
    }
    if let Some((path, digest, closed)) = &plan.pair {
        finish_pair(migrate, path, digest, *closed)?;
        let current = profile.inspect()?;
        if current.pair.as_ref() != Some(&(path.clone(), digest.clone(), true))
            || current.targets != plan.targets
            || current.vault != plan.vault
        {
            return Err(reject("migration"));
        }
    }
    // No running service may own a profile being retired. Windows does not
    // allow a directory rename while one of its children is open exclusively.
    let guards = plan
        .locks
        .iter()
        .map(|p| locked(p))
        .collect::<io::Result<Vec<_>>>()?;
    drop(guards);
    let staged = Staged::move_all(&plan.targets)?;
    // Overrides can be copies of a daily profile, never remove shared vault roots from one.
    let vault = if profile.custom {
        Ok(())
    } else {
        crate::credentials::remove(&plan.vault)
    };
    staged.purge()?;
    vault
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interrupted_staging_restores_preceding_entries() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("connection.json");
        fs::write(&file, "original").unwrap();
        assert!(Staged::move_all(&[file.clone(), dir.path().join("missing")]).is_err());
        assert_eq!(fs::read_to_string(file).unwrap(), "original");
    }
}
