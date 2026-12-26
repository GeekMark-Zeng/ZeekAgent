//! A loopback HTTP proxy inside the isolated image. It has no outbound
//! socket API. The owner matches each request to an approved endpoint.
use super::{decode, invalid};
use std::{
    io::{self, Read, Write},
    net::{Ipv6Addr, TcpListener, TcpStream},
    time::{Duration, Instant},
};

const CHUNK: usize = 16 * 1024;
const DENIED: &[u8] = b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n";
const OPENED: &[u8] = b"HTTP/1.1 200 Connection Established\r\n\r\n";

fn encode(bytes: &[u8]) -> String {
    let mut text = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        for nibble in [byte >> 4, byte & 15] {
            text.push(b"0123456789abcdef"[nibble as usize] as char);
        }
    }
    text
}

fn endpoint(authority: &str, default: u16) -> io::Result<(String, u16)> {
    let (name, value) = if let Some(raw) = authority.strip_prefix('[') {
        let (address, suffix) = raw.split_once(']').ok_or_else(invalid)?;
        let address: Ipv6Addr = address.parse().map_err(|_| invalid())?;
        let port = if suffix.is_empty() {
            None
        } else {
            Some(suffix.strip_prefix(':').ok_or_else(invalid)?)
        };
        (address.to_string(), port)
    } else {
        let (name, port) = authority
            .split_once(':')
            .map_or((authority, None), |(h, p)| (h, Some(p)));
        let name = name.trim_end_matches('.').to_ascii_lowercase();
        if name.len() > 253
            || name.split('.').any(|label| {
                label.is_empty()
                    || label.len() > 63
                    || label.starts_with('-')
                    || label.ends_with('-')
                    || !label
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b == b'-')
            })
        {
            return Err(invalid());
        }
        (name, port)
    };
    let port = match value {
        None => default,
        Some(v) if v.bytes().all(|b| b.is_ascii_digit()) => {
            v.parse::<u16>().map_err(|_| invalid())?
        }
        _ => return Err(invalid()),
    };
    if port == 0 {
        return Err(invalid());
    }
    Ok((name, port))
}

struct Request {
    host: String,
    port: u16,
    tunnel: bool,
    send: Vec<u8>,
}

fn parse(header: &[u8]) -> io::Result<Request> {
    let text = std::str::from_utf8(header).map_err(|_| invalid())?;
    let mut lines = text.split("\r\n");
    let mut fields = lines.next().ok_or_else(invalid)?.split(' ');
    let method = fields.next().ok_or_else(invalid)?;
    let uri = fields.next().ok_or_else(invalid)?;
    if !matches!(fields.next(), Some("HTTP/1.0" | "HTTP/1.1"))
        || fields.next().is_some()
        || method.is_empty()
        || !method.bytes().all(|b| b.is_ascii_uppercase())
        || uri.contains(['#', '\\'])
        || !uri.bytes().all(|b| b.is_ascii_graphic())
    {
        return Err(invalid());
    }
    let tunnel = method == "CONNECT";
    let mut rewrite = String::new();
    let (host, port) = if tunnel {
        endpoint(uri, 443)?
    } else {
        let raw = uri.strip_prefix("http://").ok_or_else(invalid)?;
        let (authority, route) = raw.split_at(raw.find(['/', '?']).unwrap_or(raw.len()));
        let target = endpoint(authority, 80)?;
        let slash = if route.starts_with('/') { "" } else { "/" };
        rewrite = format!(
            "{method} {slash}{route} HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n"
        );
        target
    };
    let mut content_length = false;
    let mut chunked = false;
    for line in lines {
        let (name, value) = line.split_once(':').ok_or_else(invalid)?;
        if name.is_empty()
            || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
            || value.bytes().any(|b| b != b'\t' && (b < 32 || b == 127))
        {
            return Err(invalid());
        }
        match name.to_ascii_lowercase().as_str() {
            "host" | "connection" | "proxy-authorization" | "proxy-connection" => continue,
            "content-length" => {
                if content_length || chunked || value.trim().parse::<u64>().is_err() {
                    return Err(invalid());
                }
                content_length = true;
            }
            "transfer-encoding" => {
                if chunked || content_length || !value.trim().eq_ignore_ascii_case("chunked") {
                    return Err(invalid());
                }
                chunked = true;
            }
            _ => {}
        }
        if !tunnel {
            rewrite.push_str(line);
            rewrite.push_str("\r\n");
        }
    }
    if !tunnel {
        rewrite.push_str("\r\n");
    }
    Ok(Request {
        host,
        port,
        tunnel,
        send: rewrite.into_bytes(),
    })
}

enum Stage {
    Header,
    Pending(bool),
    Connected,
    Closing,
}

struct Client {
    stream: TcpStream,
    id: u64,
    stage: Stage,
    queued: Vec<u8>,
    output: Vec<u8>,
    activity: Instant,
}

impl Client {
    fn command(&mut self, kind: &str, data: Option<&str>) -> io::Result<()> {
        match (kind, &self.stage, data) {
            ("OK", Stage::Pending(tunnel), None) => {
                if *tunnel {
                    self.output.extend_from_slice(OPENED);
                }
                self.stage = Stage::Connected;
            }
            ("DENY", Stage::Pending(_), None) => {
                self.output.extend_from_slice(DENIED);
                self.stage = Stage::Closing;
            }
            ("DATA", Stage::Connected, Some(data))
                if !data.is_empty() && data.len() <= CHUNK * 2 =>
            {
                if self.output.len() >= 4 * CHUNK {
                    self.stage = Stage::Closing;
                    self.output.clear();
                } else {
                    self.output.extend(decode(data)?);
                }
            }
            ("CLOSE", _, None) => self.stage = Stage::Closing,
            (_, Stage::Closing, _) => {}
            _ => return Err(invalid()),
        }
        Ok(())
    }

