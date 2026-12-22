//! The browser pairing secret is a pipe-only input. Protocol errors deliberately contain
//! neither raw input nor arbitrary strings provided by a failed service process.

use std::io::{self, BufRead, Read, Write};
use std::net::{Ipv4Addr, SocketAddrV4};

use serde::{Deserialize, Serialize};

const PAIR_PREFIX: &[u8] = b"browser_pair ";
const MAX_CONTROL_LINE: u64 = 256;
const MAX_SERVER_LINE: u64 = 4096;

pub fn invalid() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "Invalid private service protocol.",
    )
}

fn line(reader: &mut impl BufRead, limit: u64) -> io::Result<Vec<u8>> {
    let mut data = Vec::new();
    reader.take(limit).read_until(b'\n', &mut data)?;
    if data.pop() != Some(b'\n') {
        return Err(invalid());
    }
    if data.last() == Some(&b'\r') {
        data.pop();
    }
    Ok(data)
}

/// Intentionally no Debug, Display, Serialize or Clone implementation.
pub struct Pairing(Vec<u8>);

impl Pairing {
    pub fn read(reader: &mut impl BufRead) -> io::Result<Self> {
        let value = line(reader, MAX_CONTROL_LINE)?;
        let secret = value.strip_prefix(PAIR_PREFIX).ok_or_else(invalid)?;
        if secret.len() != 64
            || !secret
                .iter()
                .all(|ch| ch.is_ascii_hexdigit() && !ch.is_ascii_uppercase())
        {
            return Err(invalid());
        }
        Ok(Self(value))
    }

    pub fn forward(mut self, writer: &mut impl Write) -> io::Result<()> {
        self.0.push(b'\n');
        writer.write_all(&self.0)?;
        writer.flush()
    }
}

/// A truncated line or duplicate pairing also stops the owner. There is no other
/// control command, so a parent cannot redirect a running service.
pub fn stop(reader: &mut impl BufRead) -> bool {
    match line(reader, MAX_CONTROL_LINE) {
        Ok(value) => value == b"shutdown",
        Err(_) => true,
    }
}

#[derive(Serialize)]
pub struct Started<'a> {
    pub nonce: &'a str,
    pub pid: u32,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Ready {
    nonce: String,
    pid: u32,
    endpoint: String,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    paired_profile: bool,
}

