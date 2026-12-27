//! Local Engine HTTP over a pinned pipe. One exchange per connection,
//! bounded responses, no redirect, proxy, credential forwarding or retry.
use super::*;
use std::io;
use tokio::io::{AsyncBufReadExt, AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt, BufReader};
use zeroize::Zeroizing;

const HEADER_LIMIT: usize = 16 * 1024;
const API: &str = "/v1.43";

pub trait Pipe: AsyncRead + AsyncWrite + Unpin + Send {}
impl<T: AsyncRead + AsyncWrite + Unpin + Send> Pipe for T {}

pub trait Connector: Send + Sync {
    fn open(&self) -> Pending<'_, Box<dyn Pipe>>;
}

struct Local;

impl Connector for Local {
    fn open(&self) -> Pending<'_, Box<dyn Pipe>> {
        Box::pin(async {
            #[cfg(windows)]
            let pipe = tokio::net::windows::named_pipe::ClientOptions::new()
                .open(r"\\.\pipe\docker_engine")
                .map_err(transport)?;
            #[cfg(unix)]
            let pipe = tokio::net::UnixStream::connect("/var/run/docker.sock")
                .await
                .map_err(transport)?;
            #[cfg(any(windows, unix))]
            return Ok(Box::new(pipe) as Box<dyn Pipe>);
            #[cfg(not(any(windows, unix)))]
            Err(Error::Unsupported)
        })
    }
}

pub(super) fn transport(_: io::Error) -> Error {
    Error::Transport
}

#[derive(Clone)]
pub struct Engine(Arc<dyn Connector>);

type Wire = BufReader<Box<dyn Pipe>>;

struct Response {
    socket: Wire,
    status: u16,
    length: Option<usize>,
    chunked: bool,
    upgrade: bool,
}

async fn line(socket: &mut Wire, remaining: &mut usize) -> Result<String> {
    let mut bytes = Vec::new();
    let used = socket
        .take(*remaining as u64)
        .read_until(b'\n', &mut bytes)
        .await
        .map_err(transport)?;
    *remaining -= used;
    let text = std::str::from_utf8(&bytes).map_err(|_| Error::Protocol)?;
    Ok(text.strip_suffix("\r\n").ok_or(Error::Protocol)?.to_owned())
}

impl Response {
    async fn receive(mut socket: Wire) -> Result<Self> {
        let mut budget = HEADER_LIMIT;
        let status = line(&mut socket, &mut budget).await?;
        let code = status
            .strip_prefix("HTTP/1.1 ")
            .and_then(|s| s.split(' ').next())
            .filter(|s| s.len() == 3)
            .and_then(|s| s.parse().ok())
            .ok_or(Error::Protocol)?;
        let mut length = None;
        let mut chunked = false;
        let mut upgrade = false;
        loop {
            let hdr = line(&mut socket, &mut budget).await?;
            if hdr.is_empty() {
                break;
            }
            let (name, value) = hdr.split_once(':').ok_or(Error::Protocol)?;
            let value = value.trim();
            match name.to_ascii_lowercase().as_str() {
                "content-length" if length.is_none() && !chunked => {
                    length = Some(value.parse::<usize>().map_err(|_| Error::Protocol)?)
                }
                "transfer-encoding"
                    if length.is_none() && !chunked && value.eq_ignore_ascii_case("chunked") =>
                {
                    chunked = true
                }
                "upgrade" if value.eq_ignore_ascii_case("tcp") && !upgrade => upgrade = true,
                "upgrade" | "content-length" | "transfer-encoding" | "content-encoding" => {
                    return Err(Error::Protocol);
                }
                _ => (),
            }
        }
        Ok(Self {
            socket,
            status: code,
            length,
            chunked,
            upgrade,
        })
    }

    async fn bytes(mut self) -> Result<Vec<u8>> {
        let mut bytes = Vec::new();
        let mut budget = HEADER_LIMIT;
        loop {
            let size = if self.chunked {
                let header = line(&mut self.socket, &mut budget).await?;
                usize::from_str_radix(&header, 16).map_err(|_| Error::Protocol)?
            } else {
                self.length.ok_or(Error::Protocol)?
            };
            let start = bytes.len();
            if size > LIMIT - start {
                return Err(Error::Limit);
            }
            if size == 0 {
                if self.chunked && !line(&mut self.socket, &mut budget).await?.is_empty() {
                    return Err(Error::Protocol);
                }
                break;
            }
            bytes.resize(start + size, 0);
            self.socket
                .read_exact(&mut bytes[start..])
                .await
                .map_err(transport)?;
            if !self.chunked {
                break;
            }
            if !line(&mut self.socket, &mut budget).await?.is_empty() {
                return Err(Error::Protocol);
            }
        }
        Ok(bytes)
    }