    fn step(&mut self, counter: &mut u64) -> io::Result<Option<String>> {
        if !self.output.is_empty() {
            match self.stream.write(&self.output) {
                Ok(0) => return Err(invalid()),
                Ok(size) => {
                    self.activity = Instant::now();
                    self.output.drain(..size);
                }
                Err(err) if err.kind() == io::ErrorKind::WouldBlock => {}
                Err(err) => return Err(err),
            }
        }
        if (!matches!(self.stage, Stage::Connected) || !self.output.is_empty())
            && self.activity.elapsed() > Duration::from_secs(15)
        {
            return Err(invalid());
        }
        match self.stage {
            Stage::Pending(_) => return Ok(None),
            Stage::Closing if self.output.is_empty() => return Err(invalid()),
            Stage::Closing => return Ok(None),
            _ => {}
        }
        if self.queued.is_empty() || matches!(self.stage, Stage::Header) {
            let mut bytes = [0u8; CHUNK];
            match self.stream.read(&mut bytes) {
                Ok(0) => return Err(invalid()),
                Ok(n) => self.queued.extend_from_slice(&bytes[..n]),
                Err(err) if err.kind() == io::ErrorKind::WouldBlock => return Ok(None),
                Err(err) => return Err(err),
            }
        }
        if matches!(self.stage, Stage::Header) {
            let Some(end) = self.queued.windows(4).position(|v| v == b"\r\n\r\n") else {
                if self.queued.len() >= CHUNK {
                    return Err(invalid());
                }
                return Ok(None);
            };
            if end + 4 > CHUNK {
                return Err(invalid());
            }
            let mut request = parse(&self.queued[..end])?;
            request.send.extend_from_slice(&self.queued[end + 4..]);
            self.queued = request.send;
            self.stage = Stage::Pending(request.tunnel);
            *counter = counter.checked_add(1).ok_or_else(invalid)?;
            self.id = *counter;
            // Host is a validated ASCII DNS name or a canonical IP literal.
            return Ok(Some(format!(
                "{{\"kind\":\"open\",\"id\":{},\"host\":\"{}\",\"port\":{}}}",
                self.id, request.host, request.port
            )));
        }
        let amount = self.queued.len().min(CHUNK);
        let bytes = encode(&self.queued[..amount]);
        self.queued.drain(..amount);
        Ok(Some(format!(
            "{{\"kind\":\"data\",\"id\":{},\"data\":\"{bytes}\"}}",
            self.id
        )))
    }
}

pub(super) struct Relay {
    listener: TcpListener,
    capacity: usize,
    clients: Vec<Client>,
    counter: u64,
}

impl Relay {
    pub(super) fn new(capacity: u8) -> io::Result<Self> {
        if !(1..=64).contains(&capacity) {
            return Err(invalid());
        }
        let listener = TcpListener::bind(("127.0.0.1", 0))?;
        listener.set_nonblocking(true)?;
        Ok(Self {
            listener,
            capacity: capacity as usize,
            clients: vec![],
            counter: 0,
        })
    }

    pub(super) fn port(&self) -> io::Result<u16> {
        Ok(self.listener.local_addr()?.port())
    }

    pub(super) fn command(&mut self, command: &str) -> io::Result<()> {
        let mut parts = command.split(' ');
        let kind = parts.next().ok_or_else(invalid)?;
        let id: u64 = parts
            .next()
            .ok_or_else(invalid)?
            .parse()
            .map_err(|_| invalid())?;
        let data = parts.next();
        if parts.next().is_some() || id == 0 || id > self.counter {
            return Err(invalid());
        }
        // The client can close while a response is in flight.
        if let Some(peer) = self.clients.iter_mut().find(|c| c.id == id) {
            peer.command(kind, data)?;
        }
        Ok(())
    }

    pub(super) fn poll(&mut self) -> io::Result<String> {
        for _ in 0..self.capacity {
            let (mut stream, _) = match self.listener.accept() {
                Ok(peer) => peer,
                Err(err) if err.kind() == io::ErrorKind::WouldBlock => break,
                Err(err) => return Err(err),
            };
            stream.set_nonblocking(true)?;
            if self.clients.len() >= self.capacity {
                // Discard one already-buffered request so closing the socket
                // does not reset the response on platforms with strict TCP close.
                let _ = stream.read(&mut [0; CHUNK]);
                let _ = stream
                    .write_all(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n");
                let _ = stream.shutdown(std::net::Shutdown::Write);
                continue;
            }
            self.clients.push(Client {
                stream,
                id: 0,
                stage: Stage::Header,
                queued: vec![],
                output: vec![],
                activity: Instant::now(),
            });
        }
        let mut events = vec![];
        self.clients.retain_mut(|peer| {
            match peer.step(&mut self.counter) {
                Ok(Some(event)) => events.push(event),
                Ok(None) => {}
                Err(_) => {
                    if peer.id > 0 {
                        events.push(format!("{{\"kind\":\"close\",\"id\":{}}}", peer.id));
                    }
                    return false;
                }
            }
            true
        });
        Ok(format!(
            "{{\"alive\":true,\"events\":[{}]}}\n",
            events.join(",")
        ))
    }
}
