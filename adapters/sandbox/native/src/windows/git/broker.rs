//! Private Windows host for the Git adapter. Command lines are selected
//! solely by this module's typed callers. Every child is assigned to a
//! kill-on-close job at creation, including transport helper descendants.
use super::super::{job, observe, paths::Pins, policy};
use super::*;
use crate::{StopToken, Termination};

fn text(path: &Path) -> Local<&str> {
    path.to_str().ok_or(DENIED)
}

pub(super) struct Host<'a> {
    executable: PathBuf,
    cwd: &'a Path,
    env: BTreeMap<&'static str, String>,
    stop: &'a StopToken,
    until: Instant,
    _pins: Pins,
}

impl<'a> Host<'a> {
    pub fn new(scope: &Scope<'_>, view: &'a View<'_>, stop: &'a StopToken) -> Local<Self> {
        let mut pins = Pins::default();
        let (image, _) = pins.executable(Path::new(GIT)).map_err(|_| DENIED)?;
        let system = policy::windows_directory(&mut pins).map_err(|_| DENIED)?;
        let win = text(&system.path)?;
        let bin = text(image.path.parent().ok_or(DENIED)?)?;
        let cwd = view.private.path();
        pins.directory(cwd).map_err(|_| DENIED)?;
        let home = text(cwd)?;
        if win.contains(';') || bin.contains(';') || home.contains(';') {
            return Err(DENIED);
        }
        let mut env = BTreeMap::new();
        for (key, value) in [
            ("SYSTEMROOT", win),
            ("WINDIR", win),
            ("APPDATA", home),
            ("LOCALAPPDATA", home),
            ("USERPROFILE", home),
            ("HOME", home),
            ("TEMP", home),
            ("TMP", home),
            ("XDG_CONFIG_HOME", home),
            ("GIT_TERMINAL_PROMPT", "0"),
            ("GIT_NO_LAZY_FETCH", "1"),
            ("GIT_NO_REPLACE_OBJECTS", "1"),
            ("GIT_ATTR_NOSYSTEM", "1"),
            ("GIT_CONFIG_NOSYSTEM", "1"),
            ("GIT_CONFIG_GLOBAL", "NUL"),
            ("GIT_CONFIG_SYSTEM", "NUL"),
            ("GIT_OPTIONAL_LOCKS", "0"),
            ("LC_ALL", "C"),
            ("GIT_ALLOW_PROTOCOL", ""),
            ("GIT_PROTOCOL_FROM_USER", "0"),
            ("GIT_PAGER", ""),
            ("GIT_DIR", home),
            ("GIT_WORK_TREE", text(view.repo)?),
        ] {
            env.insert(key, value.to_owned());
        }
        env.insert("PATH", format!(r"{bin};{win}\System32;{win}"));
        Ok(Self {
            executable: image.path,
            cwd,
            env,
            stop,
            until: scope.deadline,
            _pins: pins,
        })
    }

    pub fn run(&self, args: &[&str], limit: u64) -> Local<Vec<u8>> {
        self.run_with(args, limit, &[])
    }

    pub fn run_with(
        &self,
        args: &[&str],
        limit: u64,
        extra: &[(&'static str, &str)],
    ) -> Local<Vec<u8>> {
        let remaining = self
            .until
            .checked_duration_since(Instant::now())
            .ok_or(504u16)?;
        if self.stop.is_cancelled() {
            return Err(499);
        }
        let mut env = self.env.clone();
        for (key, value) in extra {
            env.insert(key, value.to_string());
        }
        let mut block = Vec::new();
        for (key, value) in env {
            if value.contains('\0') {
                return Err(DENIED);
            }
            block.extend(format!("{key}={value}\0").encode_utf16());
        }
        block.push(0);
        let fixed = [
            "--no-pager",
            "--no-optional-locks",
            "-c",
            "core.hooksPath=NUL",
            "-c",
            "credential.helper=",
            "-c",
            "http.followRedirects=false",
            "-c",
            "transfer.fsckObjects=true",
            "-c",
            "core.longpaths=true",
            "-c",
            "maintenance.auto=false",
            "-c",
            "gc.auto=0",
            "-c",
            "submodule.recurse=false",
        ];
        let argv = fixed
            .iter()
            .chain(args.iter())
            .map(|arg| arg.to_string())
            .collect::<Vec<_>>();
        let line = policy::command(&self.executable, &argv).map_err(|_| DENIED)?;
        let process = job::Process::suspended(&self.executable, &line, self.cwd, &block, false)
            .map_err(io_status)?;
        let observed = observe::resume(
            process,
            remaining,
            (limit + 65537).try_into().map_err(|_| LIMIT)?,
            self.stop,
            None,
        )
        .map_err(|_| SOURCE)?;
        match observed.termination {
            Termination::Cancelled => Err(499),
            Termination::Timeout => Err(504),
            Termination::OutputLimit => Err(LIMIT),
            Termination::Completed
                if observed.stdout.len() as u64 > limit || observed.stderr.len() > 65536 =>
            {
                Err(LIMIT)
            }
            Termination::Completed if observed.exit_code != 0 => Err(SOURCE),
            Termination::Completed => Ok(observed.stdout),
        }
    }
}
