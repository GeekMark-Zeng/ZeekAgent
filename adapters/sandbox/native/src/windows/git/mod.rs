//! Private Git metadata views for the change inspector and the typed broker.
//! Ignore untrusted project configuration, hooks, filters and user helpers.
mod actions;
mod broker;
mod mutation;
mod publication;
mod remote;
mod repository;
pub use repository::{Repository, repository};
#[cfg(test)]
mod commands;
mod tools;
pub use actions::{Prepared, Tree};
use std::{
    collections::BTreeMap,
    fs::{self, File, OpenOptions},
    io::{self, Read},
    os::windows::fs::{MetadataExt, OpenOptionsExt},
    path::{Component, Path, PathBuf, Prefix},
    time::{Duration, Instant},
};
#[cfg(test)]
use std::{os::windows::process::CommandExt, process::Command};

use crate::{Files, WorkspaceIdentity};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tempfile::TempDir;
use zeekagent_security::FileScope;

type Local<T> = std::result::Result<T, u16>;
pub type Output = (Value, Option<[Vec<u8>; 2]>);
const SOURCE: u16 = 503;
const DENIED: u16 = 403;
const STALE: u16 = 409;
const LIMIT: u16 = 413;
const MAX_STATUS: u64 = 4 * 1024 * 1024;
const MAX_FILE: u64 = 64 * 1024 * 1024;
const MAX_INDEX: u64 = 32 * 1024 * 1024;
const REPARSE: u32 = 0x400;
const OPEN_REPARSE: u32 = 0x00200000;
const DIRECTORY: u32 = 0x02000000;
#[cfg(test)]
const HIDDEN: u32 = 0x08000000;
const GIT: &str = r"C:\Program Files\Git\mingw64\bin\git.exe";

fn io_status(e: io::Error) -> u16 {
    match e.kind() {
        io::ErrorKind::PermissionDenied => DENIED,
        io::ErrorKind::NotFound => STALE,
        _ => SOURCE,
    }
}

fn local(path: &Path) -> Local<()> {
    let mut parts = path.components();
    if !matches!(parts.next(),Some(Component::Prefix(p)) if matches!(p.kind(),Prefix::Disk(_)))
        || !matches!(parts.next(), Some(Component::RootDir))
    {
        return Err(DENIED);
    }
    for part in parts {
        if !matches!(part,Component::Normal(name) if name.to_str().is_some_and(clean_component)) {
            return Err(DENIED);
        }
    }
    Ok(())
}

fn clean_component(part: &str) -> bool {
    let stem = part
        .split('.')
        .next()
        .unwrap_or("")
        .trim_end()
        .to_ascii_lowercase();
    !part.is_empty()
        && !part.ends_with([' ', '.'])
        && !part.contains([':', '\\', '/', '\0'])
        && !part.chars().any(char::is_control)
        && !matches!(
            stem.as_str(),
            "nul" | "con" | "aux" | "prn" | "conin$" | "conout$"
        )
        && !(stem.len() == 4
            && (stem.starts_with("com") || stem.starts_with("lpt"))
            && stem.as_bytes()[3].is_ascii_digit())
}

fn relative(path: &str) -> Local<()> {
    if path.split('/').all(|s| {
        clean_component(s) && !s.eq_ignore_ascii_case(".zeek") && !s.eq_ignore_ascii_case(".git")
    }) {
        Ok(())
    } else {
        Err(DENIED)
    }
}