    async fn body(self) -> Result<Value> {
        let bytes = self.bytes().await?;
        let text = std::str::from_utf8(&bytes).map_err(|_| Error::Protocol)?;
        zeekagent_domain::strict_json(text).map_err(|_| Error::Protocol)
    }
}

impl Engine {
    pub fn local() -> Self {
        Self(Arc::new(Local))
    }

    /// Only host assembly can provide an in-process test peer. There is no
    /// corresponding network address, environment variable or API parameter.
    pub fn with_connector(connector: Arc<dyn Connector>) -> Self {
        Self(connector)
    }

    #[cfg(any(test, feature = "maintenance"))]
    pub(super) async fn pull_progress(&self, image: &str, tag: &str) -> Result<Vec<u8>> {
        // A missing tag pulls all tags. The maintenance parser supplies one explicit selector.
        if image.is_empty() || tag.is_empty() {
            return Err(Error::Definition);
        }
        let query = url::form_urlencoded::Serializer::new(String::new())
            .append_pair("fromImage", image)
            .append_pair("tag", tag)
            .finish();
        let path = format!("/images/create?{query}");
        tokio::time::timeout(Duration::from_secs(300), async {
            let response = self.exchange("POST", &path, None, false).await?;
            if response.status != 200 || response.upgrade {
                return Err(Error::Transport);
            }
            response.bytes().await
        })
        .await
        .map_err(|_| Error::Timeout)?
    }

    async fn exchange(
        &self,
        method: &str,
        path: &str,
        request: Option<&Value>,
        upgrade: bool,
    ) -> Result<Response> {
        if !path.starts_with('/') || !path.bytes().all(|b| b.is_ascii_graphic()) {
            return Err(Error::Protocol);
        }
        let body = Zeroizing::new(match request {
            Some(value) => serde_json::to_vec(value).map_err(|_| Error::Protocol)?,
            None => vec![],
        });
        if body.len() > LIMIT {
            return Err(Error::Limit);
        }
        let connection = if upgrade {
            "Connection: Upgrade\r\nUpgrade: tcp"
        } else {
            "Connection: close"
        };
        let header = format!(
            "{method} {API}{path} HTTP/1.1\r\nHost: localhost\r\n{connection}\r\n\
            Content-Type: application/json\r\nContent-Length: {}\r\n\r\n",
            body.len()
        );
        let mut socket = self.0.open().await?;
        socket
            .write_all(header.as_bytes())
            .await
            .map_err(transport)?;
        socket.write_all(&body).await.map_err(transport)?;
        socket.flush().await.map_err(transport)?;
        Response::receive(BufReader::new(socket)).await
    }

    pub(super) async fn request(
        &self,
        method: &str,
        path: &str,
        request: Option<&Value>,
        status: u16,
    ) -> Result<Value> {
        tokio::time::timeout(Duration::from_secs(5), async {
            let reply = self.exchange(method, path, request, false).await?;
            if reply.status == 404 && matches!(method, "GET" | "DELETE") {
                return Ok(Value::Null);
            }
            if reply.status != status || reply.upgrade {
                return Err(Error::Transport);
            }
            if status == 204 {
                return Ok(Value::Null);
            }
            let value = reply.body().await?;
            if !value.is_object() {
                return Err(Error::Protocol);
            }
            Ok(value)
        })
        .await
        .map_err(|_| Error::Timeout)?
    }

    pub(super) async fn attach(&self, path: &str, body: Option<&Value>) -> Result<Stream> {
        let response = tokio::time::timeout(
            Duration::from_secs(5),
            self.exchange("POST", path, body, true),
        )
        .await
        .map_err(|_| Error::Timeout)??;
        if response.status != 101
            || !response.upgrade
            || response.chunked
            || response.length.is_some_and(|n| n > 0)
        {
            return Err(Error::Protocol);
        }
        Ok(Stream {
            socket: response.socket,
            frame: vec![],
            stderr: LIMIT,
            bytes: vec![],
            offset: 0,
        })
    }
}

