//! The guard runs only in the selected Linux image. Its private input stream
//! accepts bounded snapshot records until the tool is started, then renewals.
use std::{
    fs,
    io::{self, Write},
    path::{Path, PathBuf},
    sync::mpsc::Receiver,
    time::Duration,
};

#[path = "export.rs"]
mod export;

#[derive(Clone, Copy, PartialEq)]
pub enum Mode {
    ReadOnly,
    Scratch,
    Command,
}

#[path = "relay.rs"]
mod relay;

fn invalid() -> io::Error {
    io::Error::from(io::ErrorKind::InvalidData)
}

fn decode(value: &str) -> io::Result<Vec<u8>> {
    let (pairs, remainder) = value.as_bytes().as_chunks::<2>();
    if !value.is_ascii() || !remainder.is_empty() {
        return Err(invalid());
    }
    pairs
        .iter()
        .map(|pair| {
            let a = (pair[0] as char).to_digit(16).ok_or_else(invalid)?;
            let b = (pair[1] as char).to_digit(16).ok_or_else(invalid)?;
            Ok(((a << 4) | b) as u8)
        })
        .collect()
}

fn target(root: &Path, encoded: &str) -> io::Result<PathBuf> {
    let relative = String::from_utf8(decode(encoded)?).map_err(|_| invalid())?;
    if relative.len() > 4096
        || relative.contains(['\\', ':', '\0'])
        || relative.split('/').any(|part| {
            matches!(part, "" | "." | "..")
                || part.eq_ignore_ascii_case(".git")
                || part.eq_ignore_ascii_case(".zeek")
        })
    {
        return Err(invalid());
    }
    Ok(root.join(relative))
}

#[cfg(unix)]
fn mode(path: &Path, bits: u32) -> io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(path, fs::Permissions::from_mode(bits))
}
#[cfg(all(test, not(unix)))]
fn mode(_path: &Path, _bits: u32) -> io::Result<()> {
    Ok(())
}

fn receive(input: &Receiver<String>, lease: Duration) -> io::Result<String> {
    input
        .recv_timeout(lease)
        .map_err(|_| io::Error::from(io::ErrorKind::TimedOut))
}

fn reply(output: &mut impl Write, body: &[u8]) -> io::Result<()> {
    output.write_all(body)?;
    output.flush()
}

pub fn serve(
    input: &Receiver<String>,
    mut sink: impl Write,
    root: &Path,
    lease: Duration,
    usage: Mode,
    capacity: u8,
) -> io::Result<()> {
    let readonly = usage == Mode::ReadOnly;
    let directory_mode = if readonly { 0o750 } else { 0o770 };
    if !fs::symlink_metadata(root)?.is_dir() || fs::read_dir(root)?.next().is_some() {
        return Err(invalid());
    }
    mode(root, directory_mode)?;
    reply(&mut sink, b"{\"guard\":1}\n")?;
    let mut count = 0;
    loop {
        let frame = receive(input, lease)?;
        if frame == "READY" {
            break;
        }
        count += 1;
        if count > 200_000 {
            return Err(invalid());
        }
        let mut parts = frame.split(' ');
        match parts.next() {
            Some("D") => {
                let path = target(root, parts.next().ok_or_else(invalid)?)?;
                if parts.next().is_some() {
                    return Err(invalid());
                }
                fs::create_dir(&path)?;
                mode(&path, directory_mode)?;
            }
            Some("F") => {
                let executable = parts
                    .next()
                    .and_then(|v| v.parse::<bool>().ok())
                    .ok_or_else(invalid)?;
                let mut left = parts
                    .next()
                    .and_then(|v| v.parse::<u64>().ok())
                    .filter(|n| *n <= 64 * 1024 * 1024)
                    .ok_or_else(invalid)?;
                let path = target(root, parts.next().ok_or_else(invalid)?)?;
                if parts.next().is_some() {
                    return Err(invalid());
                }
                let mut file = fs::File::create_new(&path)?;
                while left > 0 {
                    let chunk = receive(input, lease)?;
                    let bytes = decode(chunk.strip_prefix("B ").ok_or_else(invalid)?)?;
                    if bytes.is_empty() || bytes.len() as u64 > left {
                        return Err(invalid());
                    }
                    file.write_all(&bytes)?;
                    left -= bytes.len() as u64;
                }
                let mut permissions = if readonly { 0o640 } else { 0o660 };
                if executable {
                    permissions |= 0o110;
                }
                mode(&path, permissions)?;
            }
            _ => return Err(invalid()),
        }
    }
    if capacity > 0 {
        let mut relay = relay::Relay::new(capacity)?;
        let ready = format!("{{\"ready\":true,\"port\":{}}}\n", relay.port()?);
        reply(&mut sink, ready.as_bytes())?;
        loop {
            let frame = receive(input, lease)?;
            if frame == "EXPORT" && usage == Mode::Command {
                drop(relay);
                return export::send(input, &mut sink, root, lease);
            }
            if frame == "PING" {
                reply(&mut sink, relay.poll()?.as_bytes())?;
            } else {
                relay.command(&frame)?;
            }
        }
    }
    reply(&mut sink, b"{\"ready\":true}\n")?;
    loop {
        let frame = receive(input, lease)?;
        if frame == "EXPORT" && usage == Mode::Command {
            return export::send(input, &mut sink, root, lease);
        }
        if frame != "PING" {
            return Err(invalid());
        }
        reply(&mut sink, b"{\"alive\":true}\n")?;
    }
}