fn fold(path: &Path) -> String {
    path.to_string_lossy()
        .trim_start_matches(r"\\?\")
        .replace('/', r"\")
        .trim_end_matches('\\')
        .to_lowercase()
}

fn contained(root: &Path, candidate: &Path) -> bool {
    let base = fold(root);
    let path = fold(candidate);
    under(&base, &path)
}

fn under(base: &str, path: &str) -> bool {
    path == base
        || path
            .strip_prefix(base)
            .is_some_and(|tail| tail.starts_with('\\'))
}

fn ordinary(path: &Path, directory: bool) -> Local<File> {
    let flags = OPEN_REPARSE | if directory { DIRECTORY } else { 0 };
    let mut options = OpenOptions::new();
    options
        .read(true)
        .custom_flags(flags)
        .share_mode(if directory { 3 } else { 1 });
    if directory {
        options.access_mode(0x80);
    }
    let file = options.open(path).map_err(io_status)?;
    let meta = file.metadata().map_err(io_status)?;
    if meta.file_attributes() & REPARSE != 0
        || meta.is_dir() != directory
        || !directory && (!meta.is_file() || super::paths::unique_file(&file).is_err())
    {
        return Err(DENIED);
    }
    Ok(file)
}

fn present(path: &Path) -> Local<bool> {
    match path.symlink_metadata() {
        Ok(meta) if meta.file_attributes() & REPARSE != 0 => Err(DENIED),
        Ok(_) => Ok(true),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(false),
        Err(e) => Err(io_status(e)),
    }
}

fn bytes(path: &Path, limit: u64) -> Local<Vec<u8>> {
    let file = ordinary(path, false)?;
    let size = file.metadata().map_err(io_status)?.len();
    if size > limit {
        return Err(LIMIT);
    }
    let mut out = Vec::new();
    out.try_reserve_exact(size as usize).map_err(|_| LIMIT)?;
    file.take(size + 1)
        .read_to_end(&mut out)
        .map_err(io_status)?;
    if out.len() as u64 != size {
        return Err(STALE);
    }
    Ok(out)
}

struct Scope<'a> {
    denied: &'a [PathBuf],
    reserved: Vec<String>,
    pins: BTreeMap<PathBuf, File>,
    metadata: BTreeMap<PathBuf, Option<(u64, [u8; 32])>>,
    deadline: Instant,
}

impl<'a> Scope<'a> {
    fn new(denied: &'a [PathBuf], reserved: &[PathBuf]) -> Self {
        Self {
            denied,
            reserved: reserved.iter().map(|p| fold(p)).collect(),
            pins: BTreeMap::new(),
            metadata: BTreeMap::new(),
            deadline: Instant::now() + Duration::from_secs(20),
        }
    }

    fn check(&self) -> Local<()> {
        if Instant::now() >= self.deadline {
            Err(504)
        } else {
            Ok(())
        }
    }

    fn allow(&self, path: &Path) -> Local<()> {
        self.check()?;
        local(path)?;
        let key = fold(path);
        if self.denied.iter().any(|d| under(&fold(d), &key))
            || self.reserved.iter().any(|d| under(d, &key))
        {
            return Err(DENIED);
        }
        Ok(())
    }

    /// An origin cannot overlap a private path in either direction. Check
    /// this before asking for approval and again at the execution fence.
    fn check_origin(&self, path: &Path, repo: &Path) -> Local<()> {
        self.allow(path)?;
        let key = fold(path);
        if contained(path, repo)
            || contained(repo, path)
            || self.denied.iter().any(|deny| contained(path, deny))
            || self.reserved.iter().any(|deny| under(&key, deny))
        {
            return Err(DENIED);
        }
        Ok(())
    }

    /// A linked worktree or local bare repository can name a directory
    /// outside the project. Reject short-name aliases after pinning, before
    /// opening metadata. Reserved names themselves are never opened.
    fn external(&mut self, path: &Path) -> Local<()> {
        self.pin(path)?;
        if fold(&path.canonicalize().map_err(io_status)?) != fold(path) {
            return Err(DENIED);
        }
        Ok(())
    }

    /// Keep the directory handles open without delete sharing until Git exits.
    fn pin(&mut self, path: &Path) -> Local<()> {
        self.allow(path)?;
        for parent in path.ancestors().collect::<Vec<_>>().into_iter().rev() {
            if !self.pins.contains_key(parent) {
                self.pins.insert(parent.to_owned(), ordinary(parent, true)?);
            }
        }
        Ok(())
    }

    fn read(&mut self, path: &Path, limit: u64) -> Local<Option<Vec<u8>>> {
        self.allow(path)?;
        let parent = path.parent().ok_or(DENIED)?;
        if present(parent)? {
            self.pin(parent)?;
        }
        let data = if present(path)? {
            Some(bytes(path, limit)?)
        } else {
            None
        };
        self.metadata.insert(
            path.to_owned(),
            data.as_ref()
                .map(|v| (v.len() as u64, Sha256::digest(v).into())),
        );
        Ok(data)
    }

    fn text(&mut self, path: &Path, limit: u64) -> Local<String> {
        let data = self.read(path, limit)?.ok_or(SOURCE)?;
        String::from_utf8(data).map_err(|_| SOURCE)
    }

    fn verify(&self) -> Local<()> {
        for (path, expected) in &self.metadata {
            self.check()?;
            let Some((n, sum)) = expected else {
                if present(path)? {
                    return Err(STALE);
                }
                continue;
            };
            let data = bytes(path, *n)?;
            if data.len() as u64 != *n || <[u8; 32]>::from(Sha256::digest(&data)) != *sum {
                return Err(STALE);
            }
        }
        Ok(())
    }
}

fn lookup<'a>(
    root: &'a Path,
    scope: &mut Scope<'_>,
) -> Local<Option<(&'a Path, PathBuf, PathBuf)>> {
    scope.pin(root)?;
    for repo in root.ancestors() {
        let link = repo.join(".git");
        scope.allow(&link)?;
        if !present(&link)? {
            continue;
        }
        if link.is_dir() {
            scope.pin(&link)?;
            return Ok(Some((repo, link.clone(), link)));
        }
        // A worktree link must point into .git/worktrees/<id> and agree
        // with its exact backlink. Never follow an arbitrary commondir.
        let data = scope.text(&link, 4096)?;
        let dir = PathBuf::from(data.trim_end().strip_prefix("gitdir: ").ok_or(DENIED)?);
        scope.external(&dir)?;
        let parent = dir.parent().ok_or(DENIED)?;
        let common = parent.parent().ok_or(DENIED)?;
        if parent.file_name().is_none_or(|p| p != "worktrees")
            || common.file_name().is_none_or(|p| p != ".git")
        {
            return Err(DENIED);
        }
        if !matches!(
            scope.text(&dir.join("commondir"), 4096)?.trim_end(),
            "../.." | r"..\.."
        ) {
            return Err(DENIED);
        }
        let back = scope.text(&dir.join("gitdir"), 4096)?;
        if fold(Path::new(back.trim_end())) != fold(&link) {
            return Err(DENIED);
        }
        return Ok(Some((repo, dir.clone(), common.to_owned())));
    }
    Ok(None)
}

