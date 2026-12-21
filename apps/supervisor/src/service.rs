use std::ffi::OsString;
use std::io::{self, BufReader, Write};
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::mpsc::{Sender, channel};
use std::thread;
use std::time::{Duration, Instant};

use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;

use crate::owner::Resources;
use crate::protocol::{Notice, Pairing, Started, invalid, output, stop};

const STARTUP: Duration = Duration::from_secs(60);
// Studio retains its existing 22-second owner deadline.
const SHUTDOWN: Duration = Duration::from_secs(21);

struct Options {
    data_dir: PathBuf,
    nonce: String,
}

impl Options {
    fn parse(mut args: impl Iterator<Item = OsString>) -> io::Result<Self> {
        if args.next().as_deref() != Some("service".as_ref()) {
            return Err(invalid());
        }
        let (mut data_dir, mut nonce) = (None, None);
        while let Some(key) = args.next() {
            let value = args.next().ok_or_else(invalid)?;
            match key.to_str() {
                Some("--data-dir") if data_dir.is_none() => data_dir = Some(PathBuf::from(value)),
                Some("--nonce") if nonce.is_none() => {
                    nonce = Some(value.into_string().map_err(|_| invalid())?)
                }
                _ => return Err(invalid()),
            }
        }
        let nonce = nonce.ok_or_else(invalid)?;
        let data_dir = data_dir.ok_or_else(invalid)?;
        if !data_dir.is_absolute()
            || nonce.is_empty()
            || nonce.len() > 128
            || !nonce
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
        {
            return Err(invalid());
        }
        Ok(Self { data_dir, nonce })
    }
}

enum Event {
    Pair(Pairing),
    Shutdown,
    Invalid,
    Report(Notice),
    Exited(i32),
}

fn read_owner(events: Sender<Event>) {
    let mut control = io::stdin().lock();
    if let Ok(pair) = Pairing::read(&mut control) {
        if events.send(Event::Pair(pair)).is_err() {
            return;
        }
        if stop(&mut control) {
            let _ = events.send(Event::Shutdown);
            return;
        }
    }
    let _ = events.send(Event::Invalid);
}

pub fn start() -> io::Result<i32> {
    let options = Options::parse(std::env::args_os().skip(1))?;
    let assets = Resources::open(&options.data_dir)?;
    let (send, inbox) = channel();
    let parent = send.clone();
    thread::Builder::new()
        .name("studio-control".into())
        .spawn(move || read_owner(parent))?;
    let startup_deadline = Instant::now() + STARTUP;
    let Ok(Event::Pair(pair)) = inbox.recv_timeout(STARTUP) else {
        return Err(invalid());
    };
    let mut child = Command::new(&assets.server)
        .current_dir(&assets.root)
        .args(["--host", "127.0.0.1", "--port", "0", "--data-dir"])
        .arg(&options.data_dir)
        .arg("--nonce")
        .arg(&options.nonce)
        .env_remove("ZEEK_HOST")
        .env_remove("ZEEK_PORT")
        .env_remove("ZEEK_DATA_DIR")
        .env_remove("ZEEK_ALLOWED_ORIGINS")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()?;
    let pid = child.id();
    let mut pipe = child.stdin.take().ok_or_else(invalid)?;
    let mut report = BufReader::new(child.stdout.take().ok_or_else(invalid)?);
    output(
        "STUDIO_CHILD_STARTED",
        &Started {
            nonce: &options.nonce,
            pid,
        },
    )?;
    pair.forward(&mut pipe)?;

    let sender = send.clone();
    thread::Builder::new()
        .name("studio-readiness".into())
        .spawn(move || {
            let event = match Notice::read(&mut report, &options.nonce, pid) {
                Ok(notice) => Event::Report(notice),
                Err(_) => Event::Invalid,
            };
            if sender.send(event).is_ok() {
                // Only one parsed readiness message may cross the desktop boundary.
                let _ = io::copy(&mut report, &mut io::sink());
            }
        })?;
    thread::Builder::new()
        .name("studio-service-exit".into())
        .spawn(move || {
            let status = child
                .wait()
                .ok()
                .and_then(|s| s.code())
                .filter(|code| (0..=255).contains(code));
            let _ = send.send(Event::Exited(status.unwrap_or(1)));
        })?;

    let mut deadline = Some(startup_deadline);
    let mut stopping = false;
    let mut ready = false;
    let mut exited = None;
    let mut pipe = Some(pipe);
    loop {
        let next = match deadline {
            Some(until) => inbox
                .recv_timeout(until.saturating_duration_since(Instant::now()))
                .map_err(|_| invalid())?,
            None => inbox.recv().map_err(|_| invalid())?,
        };
        match next {
            Event::Report(notice) if !stopping => {
                if matches!(notice, Notice::Ready(_)) && exited.is_some() {
                    return Err(invalid());
                }
                notice.emit()?;
                if matches!(notice, Notice::Failed(_)) {
                    return Ok(1);
                }
                ready = true;
                deadline = None;
            }
            Event::Shutdown => {
                if let Some(mut control) = pipe.take() {
                    let _ = control.write_all(b"shutdown\n");
                }
                if let Some(code) = exited {
                    return Ok(code);
                }
                deadline = Some(Instant::now() + SHUTDOWN);
                stopping = true;
            }
            Event::Exited(code) if stopping || ready => return Ok(code),
            Event::Exited(code) => {
                // A startup error can already be buffered in stdout before the exit event arrives.
                exited = Some(code);
                deadline = Some(startup_deadline.min(Instant::now() + Duration::from_secs(1)));
            }
            Event::Report(_) | Event::Invalid if stopping => (),
            Event::Invalid | Event::Pair(_) | Event::Report(_) => return Err(invalid()),
        }
    }
}
