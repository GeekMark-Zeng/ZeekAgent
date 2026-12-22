//! Git writes start in a private repository. The real branch is published
//! under an expected-head lock, after a second authorization check. Once a
//! transport or a checkout might have acted, fail closed on ambiguous exit.
use super::{
    actions::{Action, failed, oid},
    broker::Host,
    publication::{self, Lock},
    remote::{self, Remote},
    *,
};
use crate::{Error, Result};

fn hash(output: &[u8]) -> Local<&str> {
    std::str::from_utf8(output)
        .map_err(|_| SOURCE)?
        .trim_end()
        .split('\n')
        .next()
        .filter(|s| oid(s))
        .ok_or(SOURCE)
}

fn file_list(raw: &[u8], allow_empty: bool) -> Local<Vec<&str>> {
    let items = raw
        .split(|b| *b == 0)
        .filter(|s| !s.is_empty())
        .map(|s| {
            let name = std::str::from_utf8(s).map_err(|_| DENIED)?;
            relative(name)?;
            Ok(name)
        })
        .collect::<Local<Vec<_>>>()?;
    if !allow_empty && items.is_empty() {
        return Err(STALE);
    }
    if items.len() > 50_000 {
        return Err(LIMIT);
    }
    Ok(items)
}

fn ordinary_tree(host: &Host<'_>, tree: &str) -> Local<()> {
    let entries = host.run(&["ls-tree", "-r", "-z", tree], MAX_STATUS)?;
    let mut names = std::collections::BTreeSet::new();
    for item in entries.split(|b| *b == 0).filter(|s| !s.is_empty()) {
        let (info, path) = std::str::from_utf8(item)
            .map_err(|_| DENIED)?
            .split_once('\t')
            .ok_or(DENIED)?;
        if !info.starts_with("100644 blob ") && !info.starts_with("100755 blob ") {
            return Err(DENIED);
        }
        relative(path)?;
        if !names.insert(path.to_lowercase()) {
            return Err(DENIED);
        }
        if names.len() > 50_000 {
            return Err(LIMIT);
        }
    }
    Ok(())
}

fn author<'a>(value: &'a str, default: &'a str) -> Local<&'a str> {
    if value.is_empty() {
        return Ok(default);
    }
    if value.contains(['<', '>']) || value.chars().any(char::is_control) || value.len() > 256 {
        return Err(DENIED);
    }
    Ok(value)
}

fn selected(
    view: &View<'_>,
    host: &Host<'_>,
    scope: &mut Scope<'_>,
    names: &[String],
) -> Local<()> {
    if view.head.is_empty() || names.len() > 50_000 || names.is_empty() {
        return Err(STALE);
    }
    let mut paths = Vec::new();
    let mut keys = std::collections::BTreeSet::new();
    for name in names {
        relative(name)?;
        if !keys.insert(name.to_lowercase()) {
            return Err(DENIED);
        }
        let file = view.repo.join(name);
        scope.allow(&file)?;
        if present(&file)? {
            scope.pin(file.parent().ok_or(DENIED)?)?;
            ordinary(&file, false)?;
        }
        paths.extend_from_slice(name.as_bytes());
        paths.push(0u8);
        if paths.len() as u64 > MAX_INDEX {
            return Err(LIMIT);
        }
    }
    let source = view.private.path().join("selected-paths");
    fs::write(&source, paths).map_err(io_status)?;
    let original = view.private.path().join("index");
    if present(&original)? {
        fs::rename(original, view.private.path().join("user-index")).map_err(io_status)?;
    }
    host.run(&["read-tree", &view.head], 128)?;
    let file = format!("--pathspec-from-file={}", source.to_str().ok_or(DENIED)?);
    host.run(
        &[
            "--literal-pathspecs",
            "add",
            "-A",
            &file,
            "--pathspec-file-nul",
        ],
        128,
    )?;
    let raw = host.run(
        &[
            "diff",
            "--cached",
            "--name-only",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "-z",
            &view.head,
            "--",
        ],
        MAX_STATUS,
    )?;
    if file_list(&raw, false)?
        .iter()
        .any(|path| !keys.contains(&path.to_lowercase()))
    {
        return Err(DENIED);
    }
    Ok(())
}

/// Selection is built from HEAD, so the resulting tree never contains
/// unrelated user staging. Update a second private copy of the actual index
/// with just the HEAD-to-tree change. A two-tree merge refuses partial staging
/// on a changed path and keeps unrelated index entries. It never checks out.
fn update_index(view: &View<'_>, host: &Host<'_>, tree: &str) -> Local<()> {
    let index = view.private.path().join("user-index");
    if !present(&index)? {
        let data = bytes(&view.private.path().join("index"), MAX_INDEX)?;
        return fs::write(index, data).map_err(io_status);
    }
    host.run_with(
        &["read-tree", "-i", "-m", &view.head, tree],
        128,
        &[("GIT_INDEX_FILE", index.to_str().ok_or(DENIED)?)],
    )
    .map_err(|code| if code == SOURCE { STALE } else { code })?;
    Ok(())
}

