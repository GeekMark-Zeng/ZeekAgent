//! Build this standard-library-only program for the selected Linux image.
//! The service communicates with it over Docker Attach, never through a shell.
#![forbid(unsafe_code)]
use std::process::ExitCode;

#[cfg(target_os = "linux")]
#[path = "../container/guard.rs"]
mod guard;

#[cfg(target_os = "linux")]
fn main() -> ExitCode {
    use std::{
        io::{self, BufRead, Read},
        path::Path,
        sync::mpsc,
        time::Duration,
    };
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [duration, readonly, capacity] = args.as_slice() else {
        return ExitCode::from(125);
    };
    let usage = match readonly.as_str() {
        "true" => guard::Mode::ReadOnly,
        "false" => guard::Mode::Scratch,
        "command" => guard::Mode::Command,
        _ => return ExitCode::from(125),
    };
    let (Ok(ms), Ok(capacity)) = (duration.parse::<u64>(), capacity.parse::<u8>()) else {
        return ExitCode::from(125);
    };
    if !(5000..=60000).contains(&ms) || capacity > 64 {
        return ExitCode::from(125);
    }
    let (send, receive) = mpsc::sync_channel(4);
    let (pulse, heartbeat) = mpsc::sync_channel(1);
    let lease = Duration::from_millis(ms);
    // A disconnected owner may also leave an Attach write blocked.
    std::thread::spawn(move || {
        while heartbeat.recv_timeout(lease).is_ok() {}
        std::process::exit(125);
    });
    std::thread::spawn(move || {
        let mut input = io::stdin().lock();
        loop {
            let mut line = String::new();
            if (&mut input).take(65536).read_line(&mut line).is_err() || line.pop() != Some('\n') {
                break;
            }
            if send.send(line).is_err() {
                break;
            }
            let _ = pulse.try_send(());
        }
    });
    // A blocked stdin reader must not delay exit after the lease expires.
    let _ = guard::serve(
        &receive,
        io::stdout().lock(),
        Path::new("/workspace"),
        lease,
        usage,
        capacity,
    );
    ExitCode::from(125)
}

#[cfg(not(target_os = "linux"))]
fn main() -> ExitCode {
    ExitCode::from(125)
}
