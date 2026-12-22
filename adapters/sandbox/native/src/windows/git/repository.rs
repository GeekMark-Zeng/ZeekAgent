//! Return a real repository baseline only for a verified root with a
//! committed HEAD. A subdirectory remains a snapshot even when its parent
//! is a repository. Such a snapshot never authorizes Git mutations.
use super::*;

#[derive(PartialEq)]
pub struct Repository {
    pub kind: &'static str,
    pub head: Option<String>,
    pub diagnostic: Option<&'static str>,
}

fn validate_index(scope: &mut Scope<'_>, view: &View<'_>, common: &Path) -> Local<()> {
    let config = scope.text(&common.join("config"), 1024 * 1024)?;
    if remote::option(&config, "core", "sparsecheckout")?
        .as_deref()
        .is_some_and(|s| {
            !matches!(
                s.to_ascii_lowercase().as_str(),
                "false" | "off" | "no" | "0"
            )
        })
    {
        return Err(422);
    }
    let stop = crate::StopToken::default();
    let host = broker::Host::new(scope, view, &stop)?;
    if !view.head.is_empty() && host.run(&["cat-file", "-t", &view.head], 64)? != b"commit\n" {
        return Err(STALE);
    }
    let raw = host.run(&["ls-files", "--stage", "-z", "--"], MAX_INDEX)?;
    for entry in raw.split(|b| *b == 0).filter(|s| !s.is_empty()) {
        let parts = entry.split(|b| *b == b'\t').next().ok_or(SOURCE)?;
        if parts.starts_with(b"160000 ") || !parts.ends_with(b" 0") {
            return Err(STALE);
        }
    }
    scope.verify()
}

pub fn repository(
    root: &Path,
    identity: &Value,
    denied: &[PathBuf],
    reserved: &[PathBuf],
    initial: bool,
) -> Local<Repository> {
    let expected = serde_json::from_value(identity.clone()).map_err(|_| DENIED)?;
    let _root = Files::open("git-copy", root, denied, FileScope::default())
        .and_then(|files| files.require_identity(expected))
        .map_err(|_| DENIED)?;
    let mut scope = Scope::new(denied, reserved);
    let Some((real, git, common)) = lookup(root, &mut scope)? else {
        return Ok(Repository {
            kind: "snapshot",
            head: None,
            diagnostic: None,
        });
    };
    let (id, _) = head(&mut scope, &git, &common)?;
    if real != root {
        scope.verify()?;
        return Ok(Repository {
            kind: "snapshot",
            head: (!id.is_empty()).then_some(id),
            diagnostic: Some("git_subdirectory_snapshot"),
        });
    }
    if initial {
        let view = View::prepare(root, &mut scope)?.ok_or(STALE)?;
        if view.head != id || view.repo != root {
            return Err(STALE);
        }
        validate_index(&mut scope, &view, &common)?;
    }
    scope.verify()?;
    if id.is_empty() {
        Ok(Repository {
            kind: "snapshot",
            head: None,
            diagnostic: Some("git_unborn_snapshot"),
        })
    } else {
        Ok(Repository {
            kind: "worktree",
            head: Some(id),
            diagnostic: None,
        })
    }
}