fn head(scope: &mut Scope<'_>, dir: &Path, common: &Path) -> Local<(String, String)> {
    let mut value = scope.text(&dir.join("HEAD"), 1024)?.trim_end().to_owned();
    let name = value
        .strip_prefix("ref: refs/heads/")
        .unwrap_or("HEAD")
        .to_string();
    for _ in 0..8 {
        if matches!(value.len(), 40 | 64)
            && value
                .bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
        {
            return Ok((value, name));
        }
        let key = value
            .strip_prefix("ref: ")
            .filter(|s| s.starts_with("refs/"))
            .ok_or(SOURCE)?;
        relative(key)?;
        if let Some(raw) = scope.read(&common.join(key), 1024)? {
            value = String::from_utf8(raw)
                .map_err(|_| SOURCE)?
                .trim_end()
                .to_owned();
            continue;
        }
        let packed = scope
            .read(&common.join("packed-refs"), MAX_STATUS)?
            .unwrap_or_default();
        let refs = std::str::from_utf8(&packed).map_err(|_| SOURCE)?;
        match refs
            .lines()
            .filter_map(|s| s.split_once(' '))
            .find(|(_, r)| *r == key)
        {
            Some((id, _)) => value = id.into(),
            None if key.starts_with("refs/heads/") => return Ok((String::new(), name)),
            _ => return Err(SOURCE),
        }
    }
    Err(SOURCE)
}

fn private_config(raw: &str, object_id: &str) -> Local<String> {
    let mut section = String::new();
    let mut options = BTreeMap::new();
    let mut format = if object_id.len() == 64 {
        "sha256"
    } else {
        "sha1"
    };
    for line in raw.lines() {
        let line = line.trim();
        if line.starts_with('[') {
            section = line.trim_matches(['[', ']']).trim().to_ascii_lowercase();
            continue;
        }
        let (name, value) = line.split_once('=').unwrap_or((line, "true"));
        let key = name.trim().to_ascii_lowercase();
        let value = value
            .split(['#', ';'])
            .next()
            .unwrap_or("")
            .trim()
            .trim_matches('"')
            .to_ascii_lowercase();
        if section == "extensions" && key == "objectformat" {
            let recorded = match value.as_str() {
                "sha1" => "sha1",
                "sha256" => "sha256",
                _ => return Err(SOURCE),
            };
            if !object_id.is_empty() && recorded != format {
                return Err(SOURCE);
            }
            format = recorded;
            continue;
        }
        if section != "core" || !matches!(&*key, "autocrlf" | "eol" | "ignorecase" | "filemode") {
            continue;
        }
        let value = match value.as_str() {
            "true" | "yes" | "on" | "1" => "true",
            "false" | "no" | "off" | "0" => "false",
            "input" if key == "autocrlf" => "input",
            s @ ("lf" | "crlf" | "native") if key == "eol" => s,
            _ => return Err(SOURCE),
        };
        options.insert(key, value.to_owned());
    }
    let mut config = format!(
        "[core]\nrepositoryFormatVersion = {}\nbare = false\nfilemode = false\n\
         autocrlf = false\nfsmonitor = false\nhooksPath = NUL\nattributesFile = NUL\n\
         untrackedCache = false\n",
        u8::from(format == "sha256")
    );
    for (key, value) in options {
        config.push_str(&format!("{key} = {value}\n"));
    }
    config.push_str("[diff]\nrenames = false\n[protocol]\nallow = never\n[gc]\nauto = 0\n");
    if format == "sha256" {
        config.push_str("[extensions]\nobjectFormat = sha256\n");
    }
    Ok(config)
}

