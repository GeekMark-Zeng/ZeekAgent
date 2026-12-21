//! Transport policy. A path remote must be a local, ordinary, bare repository.
//! Git itself runs against our private mirror so a remote-side hook, filter,
//! receive-pack override or include in that repository cannot execute.
use super::{actions::oid, broker::Host, *};
use url::Url;

pub(super) fn option(raw: &str, section: &str, key: &str) -> Local<Option<String>> {
    let mut active = false;
    let mut selected = None;
    for line in raw.lines() {
        let line = line.trim();
        if line.starts_with('[') {
            active = line
                .strip_prefix('[')
                .and_then(|s| s.strip_suffix(']'))
                .is_some_and(|s| s.trim() == section);
            continue;
        }
        if !active || line.starts_with(['#', ';']) {
            continue;
        }
        let Some((name, value)) = line.split_once('=') else {
            continue;
        };
        if !name.trim().eq_ignore_ascii_case(key) {
            continue;
        }
        let mut value = value.trim();
        if value.starts_with('"') {
            value = value[1..].strip_suffix('"').ok_or(DENIED)?;
        }
        if value.is_empty()
            || value.chars().any(char::is_control)
            || value.contains('"')
            || selected.is_some()
        {
            return Err(DENIED);
        }
        selected = Some(value.replace("\\\\", r"\"));
    }
    Ok(selected)
}

pub(super) fn resolve(config: &str, name: &str, push: bool) -> Local<String> {
    let section = format!("remote \"{name}\"");
    let default = option(config, &section, "url")?;
    let value = if push {
        option(config, &section, "pushurl")?.or(default)
    } else {
        default
    }
    .ok_or(404u16)?;
    if Path::new(&value).is_absolute() {
        local(Path::new(&value))?;
        return Ok(value);
    }
    let normalized = if !value.contains("://") && value.contains('@') {
        let (login, path) = value.split_once(':').ok_or(DENIED)?;
        if login.contains(['/', '\\']) || !login.starts_with("git@") {
            return Err(DENIED);
        }
        format!("ssh://{login}/{path}")
    } else {
        value
    };
    let url = Url::parse(&normalized).map_err(|_| DENIED)?;
    if url.query().is_some()
        || url.fragment().is_some()
        || url.password().is_some()
        || normalized.contains('\\')
    {
        return Err(DENIED);
    }
    match url.scheme() {
        "file" if url.host_str().is_none() => {
            let path = url.to_file_path().map_err(|_| DENIED)?;
            local(&path)?;
            Ok(path.to_str().ok_or(DENIED)?.to_owned())
        }
        "https" | "ssh"
            if url.has_host()
                && url.host_str().is_some_and(|s| !s.starts_with('-'))
                && (url.username().is_empty()
                    || url.scheme() == "ssh" && url.username() == "git")
                && !url.path().is_empty()
                && url.path().len() <= 2048
                && !url.path().contains("..")
                && url
                    .path()
                    .bytes()
                    .all(|v| v.is_ascii_alphanumeric() || b"-_./".contains(&v)) =>
        {
            Ok(url.to_string())
        }
        _ => Err(DENIED),
    }
}

pub(super) fn read_branch(
    scope: &mut Scope<'_>,
    common: &Path,
    branch: &str,
) -> Local<Option<String>> {
    let key = format!("refs/heads/{branch}");
    relative(&key)?;
    let value = if let Some(raw) = scope.read(&common.join(&key), 1024)? {
        Some(
            String::from_utf8(raw)
                .map_err(|_| DENIED)?
                .trim_end()
                .to_owned(),
        )
    } else {
        let packed = scope
            .read(&common.join("packed-refs"), MAX_STATUS)?
            .unwrap_or_default();
        let src = std::str::from_utf8(&packed).map_err(|_| DENIED)?;
        src.lines()
            .filter_map(|s| s.split_once(' '))
            .find(|(_, name)| *name == key)
            .map(|(hash, _)| hash.into())
    };
    if value.as_deref().is_some_and(|h| !oid(h)) {
        return Err(DENIED);
    }
    Ok(value)
}

pub(super) struct Remote {
    pub url: String,
    pub head: Option<String>,
    pub destination: Option<PathBuf>,
    pub mirror: Option<TempDir>,
    pub env: Vec<(&'static str, &'static str)>,
}

fn write(source: &Path, name: &str, text: &str) -> Local<()> {
    fs::write(source.join(name), text).map_err(io_status)
}

impl Remote {
    pub fn prepare(
        scope: &mut Scope<'_>,
        view: &View<'_>,
        host: &Host<'_>,
        url: &str,
    ) -> Local<Self> {
        let path = Path::new(url);
        let branch = &view.branch;
        if path.is_absolute() {
            if contained(path, view.repo)
                || contained(view.repo, path)
                || scope.denied.iter().any(|deny| contained(path, deny))
            {
                return Err(DENIED);
            }
            scope.pin(path)?;
            let cfg = scope.text(&path.join("config"), 1024 * 1024)?;
            if option(&cfg, "core", "bare")?.as_deref() != Some("true") {
                return Err(DENIED);
            }
            let remote = read_branch(scope, path, branch)?;
            if remote.as_ref().is_some_and(|v| v.len() != view.head.len()) {
                return Err(DENIED);
            }
            let objects = path.join("objects");
            scope.pin(&objects)?;
            if present(&objects.join("info"))? {
                scope.pin(&objects.join("info"))?;
            }
            if present(&objects.join("info/alternates"))?
                || present(&objects.join("info/http-alternates"))?
            {
                return Err(DENIED);
            }
            let temp = tempfile::Builder::new()
                .prefix("zeek-local-remote-")
                .tempdir_in(view.private.path())
                .map_err(io_status)?;
            let source = temp.path();
            fs::create_dir_all(source.join("objects/info")).map_err(io_status)?;
            fs::create_dir_all(source.join("refs/heads")).map_err(io_status)?;
            let config = private_config(&cfg, &view.head)?.replace("bare = false", "bare = true");
            write(source, "config", &config)?;
            write(source, "HEAD", &format!("ref: refs/heads/{branch}\n"))?;
            write(
                source,
                "objects/info/alternates",
                &format!("{}\n", objects.to_str().ok_or(DENIED)?.replace('\\', "/")),
            )?;
            if let Some(id) = &remote {
                let file = source.join("refs/heads").join(branch);
                fs::create_dir_all(file.parent().ok_or(DENIED)?).map_err(io_status)?;
                fs::write(file, format!("{id}\n")).map_err(io_status)?;
            }
            let target = Url::from_directory_path(source)
                .map_err(|_| DENIED)?
                .to_string();
            return Ok(Self {
                url: target,
                head: remote,
                destination: Some(path.into()),
                mirror: Some(temp),
                env: vec![("GIT_ALLOW_PROTOCOL", "file")],
            });
        }
        let mut env = vec![];
        if url.starts_with("https://") {
            env.push(("GIT_ALLOW_PROTOCOL", "https"));
        } else if url.starts_with("ssh://") {
            // A constant OpenSSH invocation ignores all local ssh_config,
            // ProxyCommand and forwarding rules. No credentials are supplied.
            env.extend([("GIT_ALLOW_PROTOCOL","ssh"),("GIT_SSH_VARIANT","ssh"),
                ("GIT_SSH_COMMAND","C:/Windows/System32/OpenSSH/ssh.exe -F NUL -oBatchMode=yes -oStrictHostKeyChecking=yes -oClearAllForwardings=yes -oPermitLocalCommand=no")]);
        } else {
            return Err(DENIED);
        }
        let name = format!("refs/heads/{branch}");
        let output = host.run_with(&["ls-remote", "--refs", "--", url, &name], 512, &env)?;
        let remote = if output.is_empty() {
            None
        } else {
            let (head, actual) = std::str::from_utf8(&output)
                .map_err(|_| SOURCE)?
                .trim_end()
                .split_once('\t')
                .ok_or(SOURCE)?;
            if actual != name || head.len() != view.head.len() || !oid(head) {
                return Err(STALE);
            }
            Some(head.into())
        };
        Ok(Self {
            url: url.into(),
            head: remote,
            destination: None,
            mirror: None,
            env,
        })
    }
}