pub(super) fn material(
    view: &View<'_>,
    host: &Host<'_>,
    scope: &mut Scope<'_>,
    common: &Path,
    message: &str,
    paths: Option<&[String]>,
    time: Option<u64>,
) -> Local<(String, String)> {
    if let Some(paths) = paths {
        selected(view, host, scope, paths)?;
    } else {
        let changed = host.run(
            &[
                "diff",
                "--cached",
                "--name-only",
                "--no-renames",
                "--no-ext-diff",
                "--no-textconv",
                "-z",
                "--",
            ],
            MAX_STATUS,
        )?;
        file_list(&changed, false)?;
    }
    let raw = scope.text(&common.join("config"), 1024 * 1024)?;
    let name = remote::option(&raw, "user", "name")?.unwrap_or_default();
    let email = remote::option(&raw, "user", "email")?.unwrap_or_default();
    let name = author(&name, "ZeekAgent")?;
    let email = author(&email, "zeekagent@localhost")?;
    let tree = host.run(&["write-tree"], 128)?;
    let tree = hash(&tree)?;
    ordinary_tree(host, tree)?;
    if paths.is_some() {
        update_index(view, host, tree)?;
    }
    let body = view.private.path().join("MESSAGE");
    fs::write(&body, message).map_err(io_status)?;
    let mut args = vec!["commit-tree", tree];
    if !view.head.is_empty() {
        args.extend(["-p", &view.head])
    }
    args.extend(["-F", body.to_str().ok_or(DENIED)?]);
    let mut env = vec![
        ("GIT_AUTHOR_NAME", name),
        ("GIT_AUTHOR_EMAIL", email),
        ("GIT_COMMITTER_NAME", name),
        ("GIT_COMMITTER_EMAIL", email),
    ];
    let stamp = time.map(|s| format!("@{s} +0000"));
    if let Some(stamp) = stamp.as_deref() {
        env.extend([("GIT_AUTHOR_DATE", stamp), ("GIT_COMMITTER_DATE", stamp)]);
    }
    let output = host.run_with(&args, 128, &env)?;
    Ok((tree.to_owned(), hash(&output)?.to_owned()))
}

fn commit(
    view: &View<'_>,
    host: &Host<'_>,
    scope: &mut Scope<'_>,
    actual: &Value,
    message: &str,
    copy: bool,
    fence: &mut impl FnMut() -> Local<()>,
) -> Local<(String, bool)> {
    let common = Path::new(actual["common_directory"].as_str().ok_or(DENIED)?);
    let git = Path::new(actual["git_directory"].as_str().ok_or(DENIED)?);
    let index = if present(&git.join("index"))? {
        Some(ordinary(&git.join("index"), false)?)
    } else {
        None
    };
    let new = if let Some(commit) = actual["prepared_commit"].as_str() {
        commit.to_string()
    } else {
        material(view, host, scope, common, message, None, None)?.1
    };
    let base = (!view.head.is_empty()).then_some(view.head.as_str());
    scope.verify()?;
    fence()?;
    let branch = if view.branch == "HEAD" {
        Lock::new(scope, git, "HEAD")?
    } else {
        publication::lock_branch(scope, common, &view.branch, base)?
    };
    let refresh = if copy {
        Some((
            Lock::new(scope, git, "index")?,
            bytes(&view.private.path().join("user-index"), MAX_INDEX)?,
        ))
    } else {
        None
    };
    publication::objects(scope, view.private.path(), common, fence)?;
    scope.verify()?;
    fence()?;
    branch.publish(format!("{new}\n").as_bytes())?;
    drop(index);
    Ok((
        new,
        refresh.is_some_and(|(lock, data)| lock.publish(&data).is_err()),
    ))
}

fn push(
    view: &View<'_>,
    host: &Host<'_>,
    scope: &mut Scope<'_>,
    remote: &Remote,
    force: bool,
    fence: &mut impl FnMut() -> Local<()>,
) -> Result<String> {
    let destination = format!("refs/heads/{}", view.branch);
    let lease = format!(
        "--force-with-lease={destination}:{}",
        remote.head.as_deref().unwrap_or("")
    );
    let spec = format!("{}:{destination}", view.head);
    let mut args = vec![
        "push",
        "--porcelain",
        "--no-verify",
        "--no-thin",
        "--recurse-submodules=no",
    ];
    if force {
        args.push(&lease);
    }
    args.extend(["--", &remote.url, &spec]);
    scope.verify().map_err(failed)?;
    fence().map_err(failed)?;
    let result = host.run_with(&args, MAX_STATUS, &remote.env);
    if let (Some(mirror), Some(path)) = (&remote.mirror, &remote.destination) {
        // The mirror is disposable. A failure in it has not acted on the remote.
        result.map_err(failed)?;
        let raw = bytes(&mirror.path().join(&destination), 256).map_err(failed)?;
        if hash(&raw).map_err(failed)? != view.head {
            return Err(Error::FileConflict);
        }
        fence().map_err(failed)?;
        let branch = publication::lock_branch(scope, path, &view.branch, remote.head.as_deref())
            .map_err(failed)?;
        publication::objects(scope, mirror.path(), path, fence).map_err(failed)?;
        scope.verify().map_err(failed)?;
        fence().map_err(failed)?;
        branch
            .publish(format!("{}\n", view.head).as_bytes())
            .map_err(failed)?;
    } else {
        result.map_err(|_| Error::FileRecoveryRequired)?;
    }
    Ok(view.head.clone())
}

