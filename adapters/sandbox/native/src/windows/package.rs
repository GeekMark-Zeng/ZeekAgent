//! Host-only jobs for reviewed package imports. There is no raw process API:
//! all executables, arguments, environment and stream limits are selected here.
use super::{Error, Pins, Result, Sandbox, job, policy};
use std::{
    collections::BTreeMap,
    fs,
    io::{self, Read, Write},
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

const GIT_HOME: &str = r"C:\Program Files\Git\mingw64\bin";
const SMALL: usize = 1024 * 1024;

fn text(p: &Path) -> Result<&str> {
    p.to_str().ok_or(Error::Unsupported)
}

struct PrivateJob<'a> {
    until: Instant,
    executable: &'a Path,
    cwd: &'a Path,
    environment: Vec<u16>,
}

fn drain(pipe: &mut io::PipeReader, dest: &mut Vec<u8>, limit: usize) -> Result<bool> {
    let n = job::available(pipe)?.min(65_536);
    if n == 0 {
        return Ok(false);
    }
    let start = dest.len();
    if n > limit.saturating_sub(start) {
        return Err(Error::FileLimit);
    }
    dest.resize(start + n, 0);
    pipe.read_exact(&mut dest[start..])?;
    Ok(true)
}

impl<'a> PrivateJob<'a> {
    fn new(
        executable: &'a Path,
        cwd: &'a Path,
        seconds: u64,
        windows: &Path,
        git: bool,
    ) -> Result<Self> {
        let win = text(windows)?;
        let home = text(cwd)?;
        let bin = if git {
            GIT_HOME
        } else {
            text(executable.parent().ok_or(Error::Unsupported)?)?
        };
        if home.contains(';') || bin.contains(';') || win.contains(';') {
            return Err(Error::FileScope);
        }
        let mut vars = BTreeMap::<&str, String>::new();
        vars.insert("SYSTEMROOT", win.into());
        vars.insert("WINDIR", win.into());
        vars.insert("PATH", format!(r"{bin};{win}\System32;{win}"));
        for key in [
            "TEMP",
            "TMP",
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "XDG_CONFIG_HOME",
        ] {
            vars.insert(key, home.into());
        }
        for (key, val) in [
            ("GIT_TERMINAL_PROMPT", "0"),
            ("GIT_CONFIG_SYSTEM", "NUL"),
            ("GIT_CONFIG_GLOBAL", "NUL"),
            ("GIT_CONFIG_NOSYSTEM", "1"),
            ("GIT_ATTR_NOSYSTEM", "1"),
            ("GIT_ALLOW_PROTOCOL", "https"),
            ("GIT_NO_REPLACE_OBJECTS", "1"),
            ("GIT_PROTOCOL_FROM_USER", "0"),
            ("PIP_CONFIG_FILE", "NUL"),
            ("PIP_DISABLE_PIP_VERSION_CHECK", "1"),
            ("PYTHONNOUSERSITE", "1"),
            ("PYTHONDONTWRITEBYTECODE", "1"),
        ] {
            vars.insert(key, val.into());
        }
        let mut environment = Vec::new();
        for (key, value) in vars {
            environment.extend(format!("{key}={value}\0").encode_utf16());
        }
        environment.push(0);
        Ok(Self {
            executable,
            cwd,
            environment,
            until: Instant::now()
                .checked_add(Duration::from_secs(seconds))
                .ok_or(Error::FileLimit)?,
        })
    }

    fn run(&self, args: &[&str], limit: usize, mut stop: impl FnMut() -> bool) -> Result<Vec<u8>> {
        if stop() || Instant::now() >= self.until {
            return Err(Error::Cancelled);
        }
        let argv = args.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        let line = policy::command(self.executable, &argv)?;
        let mut process =
            job::Process::suspended(self.executable, &line, self.cwd, &self.environment, false)?;
        process.resume()?;
        let (mut out, mut err) = (vec![], vec![]);
        loop {
            if stop() || Instant::now() >= self.until {
                process.stop()?;
                return Err(Error::Cancelled);
            }
            let data = drain(&mut process.stdout, &mut out, limit)?
                | drain(&mut process.stderr, &mut err, SMALL)?;
            if !data && process.exited(3)? && process.counts()?.0 == 0 {
                // A process may have emitted the entire response just before exit.
                while drain(&mut process.stdout, &mut out, limit)? {}
                while drain(&mut process.stderr, &mut err, SMALL)? {}
                if process.exit_code()? != 0 {
                    return Err(Error::Unsupported);
                }
                return Ok(out);
            }
        }
    }
}

