//! Private stdio role for a single browser snapshot. The supervising service
//! owns the PSEC job, the lease, the readiness deadline and the only pipe.
//! No socket, browser ticket, provider settings or arbitrary host path here.

mod gateway;

use std::{
    ffi::OsStr,
    io::{self, BufRead, Read, Write},
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    path::{Component, Path},
    ptr::null_mut,
};

use base64::{Engine, engine::general_purpose::STANDARD};
use percent_encoding::percent_decode_str;
use serde::Deserialize;
use serde_json::{Value, json};
use windows_sys::Win32::{
    Security::{GetTokenInformation, TOKEN_QUERY, TokenIsAppContainer},
    Storage::FileSystem::{FILE_TYPE_PIPE, GetFileType},
    System::{
        JobObjects::IsProcessInJob,
        Threading::{GetCurrentProcess, OpenProcessToken},
    },
};

const BODY_LIMIT: usize = 1024 * 1024;
const HEADER_LIMIT: usize = 8192;
const FRAME_LIMIT: u64 = 2 * 1024 * 1024;

fn invalid() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "Invalid snapshot application exchange.",
    )
}

fn private_role() -> io::Result<()> {
    if std::env::var_os("ZEEK_BROWSER_TICKET").is_some()
        || std::env::var_os("ZEEK_VALIDATION_SCRATCH").is_none_or(|p| !Path::new(&p).is_absolute())
    {
        return Err(invalid());
    }
    let mut token = null_mut();
    let (mut job, mut isolated, mut size) = (0, 0_u32, 0_u32);
    // SAFETY: standard handles are borrowed. All out pointers are initialized.
    // The current process token, once opened, is released by OwnedHandle.
    unsafe {
        let this = GetCurrentProcess();
        if GetFileType(io::stdin().as_raw_handle()) != FILE_TYPE_PIPE
            || GetFileType(io::stdout().as_raw_handle()) != FILE_TYPE_PIPE
            || IsProcessInJob(this, null_mut(), &mut job) == 0
            || job == 0
            || OpenProcessToken(this, TOKEN_QUERY, &mut token) == 0
        {
            return Err(invalid());
        }
        let token = OwnedHandle::from_raw_handle(token);
        if GetTokenInformation(
            token.as_raw_handle(),
            TokenIsAppContainer,
            (&mut isolated as *mut u32).cast(),
            4,
            &mut size,
        ) == 0
            || size != 4
            || isolated != 1
        {
            return Err(invalid());
        }
    }
    Ok(())
}

fn parameters(args: &[String]) -> io::Result<(&str, &str, &str)> {
    let [version, script, mount] = args else {
        return Err(invalid());
    };
    let entry = Path::new(script);
    if !matches!(version.as_str(), "311" | "312" | "313" | "314")
        || entry.extension() != Some(OsStr::new("py"))
        || entry
            .components()
            .any(|p| !matches!(p, Component::Normal(_)))
        || script.contains([':', '\\'])
        || script.chars().any(char::is_control)
        || !mount.starts_with('/')
        || mount.len() > 160
        || mount[1..].split('/').any(|s| {
            s.is_empty()
                || !s
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
        })
    {
        return Err(invalid());
    }
    Ok((version, script, mount))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    sequence: u64,
    method: String,
    path: String,
    port: u16,
    content_type: String,
    body: String,
}