/// The Engine demultiplexer keeps an incremental buffer. MCP and guard
/// messages may cross frame boundaries, and stderr is never model input.
pub(super) struct Stream {
    socket: Wire,
    frame: Vec<u8>,
    stderr: usize,
    bytes: Vec<u8>,
    offset: usize,
}

impl Stream {
    pub(super) async fn control(&mut self, message: &str) -> Result<()> {
        if message.len() > 65534 || message.contains(['\r', '\n']) {
            return Err(Error::Limit);
        }
        let sink = self.socket.get_mut();
        sink.write_all(message.as_bytes())
            .await
            .map_err(transport)?;
        sink.write_all(b"\n").await.map_err(transport)?;
        sink.flush().await.map_err(transport)
    }

    pub(super) async fn write(&mut self, message: &Value) -> Result<()> {
        let mut bytes = Zeroizing::new(serde_json::to_vec(message).map_err(|_| Error::Protocol)?);
        if bytes.len() > LIMIT {
            return Err(Error::Limit);
        }
        bytes.push(b'\n');
        self.socket
            .get_mut()
            .write_all(&bytes)
            .await
            .map_err(transport)?;
        self.socket.get_mut().flush().await.map_err(transport)
    }

    pub(super) fn try_read(&mut self) -> Result<Option<Value>> {
        use futures_util::FutureExt;
        self.read().now_or_never().transpose()
    }

    /// Polling an idle channel can stop at any byte. Keep partial headers
    /// and payloads in the channel instead of the temporary read future.
    async fn fill(&mut self, size: usize) -> Result<()> {
        while self.frame.len() < size {
            let data = self.socket.fill_buf().await.map_err(transport)?;
            if data.is_empty() {
                return Err(Error::Transport);
            }
            let count = data.len().min(size - self.frame.len());
            self.frame.extend_from_slice(&data[..count]);
            self.socket.consume(count);
        }
        Ok(())
    }

    /// Exec writes opaque stdout and stderr. Only a clean EOF between
    /// frames ends a command. A truncated frame is not an exit receipt.
    pub(super) async fn output(&mut self, limit: usize) -> Result<(Vec<u8>, Vec<u8>)> {
        let (mut stdout, mut stderr) = (Vec::new(), Vec::new());
        let mut remaining = limit;
        loop {
            if self.frame.is_empty() && self.socket.fill_buf().await.map_err(transport)?.is_empty()
            {
                return Ok((stdout, stderr));
            }
            let (channel, size) = self.header().await?;
            remaining = remaining.checked_sub(size).ok_or(Error::Limit)?;
            self.fill(size + 8).await?;
            let target = if channel == 1 {
                &mut stdout
            } else {
                &mut stderr
            };
            target.extend_from_slice(&self.frame[8..]);
            self.frame.clear();
        }
    }

    async fn header(&mut self) -> Result<(u8, usize)> {
        self.fill(8).await?;
        if !matches!(self.frame[0], 1 | 2) || self.frame[1..4] != [0, 0, 0] {
            return Err(Error::Protocol);
        }
        let size = u32::from_be_bytes(self.frame[4..8].try_into().unwrap()) as usize;
        if size == 0 || size > LIMIT {
            return Err(Error::Limit);
        }
        Ok((self.frame[0], size))
    }

    pub(super) async fn read(&mut self) -> Result<Value> {
        loop {
            if let Some(pos) = self.bytes[self.offset..].iter().position(|b| *b == b'\n') {
                let end = self.offset + pos;
                if end > LIMIT {
                    return Err(Error::Limit);
                }
                let text = std::str::from_utf8(&self.bytes[..end]).map_err(|_| Error::Protocol)?;
                let value = zeekagent_domain::strict_json(text).map_err(|_| Error::Protocol)?;
                self.bytes.drain(..=end);
                self.offset = 0;
                return Ok(value);
            }
            if self.bytes.len() > LIMIT {
                return Err(Error::Limit);
            }
            self.offset = self.bytes.len();
            let (_, length) = self.header().await?;
            self.fill(8 + length).await?;
            if self.frame[0] == 2 {
                self.stderr = self.stderr.checked_sub(length).ok_or(Error::Limit)?;
            } else {
                self.bytes.extend_from_slice(&self.frame[8..]);
            }
            self.frame.clear();
        }
    }
}