fn checked_lock(line: &str) -> bool {
    let mut words = line.split(' ');
    let Some((name, version)) = words.next().and_then(|v| v.split_once("==")) else {
        return false;
    };
    let valid = |s: &str, extra: &[u8]| {
        s.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
            && s.bytes()
                .all(|v| v.is_ascii_alphanumeric() || extra.contains(&v))
    };
    valid(name, b"-._")
        && valid(version, b"-._!+")
        && words.clone().next().is_some()
        && words.all(|s| {
            s.strip_prefix("--hash=sha256:")
                .is_some_and(|v| v.len() == 64 && v.bytes().all(|c| c.is_ascii_hexdigit()))
        })
}

impl Sandbox {
    /// The service has already accepted a versioned package plan and created
    /// its operation. Only a private new environment is eligible.
    pub fn prepare_plugin_environment(
        &self,
        root: &Path,
        id: &str,
        locked: &[String],
        seconds: u64,
        stop: impl Fn() -> bool,
    ) -> Result<PathBuf> {
        self.plugin_environment(root, id, Some(locked), seconds, stop)
    }

    /// No dependency installation is admitted through this entry. The
    /// reviewed package requested no interpreter pin and no packages.
    pub fn prepare_empty_plugin_environment(
        &self,
        root: &Path,
        id: &str,
        seconds: u64,
        stop: impl Fn() -> bool,
    ) -> Result<PathBuf> {
        self.plugin_environment(root, id, None, seconds, stop)
    }

    fn plugin_environment(
        &self,
        root: &Path,
        id: &str,
        requirements: Option<&[String]>,
        seconds: u64,
        stop: impl Fn() -> bool,
    ) -> Result<PathBuf> {
        let locked = requirements.unwrap_or_default();
        if !id
            .strip_prefix("environment_")
            .is_some_and(|s| s.len() == 32 && s.bytes().all(|b| b.is_ascii_hexdigit()))
            || !locked.iter().all(|line| checked_lock(line))
        {
            return Err(Error::FileScope);
        }
        let image = self.0.programs.get("python").ok_or(Error::Unsupported)?;
        let mut pins = Pins::default();
        let parent = pins.directory(root)?;
        let target = parent.path.join(id);
        if fs::symlink_metadata(&target).is_ok() {
            return Err(Error::FileConflict);
        }
        let scratch = tempfile::Builder::new()
            .prefix(".install-")
            .tempdir_in(&parent.path)?;
        let host = PrivateJob::new(
            &image.binary.path,
            scratch.path(),
            seconds,
            &self.0.windows.path,
            false,
        )?;
        let version = host.run(&["-I", "-B", "--version"], 4096, &stop)?;
        let supported = match requirements {
            Some(_) => version.starts_with(b"Python 3.12."),
            None => [
                b"Python 3.11.",
                b"Python 3.12.",
                b"Python 3.13.",
                b"Python 3.14.",
            ]
            .iter()
            .any(|prefix| version.starts_with(prefix.as_slice())),
        };
        if !supported {
            return Err(Error::Unsupported);
        }
        // Reserving the directory prevents an unrelated pre-existing
        // environment being silently taken over by venv.
        fs::create_dir(&target)?;
        pins.directory(&target)?;
        host.run(
            &["-I", "-B", "-m", "venv", "--without-pip", text(&target)?],
            SMALL,
            &stop,
        )?;
        let binary = target.join("Scripts").join("python.exe");
        let (python, _) = pins.executable(&binary)?;
        if !locked.is_empty() {
            let path = scratch.path().join("requirements.txt");
            let mut lock = fs::File::create_new(&path)?;
            lock.write_all(locked.join("\n").as_bytes())?;
            lock.sync_all()?;
            drop(lock);
            host.run(
                &[
                    "-I",
                    "-B",
                    "-m",
                    "pip",
                    "--python",
                    text(&python.path)?,
                    "install",
                    "--isolated",
                    "--no-input",
                    "--disable-pip-version-check",
                    "--only-binary=:all:",
                    "--require-hashes",
                    "--no-deps",
                    "--no-cache-dir",
                    "--index-url",
                    "https://pypi.org/simple",
                    "-r",
                    text(&path)?,
                ],
                SMALL,
                &stop,
            )?;
        }
        Ok(python.path)
    }
}

