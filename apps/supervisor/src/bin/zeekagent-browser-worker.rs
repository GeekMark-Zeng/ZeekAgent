//! Launch only Studio's own image in its isolated Chromium role. Its private
//! pipe and ticket are inherited from the parent and never sent to stdout.
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(windows)]
#[path = "../worker.rs"]
mod worker;

#[cfg(windows)]
fn main() {
    let _tree = zeekagent_supervisor::owner::own_process_tree().unwrap_or_else(|_| {
        eprintln!("BROWSER_FAILURE Ownership 0");
        std::process::exit(1);
    });
    match worker::run() {
        Ok(status) => std::process::exit(status),
        Err(error) => {
            eprintln!(
                "BROWSER_FAILURE Worker {}",
                error.raw_os_error().unwrap_or_default()
            );
            std::process::exit(1);
        }
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("Browser worker ownership requires Windows.");
    std::process::exit(1);
}
