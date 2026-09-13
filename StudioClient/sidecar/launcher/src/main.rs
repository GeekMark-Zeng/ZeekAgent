use std::{
    env,
    path::PathBuf,
    process::{Command, Stdio},
};

fn run() -> Result<i32, Box<dyn std::error::Error>> {
    let mut args = env::args_os().skip(1);
    let runtime = PathBuf::from(args.next().ok_or("Missing bundled runtime directory")?);
    if !runtime.is_absolute() {
        return Err("The runtime directory must be absolute".into());
    }
    let mut args = args.peekable();
    let script = if args.peek().is_some_and(|arg| arg == "--provider-runtime") {
        args.next();
        "studio_provider_runtime.py"
    } else {
        "studio_core.py"
    };
    #[cfg(windows)]
    let _job = {
        let mut limits = win32job::ExtendedLimitInfo::new();
        limits.limit_kill_on_job_close();
        let job = win32job::Job::create_with_limit_info(&mut limits)?;
        job.assign_current_process()?;
        job
    };
    let python = runtime.join(if cfg!(windows) {
        "python.exe"
    } else {
        "bin/python3"
    });
    let mut command = Command::new(python);
    command
        .args(["-I", "-u"])
        .arg(runtime.join(script))
        .args(args)
        .stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
        let status = command.status()?;
        // Exiting closes the job handle after preserving the child's exit code.
        std::process::exit(status.code().unwrap_or(1));
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        Err(command.exec().into())
    }
}

fn main() {
    match run() {
        Ok(code) => std::process::exit(code),
        Err(error) => {
            eprintln!("Unable to start bundled CoreService: {error}");
            std::process::exit(1);
        }
    }
}