fn validate_checkout(
    scope: &mut Scope<'_>,
    view: &View<'_>,
    host: &Host<'_>,
    new: &str,
) -> Local<()> {
    ordinary_tree(host, new)?;
    let changed = host.run(
        &[
            "diff",
            "--name-only",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "-z",
            &view.head,
            new,
            "--",
        ],
        MAX_STATUS,
    )?;
    for path in file_list(&changed, true)? {
        let file = view.repo.join(path);
        scope.allow(&file)?;
        let mut current = view.repo.to_owned();
        for part in path.split('/') {
            current.push(part);
            if !present(&current)? {
                break;
            }
            if current == file {
                ordinary(&current, false)?;
            } else {
                scope.pin(&current)?;
            }
        }
    }
    if !view.run(scope, Mode::Status)?.is_empty() {
        return Err(STALE);
    }
    Ok(())
}

fn pull(
    view: &View<'_>,
    host: &Host<'_>,
    scope: &mut Scope<'_>,
    remote: &Remote,
    common: &Path,
    git: &Path,
    fence: &mut impl FnMut() -> Local<()>,
) -> Result<String> {
    let new = remote.head.as_deref().ok_or(Error::FileConflict)?;
    if new == view.head {
        return Ok(new.to_string());
    }
    fence().map_err(failed)?;
    host.run_with(
        &[
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--no-write-fetch-head",
            "--",
            &remote.url,
            new,
        ],
        MAX_STATUS,
        &remote.env,
    )
    .map_err(failed)?;
    host.run(&["merge-base", "--is-ancestor", &view.head, new], 128)
        .map_err(|_| Error::FileConflict)?;
    validate_checkout(scope, view, host, new).map_err(failed)?;
    fence().map_err(failed)?;
    let index = Lock::new(scope, git, "index").map_err(failed)?;
    let branch =
        publication::lock_branch(scope, common, &view.branch, Some(&view.head)).map_err(failed)?;
    publication::objects(scope, view.private.path(), common, fence).map_err(failed)?;
    scope.verify().map_err(failed)?;
    fence().map_err(failed)?;
    // Never replay on an ambiguous exit after checkout, including a partial
    // file update, index replacement, authority loss, or ref lock failure.
    let publish = || -> Local<()> {
        host.run(
            &[
                "read-tree",
                "-u",
                "-m",
                "--no-sparse-checkout",
                &view.head,
                new,
            ],
            128,
        )?;
        let replacement = bytes(&view.private.path().join("index"), MAX_INDEX)?;
        fence()?;
        scope.verify()?;
        index.publish(&replacement)?;
        fence()?;
        branch.publish(format!("{new}\n").as_bytes())
    };
    publish().map_err(|_| Error::FileRecoveryRequired)?;
    Ok(new.to_string())
}

pub(super) fn apply(
    view: &View<'_>,
    host: &Host<'_>,
    scope: &mut Scope<'_>,
    operation: &Action,
    actual: &Value,
    operation_id: &str,
    fence: &mut impl FnMut() -> Local<()>,
) -> Result<Value> {
    let path = |name: &str| actual[name].as_str().map(Path::new).ok_or(Error::FileScope);
    let common = path("common_directory")?;
    let git = path("git_directory")?;
    let mut diagnostics = vec![];
    let id = match operation {
        Action::Commit { message, paths, .. } => {
            let (new, preserved) =
                commit(view, host, scope, actual, message, paths.is_some(), fence)
                    .map_err(failed)?;
            if preserved {
                diagnostics.push(json!({"code":"git_index_preserved","severity":"warning",
                "message":"The commit succeeded. The original index was preserved."}));
            }
            new
        }
        Action::Sync {
            push: send,
            force,
            expected,
            ..
        } => {
            fence().map_err(failed)?;
            let url = actual["remote_url"].as_str().ok_or(Error::FileScope)?;
            let remote = Remote::prepare(scope, view, host, url).map_err(failed)?;
            let actual = remote.head.as_deref().unwrap_or("absent");
            let Some(expected) = expected else {
                fence().map_err(failed)?;
                scope.verify().map_err(failed)?;
                return Ok(json!({"remote_head":actual}));
            };
            if expected != actual {
                return Err(Error::FileConflict);
            }
            if *send {
                push(view, host, scope, &remote, *force, fence)?
            } else {
                pull(view, host, scope, &remote, common, git, fence)?
            }
        }
        _ => return Err(Error::FileScope),
    };
    Ok(
        json!({"kind":"git","operation_id":operation_id,"head":id,"branch":view.branch,"diagnostics":diagnostics}),
    )
}
