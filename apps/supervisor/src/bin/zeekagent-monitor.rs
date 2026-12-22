//! A short-lived launcher acknowledges a private process handle. The watcher
//! owns no service job, parent pipes, model configuration or renderer handles.
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(windows)]
#[path = "../monitor.rs"]
mod monitor;

fn main() -> std::process::ExitCode {
    #[cfg(windows)]
    if monitor::run().is_ok() {
        return std::process::ExitCode::SUCCESS;
    }
    eprintln!("Unable to start or settle the desktop exit observer.");
    std::process::ExitCode::FAILURE
}
