//! The Studio Chromium owner and its separately contained project service
//! have disjoint startup paths. Only the owner accepts a browser ticket.
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(windows)]
#[path = "../worker.rs"]
mod worker;

#[cfg(windows)]
mod project_http;

#[cfg(windows)]
fn main() {
    if std::env::args_os()
        .nth(1)
        .is_some_and(|s| s == "--project-http-worker")
    {
        if project_http::run().is_err() {
            eprintln!("BROWSER_FAILURE Project 0");
            std::process::exit(1);
        }
        return;
    }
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