struct Cgi {
    fields: [(&'static std::ffi::CStr, String); 9],
    body: Vec<u8>,
}

impl Request {
    fn parse(self, mount: &str, sequence: u64) -> io::Result<Cgi> {
        if self.sequence != sequence
            || self.port == 0
            || self.path.len() > 4096
            || !matches!(
                self.method.as_str(),
                "GET" | "HEAD" | "POST" | "PUT" | "PATCH" | "DELETE"
            )
            || self.content_type.len() > 256
            || !self.content_type.bytes().all(|b| (32..127).contains(&b))
            || self.path.contains('#')
            || !self.path.bytes().all(|b| (33..127).contains(&b))
        {
            return Err(invalid());
        }
        let (path, query) = self.path.split_once('?').unwrap_or((&self.path, ""));
        let tail = path.strip_prefix(mount).ok_or_else(invalid)?;
        if !tail.is_empty() && !tail.starts_with('/') {
            return Err(invalid());
        }
        let mut info = String::new();
        // WSGI represents the original octets as Latin-1 code points.
        for (i, segment) in tail.split('/').enumerate() {
            let raw = percent_decode_str(segment).collect::<Vec<_>>();
            if matches!(raw.as_slice(), b"." | b"..")
                || raw
                    .iter()
                    .any(|b| b.is_ascii_control() || matches!(b, b'/' | b'\\'))
            {
                return Err(invalid());
            }
            if i > 0 {
                info.push('/');
            }
            info.extend(raw.into_iter().map(char::from));
        }
        let body = STANDARD.decode(self.body).map_err(|_| invalid())?;
        if body.len() > BODY_LIMIT {
            return Err(invalid());
        }
        Ok(Cgi {
            fields: [
                (c"REQUEST_METHOD", self.method),
                (c"SCRIPT_NAME", mount.to_owned()),
                (c"PATH_INFO", info),
                (c"QUERY_STRING", query.into()),
                (c"CONTENT_TYPE", self.content_type),
                (c"CONTENT_LENGTH", body.len().to_string()),
                (c"SERVER_NAME", "127.0.0.1".into()),
                (c"SERVER_PORT", self.port.to_string()),
                (c"SERVER_PROTOCOL", "HTTP/1.1".into()),
            ],
            body,
        })
    }
}

fn reply(sequence: u64, bytes: &[u8]) -> io::Result<Value> {
    let end = bytes
        .windows(4)
        .position(|x| x == b"\r\n\r\n")
        .ok_or_else(invalid)?;
    let payload = &bytes[end + 4..];
    if end > HEADER_LIMIT || payload.len() > BODY_LIMIT {
        return Err(invalid());
    }
    let headers = std::str::from_utf8(&bytes[..end]).map_err(|_| invalid())?;
    let (mut status, mut media, mut location) = (None, None, None);
    for field in headers.split("\r\n") {
        let (name, value) = field.split_once(':').ok_or_else(invalid)?;
        let slot = match name.to_ascii_lowercase().as_str() {
            "status" => &mut status,
            "content-type" => &mut media,
            "location" => &mut location,
            _ => continue,
        };
        if slot.replace(value.trim()).is_some() {
            return Err(invalid());
        }
    }
    let code = status
        .and_then(|s| s.split_whitespace().next())
        .and_then(|s| s.parse::<u16>().ok())
        .filter(|n| (200..=599).contains(n))
        .ok_or_else(invalid)?;
    Ok(
        json!({"sequence":sequence,"status":code,"content_type":media.unwrap_or("application/octet-stream"),
        "body":STANDARD.encode(payload),"location":location.unwrap_or("")}),
    )
}

pub(super) fn run() -> io::Result<()> {
    private_role()?;
    let args = std::env::args_os()
        .skip(2)
        .map(|s| s.into_string().map_err(|_| invalid()))
        .collect::<Result<Vec<_>, _>>()?;
    let (version, entry, mount) = parameters(&args)?;
    let (mut input, mut output) = (io::stdin().lock(), io::stdout().lock());
    let mut project = None;
    let mut port = None;
    for sequence in 1..=512 {
        let mut frame = Vec::new();
        let length = (&mut input)
            .take(FRAME_LIMIT + 1)
            .read_until(b'\n', &mut frame)?;
        if length == 0 {
            return Ok(());
        }
        if frame.pop() != Some(b'\n') {
            return Err(invalid());
        }
        let request: Request = serde_json::from_slice(&frame).map_err(|_| invalid())?;
        if port
            .replace(request.port)
            .is_some_and(|p| p != request.port)
        {
            return Err(invalid());
        }
        let message = request.parse(mount, sequence)?;
        let handler = match &mut project {
            Some(current) => current,
            None => project.insert(gateway::Project::open(version, entry)?),
        };
        let result = reply(sequence, &handler.exchange(message)?)?;
        serde_json::to_writer(&mut output, &result)?;
        output.write_all(b"\n")?;
        output.flush()?;
    }
    Ok(())
}