struct View<'a> {
    repo: &'a Path,
    private: TempDir,
    prefix: String,
    head: String,
    branch: String,
    index: String,
}

impl<'a> View<'a> {
    fn prepare(root: &'a Path, scope: &mut Scope<'_>) -> Local<Option<Self>> {
        let Some((repo, dir, common)) = lookup(root, scope)? else {
            return Ok(None);
        };
        let prefix = root
            .strip_prefix(repo)
            .map_err(|_| DENIED)?
            .to_str()
            .ok_or(DENIED)?
            .replace('\\', "/");
        if !prefix.is_empty() {
            relative(&prefix)?;
        }
        let (head, branch) = head(scope, &dir, &common)?;
        let config = private_config(&scope.text(&common.join("config"), 1024 * 1024)?, &head)?;
        let source = scope.read(&dir.join("index"), MAX_INDEX)?;
        let index = hex::encode(Sha256::digest(source.as_deref().unwrap_or_default()));
        let objects = common.join("objects");
        scope.pin(&objects)?;
        for subdir in ["info", "pack"] {
            let sub = objects.join(subdir);
            if present(&sub)? {
                scope.pin(&sub)?;
            }
        }
        if present(&objects.join("info/alternates"))?
            || present(&objects.join("info/http-alternates"))?
        {
            return Err(DENIED);
        }
        let tmp = std::env::temp_dir();
        local(&tmp)?;
        if contained(repo, &tmp) {
            return Err(DENIED);
        }
        let temp = tempfile::Builder::new()
            .prefix("zeek-git-read-")
            .tempdir_in(tmp)
            .map_err(io_status)?;
        let path = temp.path();
        for sub in ["objects", "refs", "info"] {
            fs::create_dir(path.join(sub)).map_err(io_status)?;
        }
        fs::write(path.join("config"), config).map_err(io_status)?;
        let reference = if head.is_empty() {
            "ref: refs/heads/unborn"
        } else {
            &head
        };
        fs::write(path.join("HEAD"), format!("{reference}\n")).map_err(io_status)?;
        if let Some(data) = source {
            // Git uses the index timestamp to identify racily clean files.
            // A freshly copied index can otherwise hide a same-size edit
            // made in the same timestamp tick as the original staging.
            let source = ordinary(&dir.join("index"), false)?;
            let modified = source
                .metadata()
                .and_then(|m| m.modified())
                .map_err(io_status)?;
            let dest = path.join("index");
            fs::write(&dest, data).map_err(io_status)?;
            File::options()
                .write(true)
                .open(dest)
                .and_then(|f| f.set_modified(modified))
                .map_err(io_status)?;
        }
        for name in ["info/exclude", "shallow"] {
            if let Some(data) = scope.read(&common.join(name), 1024 * 1024)? {
                fs::write(path.join(name), data).map_err(io_status)?;
            }
        }
        fs::create_dir(path.join("objects/info")).map_err(io_status)?;
        fs::write(
            path.join("objects/info/alternates"),
            format!("{}\n", objects.to_str().ok_or(SOURCE)?.replace('\\', "/")),
        )
        .map_err(io_status)?;
        Ok(Some(Self {
            repo,
            private: temp,
            prefix,
            head,
            branch,
            index,
        }))
    }

    fn selected(&self, path: &str) -> String {
        if self.prefix.is_empty() {
            if path.is_empty() {
                ".".into()
            } else {
                format!("./{path}")
            }
        } else if path.is_empty() {
            format!("./{}", self.prefix)
        } else {
            format!("./{}/{path}", self.prefix)
        }
    }