fn valid_url(source: &str) -> bool {
    let Some((domain, path)) = source
        .strip_prefix("https://")
        .and_then(|s| s.split_once('/'))
    else {
        return false;
    };
    // No transports, credentials, redirects, custom ports, protocol helpers
    // or hostnames that could name private services.
    matches!(domain, "github.com" | "gitlab.com" | "bitbucket.org")
        && path.split('/').all(|s| {
            !s.is_empty()
                && s != "."
                && s != ".."
                && s.bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"-._~".contains(&c))
        })
}

fn exceeded(root: &Path, file_limit: usize, size_limit: u64) -> bool {
    let mut count = 0usize;
    let mut bytes = 0u64;
    let mut pending = vec![root.to_path_buf()];
    while let Some(dir) = pending.pop() {
        let Ok(entries) = fs::read_dir(dir) else {
            return true;
        };
        for item in entries {
            count += 1;
            if count > file_limit {
                return true;
            }
            let Ok(item) = item else { return true };
            let Ok(meta) = fs::symlink_metadata(item.path()) else {
                continue;
            };
            if meta.is_symlink() {
                return true;
            }
            if meta.is_dir() {
                pending.push(item.path());
            } else if meta.is_file() {
                bytes = bytes.saturating_add(meta.len());
                if bytes > size_limit {
                    return true;
                }
            } else {
                return true;
            }
        }
    }
    false
}

/// Only literal revisions are fetched, without checkout, recursive submodules
/// or repository-controlled scripts. The caller validates the returned ZIP.
pub fn capture_git_package(
    root: &Path,
    source: &str,
    revision: &str,
    seconds: u64,
    max_files: usize,
    max_bytes: u64,
) -> Result<(Vec<u8>, String)> {
    if !valid_url(source)
        || revision.is_empty()
        || revision.len() > 512
        || revision.starts_with(['-', '.', '/'])
        || revision.ends_with(['.', '/'])
        || revision.contains("..")
        || revision.contains("//")
        || !revision
            .bytes()
            .all(|v| v.is_ascii_alphanumeric() || b"_-/.".contains(&v))
    {
        return Err(Error::FileScope);
    }
    let mut pins = Pins::default();
    let parent = pins.directory(root)?;
    let (git, _) = pins.executable(&Path::new(GIT_HOME).join("git.exe"))?;
    let win = policy::windows_directory(&mut pins)?;
    let temp = tempfile::Builder::new()
        .prefix("source-")
        .tempdir_in(parent.path)?;
    let host = PrivateJob::new(&git.path, temp.path(), seconds, &win.path, true)?;
    let guard = || exceeded(temp.path(), max_files.saturating_mul(4).max(128), max_bytes);
    host.run(&["init", "--bare", "--template=", "."], SMALL, guard)?;
    let mut check = Instant::now();
    host.run(
        &[
            "-c",
            "credential.helper=",
            "-c",
            "core.hooksPath=NUL",
            "-c",
            "fetch.fsckObjects=true",
            "-c",
            "http.followRedirects=false",
            "-c",
            "gc.auto=0",
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--depth=1",
            "--",
            source,
            revision,
        ],
        SMALL,
        || {
            if check.elapsed() < Duration::from_millis(50) {
                return false;
            }
            check = Instant::now();
            guard()
        },
    )?;
    let hash = host.run(
        &["rev-parse", "--verify", "FETCH_HEAD^{commit}"],
        128,
        guard,
    )?;
    let commit = std::str::from_utf8(&hash)
        .map_err(|_| Error::FileConflict)?
        .trim();
    if !matches!(commit.len(), 40 | 64) || !commit.bytes().all(|v| v.is_ascii_hexdigit()) {
        return Err(Error::FileConflict);
    }
    let files = host.run(
        &["ls-tree", "-r", "-z", commit],
        max_files.saturating_mul(512),
        guard,
    )?;
    if files
        .split(|byte| *byte == 0)
        .filter(|line| !line.is_empty())
        .any(|line| !line.starts_with(b"100644 blob ") && !line.starts_with(b"100755 blob "))
    {
        return Err(Error::FileScope);
    }
    let bytes = host.run(
        &["archive", "--format=zip", commit],
        max_bytes.try_into().map_err(|_| Error::FileLimit)?,
        guard,
    )?;
    Ok((bytes, commit.into()))
}
