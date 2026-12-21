//! Studio's Windows service owner. Child executable selection is not a configuration option.
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(windows)]
use zeekagent_supervisor::owner;
#[cfg(windows)]
mod protocol;
#[cfg(windows)]
mod service;

#[cfg(windows)]
fn main() {
    // This process is itself in the job. Exit before dropping the last handle so
    // Windows can preserve the service's exit code as it reaps remaining children.
    let Ok(_owner) = owner::own_tree() else {
        eprintln!("Unable to acquire private service ownership.");
        std::process::exit(1);
    };
    match service::start() {
        Ok(code) => std::process::exit(code),
        Err(_) => {
            eprintln!("Unable to supervise the bundled CoreService.");
            std::process::exit(1);
        }
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("Studio process ownership is unavailable on this platform.");
    std::process::exit(1);
}