    fn local<'b>(&self, value: &'b [u8]) -> Local<&'b str> {
        let raw = std::str::from_utf8(value).map_err(|_| SOURCE)?;
        let path = if self.prefix.is_empty() {
            raw
        } else {
            raw.strip_prefix(&self.prefix)
                .and_then(|s| s.strip_prefix('/'))
                .ok_or(DENIED)?
        };
        relative(path)?;
        Ok(path)
    }

    fn run(&self, scope: &Scope<'_>, mode: Mode<'_>) -> Local<Vec<u8>> {
        let stop = crate::StopToken::default();
        let host = broker::Host::new(scope, self, &stop)?;
        match mode {
            Mode::Status => host.run(
                &[
                    "--literal-pathspecs",
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "--untracked-files=all",
                    "--ignored=no",
                    "--no-renames",
                    "--ignore-submodules=all",
                    "--",
                    &self.selected(""),
                ],
                MAX_STATUS,
            ),
            Mode::Diff { staged, path } => {
                let mut args = vec![
                    "--literal-pathspecs",
                    "diff",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--no-color",
                    "--no-renames",
                    "--ignore-submodules=all",
                ];
                if path.is_some() {
                    args.push("--unified=2147483647")
                } else {
                    args.extend(["--numstat", "-z"]);
                }
                if staged {
                    args.push("--cached");
                    if !self.head.is_empty() {
                        args.push(&self.head)
                    }
                }
                let selection = self.selected(path.unwrap_or(""));
                args.extend(["--", selection.as_str()]);
                host.run(
                    &args,
                    if path.is_some() {
                        MAX_FILE * 2 + MAX_STATUS
                    } else {
                        MAX_STATUS
                    },
                )
            }
        }
    }
}

enum Mode<'a> {
    Status,
    Diff { staged: bool, path: Option<&'a str> },
}

fn path(view: &View<'_>, raw: &[u8]) -> Local<Option<String>> {
    let raw = std::str::from_utf8(raw).map_err(|_| SOURCE)?;
    if raw
        .split('/')
        .any(|part| part.eq_ignore_ascii_case(".zeek") || part.eq_ignore_ascii_case(".git"))
    {
        return Ok(None);
    }
    Ok(Some(view.local(raw.as_bytes())?.into()))
}

fn stats(scope: &Scope<'_>, view: &View<'_>, staged: bool) -> Local<BTreeMap<String, Value>> {
    let data = view.run(scope, Mode::Diff { staged, path: None })?;
    let mut changes = BTreeMap::new();
    for row in data.split(|b| *b == 0).filter(|s| !s.is_empty()) {
        let mut fields = row.splitn(3, |b| *b == b'\t');
        let add = fields.next().ok_or(SOURCE)?;
        let del = fields.next().ok_or(SOURCE)?;
        let Some(p) = path(view, fields.next().ok_or(SOURCE)?)? else {
            continue;
        };
        let number = |n: &[u8]| {
            std::str::from_utf8(n)
                .ok()
                .and_then(|text| text.parse::<u64>().ok())
                .ok_or(SOURCE)
        };
        let entry = if add == b"-" || del == b"-" {
            json!({"added_lines":null,"deleted_lines":null,"binary":true})
        } else {
            json!({"added_lines":number(add)?,"deleted_lines":number(del)?,"binary":false})
        };
        changes.insert(p, entry);
    }
    Ok(changes)
}