#[derive(Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Reason {
    DataDirectoryBusy,
    DatabaseIncompatible,
    SdkRuntimeUnavailable,
    StartupFailed,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Maintenance {
    Upgrade,
    Compact,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ServiceError {
    nonce: String,
    reason: Reason,
    #[serde(skip_serializing_if = "Option::is_none")]
    maintenance_action: Option<Maintenance>,
}

pub enum Notice {
    Ready(Ready),
    Failed(ServiceError),
}

impl Notice {
    pub fn read(reader: &mut impl BufRead, nonce: &str, pid: u32) -> io::Result<Self> {
        let bytes = line(reader, MAX_SERVER_LINE)?;
        if let Some(raw) = bytes.strip_prefix(b"STUDIO_CORE_READY ") {
            let ready: Ready = serde_json::from_slice(raw).map_err(|_| invalid())?;
            let address = ready.endpoint.strip_prefix("http://").ok_or_else(invalid)?;
            let address = address.strip_suffix('/').unwrap_or(address);
            let target: SocketAddrV4 = address.parse().map_err(|_| invalid())?;
            if ready.nonce != nonce
                || ready.pid != pid
                || target.ip() != &Ipv4Addr::LOCALHOST
                || target.port() == 0
                || target.to_string() != address
            {
                return Err(invalid());
            }
            return Ok(Self::Ready(ready));
        }
        if let Some(raw) = bytes.strip_prefix(b"STUDIO_CORE_ERROR ") {
            let error: ServiceError = serde_json::from_slice(raw).map_err(|_| invalid())?;
            if error.nonce != nonce
                || (error.maintenance_action.is_some()
                    && error.reason != Reason::DatabaseIncompatible)
            {
                return Err(invalid());
            }
            return Ok(Self::Failed(error));
        }
        Err(invalid())
    }

    pub fn emit(&self) -> io::Result<()> {
        match self {
            Self::Ready(value) => output("STUDIO_CORE_READY", value),
            Self::Failed(value) => output("STUDIO_CORE_ERROR", value),
        }
    }
}

pub fn output(kind: &str, value: &impl Serialize) -> io::Result<()> {
    let mut output = io::stdout().lock();
    let data = serde_json::to_string(value).map_err(|_| invalid())?;
    writeln!(output, "{kind} {data}")?;
    output.flush()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_an_exact_pairing_line_is_forwarded() {
        let payload = format!("browser_pair {}\r\n", "f1".repeat(32));
        let parsed = Pairing::read(&mut payload.as_bytes()).unwrap();
        let mut pipe = Vec::new();
        parsed.forward(&mut pipe).unwrap();
        assert_eq!(pipe, payload.replace("\r\n", "\n").as_bytes());
    }

    #[test]
    fn malformed_or_truncated_pairing_is_rejected() {
        for line in [
            format!("browser_pair {}\n", "z".repeat(64)),
            format!("browser_pair {}", "3".repeat(64)),
            format!("browser_pair {}\n", "3".repeat(4096)),
            format!("browser_pair {}\n", "4".repeat(63)),
            format!("browser_pair {}\n", "F".repeat(64)),
            "shutdown\n".into(),
        ] {
            assert!(Pairing::read(&mut line.as_bytes()).is_err());
        }
    }

    fn ready(endpoint: &str, nonce: &str, pid: u32) -> io::Result<Notice> {
        let raw = serde_json::json!({"nonce":nonce,"pid":pid,"endpoint":endpoint});
        let line = format!("STUDIO_CORE_READY {raw}\n");
        Notice::read(&mut line.as_bytes(), "fixture", 100)
    }

    #[test]
    fn the_ready_endpoint_must_be_a_bare_local_http_listener() {
        assert!(ready("http://127.0.0.1:9123", "fixture", 100).is_ok());
        for endpoint in [
            "http://127.0.0.1:0",
            "http://127.0.0.2:9123",
            "http://localhost:9123",
            "https://127.0.0.1:9123",
            "http://127.0.0.1:9123?foo",
            "http://127.0.0.1:9123/api/v1",
            "http://user@127.0.0.1:9123",
        ] {
            assert!(ready(endpoint, "fixture", 100).is_err());
        }
    }

    #[test]
    fn a_different_launch_cannot_announce_readiness() {
        let endpoint = "http://127.0.0.1:9123";
        assert!(ready(endpoint, "bad", 100).is_err());
        assert!(ready(endpoint, "fixture", 101).is_err());
    }

    #[test]
    fn only_database_errors_may_request_offline_maintenance() {
        let line = concat!(
            "STUDIO_CORE_ERROR {\"nonce\":\"x\",\"reason\":\"database_incompatible\",",
            "\"maintenance_action\":\"upgrade\"}\n"
        );
        assert!(matches!(
            Notice::read(&mut line.as_bytes(), "x", 1),
            Ok(Notice::Failed(_))
        ));
        let line = line.replace("database_incompatible", "data_directory_busy");
        assert!(Notice::read(&mut line.as_bytes(), "x", 1).is_err());
    }

    #[test]
    fn unexpected_child_output_is_never_reflected_to_the_parent() {
        let line = "STUDIO_CORE_ERROR {\"nonce\":\"x\",\"reason\":\"data_directory_busy\",\"secret\":\"untrusted\"}\n";
        assert!(Notice::read(&mut line.as_bytes(), "x", 1).is_err());
        let long = format!("{}\n", "x".repeat(MAX_SERVER_LINE as usize));
        assert!(Notice::read(&mut long.as_bytes(), "x", 1).is_err());
    }
}
