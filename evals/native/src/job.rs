//! Test-only process group for a paired browser workload.

#[cfg(windows)]
mod windows_job;

#[cfg(windows)]
fn main() -> std::io::Result<()> {
    windows_job::run()
}

#[cfg(not(windows))]
fn main() {
    eprintln!("The paired browser replay requires the Windows host.");
    std::process::exit(1);
}