fn listing(scope: &Scope<'_>, view: &View<'_>) -> Local<Value> {
    let data = view.run(scope, Mode::Status)?;
    let mut files = BTreeMap::new();
    let mut staged = BTreeMap::new();
    let mut unstaged = BTreeMap::new();
    let mut indexed = vec![];
    for record in data.split(|b| *b == 0).filter(|s| !s.is_empty()) {
        if record.len() < 4 || record[2] != b' ' || !record[..2].is_ascii() {
            return Err(SOURCE);
        }
        let Some(path) = path(view, &record[3..])? else {
            continue;
        };
        let status = std::str::from_utf8(&record[..2]).map_err(|_| SOURCE)?;
        if status == "??" || status.contains('U') || matches!(status, "AA" | "DD") {
            let (order, name) = if status == "??" {
                (3, "untracked")
            } else {
                (0, "conflicted")
            };
            files.insert(
                (order, path.clone()),
                json!({"area":name,"path":path,"status":status,"binary":false}),
            );
        } else {
            if record[0] != b' ' {
                staged.insert(path.clone(), &status[..1]);
            }
            if record[1] != b' ' {
                unstaged.insert(path.clone(), &status[1..]);
            }
        }
    }
    for (order, area, paths) in [(1, "staged", staged), (2, "unstaged", unstaged)] {
        if paths.is_empty() {
            continue;
        }
        let mut counts = stats(scope, view, order == 1)?;
        for (name, status) in paths {
            let mut row = counts
                .remove(&name)
                .unwrap_or_else(|| json!({"binary":false}));
            row["area"] = json!(area);
            row["path"] = json!(name);
            row["status"] = json!(status);
            indexed.push(row.clone());
            files.insert((order, name), row);
        }
    }
    let signature = json!({"head":view.head,"branch":view.branch,"prefix":view.prefix,"index":view.index,
        "status":hex::encode(Sha256::digest(data)),"changes":indexed});
    let revision = format!(
        "sha256:{}",
        hex::encode(Sha256::digest(signature.to_string()))
    );
    Ok(
        json!({"state":"ready","head":(!view.head.is_empty()).then_some(&view.head),
        "branch":view.branch,"revision":revision,"files":files.into_values().collect::<Vec<_>>()}),
    )
}

/// Full-context native output includes the exact line-ending transformations
/// applied by this repository. Preserve the missing-final-newline marker.
fn patch(data: &[u8]) -> Local<Option<[Vec<u8>; 2]>> {
    let mut files = [Vec::new(), Vec::new()];
    let mut active = false;
    let mut last = [false, false];
    for line in data.split_inclusive(|b| *b == b'\n') {
        if line.starts_with(b"@@ ") {
            if active {
                return Err(SOURCE);
            }
            active = true;
            continue;
        }
        if !active {
            continue;
        }
        if line.starts_with(b"\\ ") {
            for (file, changed) in files.iter_mut().zip(last) {
                if changed && file.pop() != Some(b'\n') {
                    return Err(SOURCE);
                }
            }
            last = [false, false];
            continue;
        }
        last = match line.first() {
            Some(b'-') => [true, false],
            Some(b'+') => [false, true],
            Some(b' ') => [true, true],
            _ => return Err(SOURCE),
        };
        for (file, changed) in files.iter_mut().zip(last) {
            if changed {
                if (file.len() + line.len() - 1) as u64 > MAX_FILE {
                    return Err(LIMIT);
                }
                file.extend_from_slice(&line[1..]);
            }
        }
    }
    Ok(active.then_some(files))
}

fn comparison(
    scope: &mut Scope<'_>,
    view: &View<'_>,
    root: &Path,
    name: &str,
    area: &str,
    data: &mut Value,
) -> Local<Option<[Vec<u8>; 2]>> {
    relative(name)?;
    let selected = data["files"]
        .as_array()
        .ok_or(SOURCE)?
        .iter()
        .find(|row| row["path"] == name && row["area"] == area)
        .ok_or(STALE)?;
    let mut meta = json!({"path":name,"diff":"","truncated":false,"binary":selected["binary"],
        "added_lines":selected["added_lines"],"deleted_lines":selected["deleted_lines"]});
    let target = root.join(name);
    scope.allow(&target)?;
    let parent = target.parent().ok_or(DENIED)?;
    if present(parent)? {
        scope.pin(parent)?;
    }
    let handle = if present(&target)? {
        if target.is_dir() {
            return Err(DENIED);
        }
        Some(ordinary(&target, false)?)
    } else {
        None
    };
    let result = if selected["binary"] == true {
        meta["omitted_reason"] = json!("binary");
        None
    } else {
        match area {
            "conflicted" => {
                meta["omitted_reason"] = json!("conflict");
                None
            }
            "untracked" => {
                if handle.is_none() {
                    return Err(STALE);
                }
                Some([vec![], bytes(&target, MAX_FILE)?])
            }
            "staged" | "unstaged" => {
                let raw = view.run(
                    scope,
                    Mode::Diff {
                        staged: area == "staged",
                        path: Some(name),
                    },
                )?;
                if handle.is_none() && present(&target)? {
                    return Err(STALE);
                }
                let pair = patch(&raw)?;
                if pair.is_none() {
                    meta["omitted_reason"] = json!("metadata_only");
                }
                pair
            }
            _ => return Err(DENIED),
        }
    };
    data["selection"] = meta;
    Ok(result)
}

/// Resolve only verified Git control directories. A worktree pointer must
/// agree with its original backlink and common-directory relationship.
pub fn watch_roots(
    root: &Path,
    identity: &Value,
    denied: &[PathBuf],
    reserved: &[PathBuf],
) -> Local<Vec<PathBuf>> {
    let expected: WorkspaceIdentity =
        serde_json::from_value(identity.clone()).map_err(|_| DENIED)?;
    Files::open("workspace-watch", root, denied, FileScope::default())
        .and_then(|files| files.require_identity(expected))
        .map_err(|_| DENIED)?;
    let mut scope = Scope::new(denied, reserved);
    let Some((_, dir, common)) = lookup(root, &mut scope)? else {
        return Ok(vec![]);
    };
    scope.verify()?;
    let mut dirs = vec![dir.clone()];
    if common != dir {
        dirs.push(common);
    }
    Ok(dirs)
}

/// Called only with the canonical registered workspace and identity from
/// storage. No caller can specify commands, executable, switches or environment.
pub fn read(
    root: &Path,
    identity: &Value,
    denied: &[PathBuf],
    reserved: &[PathBuf],
    request: Option<(&str, &str)>,
) -> Local<Output> {
    let expected: WorkspaceIdentity =
        serde_json::from_value(identity.clone()).map_err(|_| DENIED)?;
    let verify = || {
        Files::open("workspace-git", root, denied, FileScope::default())
            .and_then(|files| files.require_identity(expected))
            .map_err(|_| DENIED)
    };
    local(root)?;
    verify()?;
    let mut scope = Scope::new(denied, reserved);
    let Some(view) = View::prepare(root, &mut scope)? else {
        if request.is_some() {
            return Err(SOURCE);
        }
        return Ok((
            json!({"state":"not_repository","head":null,"branch":null,"revision":null,"files":[]}),
            None,
        ));
    };
    let mut result = listing(&scope, &view)?;
    let bytes = match request {
        None => None,
        Some((name, area)) => comparison(&mut scope, &view, root, name, area, &mut result)?,
    };
    scope.verify()?;
    verify()?;
    Ok((result, bytes))
}

#[cfg(test)]
mod tests {
    use super::*;

    pub(super) fn git(root: &Path, args: &[&str]) {
        let response = Command::new(GIT)
            .env_clear()
            .env("SystemRoot", r"C:\Windows")
            .env("GIT_TERMINAL_PROMPT", "0")
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .env("GIT_CONFIG_GLOBAL", "NUL")
            .current_dir(root)
            .creation_flags(HIDDEN)
            .args([
                "-c",
                "core.hooksPath=NUL",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@localhost",
            ])
            .args(args)
            .output()
            .unwrap();
        assert!(
            response.status.success(),
            "{}",
            String::from_utf8_lossy(&response.stderr)
        );
    }
    fn identity(path: &Path) -> Value {
        let file = ordinary(path, true).unwrap();
        json!(
            super::super::paths::identity(&file, true)
                .unwrap()
                .directory_id()
        )
    }
    pub(super) fn repo() -> TempDir {
        let root = tempfile::tempdir().unwrap();
        git(root.path(), &["init", "-q"]);
        root
    }

    #[test]
    fn index_workspace_and_untracked_files_are_distinct_and_never_write_the_project() {
        let tmp = repo();
        let base = tmp.path();
        let file = base.join("note.txt");
        let index = base.join(".git/index");
        fs::write(&file, b"initial\n").unwrap();
        git(base, &["add", "note.txt"]);
        git(base, &["commit", "-qm", "seed"]);
        fs::write(&file, b"staged\n").unwrap();
        git(base, &["add", "note.txt"]);
        fs::write(&file, b"working").unwrap();
        fs::write(base.join("extra.txt"), b"extra").unwrap();
        let bytes = fs::read(&index).unwrap();
        let stamp = fs::metadata(&index).unwrap().modified().unwrap();
        let id = identity(base);
        let (state, _) = read(base, &id, &[], &[], None).unwrap();
        let files = state["files"].as_array().unwrap();
        assert_eq!(files.len(), 3, "{state}");
        for (area, path, old, new) in [
            ("staged", "note.txt", "initial\n", "staged\n"),
            ("unstaged", "note.txt", "staged\n", "working"),
            ("untracked", "extra.txt", "", "extra"),
        ] {
            let (info, content) = read(base, &id, &[], &[], Some((path, area)))
                .unwrap_or_else(|code| panic!("{area} changed: {code}, initial {state}"));
            assert_eq!(
                info["revision"], state["revision"],
                "{area}: {state} -> {info}"
            );
            assert_eq!(
                content.unwrap(),
                [old.as_bytes().to_vec(), new.as_bytes().to_vec()]
            );
        }
        assert_eq!(fs::read(&index).unwrap(), bytes);
        assert_eq!(fs::metadata(&index).unwrap().modified().unwrap(), stamp);
        assert_eq!(fs::read(&file).unwrap(), b"working");
    }

    #[test]
    fn no_index_or_unborn_sha256_uses_private_metadata() {
        let root = tempfile::tempdir().unwrap();
        let base = root.path();
        git(base, &["init", "-q", "--object-format=sha256"]);
        fs::write(base.join("new.txt"), b"new\n").unwrap();
        let id = identity(base);
        let (state, _) = read(base, &id, &[], &[], None).unwrap();
        assert!(state["head"].is_null());
        assert_eq!(state["files"][0]["area"], "untracked");
        assert!(!base.join(".git/index").exists());
        git(base, &["add", "new.txt"]);
        let (_, content) = read(base, &id, &[], &[], Some(("new.txt", "staged"))).unwrap();
        assert_eq!(content.unwrap(), [vec![], b"new\n".to_vec()]);
    }

    #[test]
    fn nested_path_limits_metadata_and_denies_escapes() {
        let tmp = repo();
        let base = tmp.path();
        let sub = base.join("part");
        fs::create_dir(&sub).unwrap();
        fs::write(base.join("private.txt"), b"outside").unwrap();
        fs::write(sub.join("--stat"), b"inside").unwrap();
        let id = identity(&sub);
        let (info, content) = read(&sub, &id, &[], &[], Some(("--stat", "untracked"))).unwrap();
        assert_eq!(content.unwrap()[1], b"inside");
        assert!(!info.to_string().contains("private"));
        for path in ["../private.txt", ".git/config", "note.txt:stream", "NUL"] {
            assert_eq!(
                read(&sub, &id, &[], &[], Some((path, "untracked"))).unwrap_err(),
                DENIED
            );
        }
    }

    #[test]
    fn ignored_projects_and_config_includes_cannot_control_the_reader() {
        let tmp = repo();
        let base = tmp.path();
        let cfg = base.join(".git/config");
        let mut text = fs::read_to_string(&cfg).unwrap();
        text.push_str("\n[include]\n path = invalid\n[core]\n fsmonitor = missing\n");
        fs::write(cfg, text).unwrap();
        fs::write(base.join(".git/invalid"), "[bad]\n broken = \"").unwrap();
        fs::write(base.join(".git/info/exclude"), "skip.txt\n").unwrap();
        fs::write(base.join("skip.txt"), "ignored").unwrap();
        fs::write(base.join("keep.txt"), "visible").unwrap();
        let (state, _) = read(base, &identity(base), &[], &[], None).unwrap();
        assert_eq!(state["files"].as_array().unwrap().len(), 1);
        assert_eq!(state["files"][0]["path"], "keep.txt");
    }

    #[test]
    fn hardlinks_and_untrusted_alternates_are_rejected() {
        let tmp = repo();
        let base = tmp.path();
        let id = identity(base);
        let elsewhere = tempfile::tempdir().unwrap();
        let source = elsewhere.path().join("private");
        fs::write(&source, b"other").unwrap();
        fs::hard_link(&source, base.join("linked")).unwrap();
        assert_eq!(
            read(base, &id, &[], &[], Some(("linked", "untracked"))).unwrap_err(),
            DENIED
        );
        fs::write(base.join(".git/objects/info/alternates"), "../outside").unwrap();
        assert_eq!(read(base, &id, &[], &[], None).unwrap_err(), DENIED);
    }

    #[test]
    fn denied_tree_and_replaced_workspace_do_not_become_visible() {
        let tmp = repo();
        let base = tmp.path();
        let id = identity(base);
        assert_eq!(
            read(base, &id, &[base.into()], &[], None).unwrap_err(),
            DENIED
        );
        let mut altered = id.clone();
        altered["inode"] = json!(0);
        assert_eq!(read(base, &altered, &[], &[], None).unwrap_err(), DENIED);
    }
}
