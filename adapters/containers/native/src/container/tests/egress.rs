//! Exercise the image guard with real loopback HTTP clients. All outbound
//! sockets terminate in memory, including the authorized synthetic target.
use super::*;
use std::{io, sync::mpsc};
use tokio::{net::TcpStream, sync::mpsc as events, time::timeout};

#[derive(Default)]
struct Records {
    revoked: AtomicBool,
    targets: Mutex<Vec<Target>>,
    received: Arc<Mutex<Vec<u8>>>,
}

impl Access for Records {
    fn check(&self) -> Pending<'_, ()> {
        Box::pin(async move {
            if self.revoked.load(Ordering::Acquire) {
                Err(Error::Authority)
            } else {
                Ok(())
            }
        })
    }

    fn read<'a>(&'a self, _file: &'a File) -> Pending<'a, Vec<u8>> {
        Box::pin(async { Err(Error::Authority) })
    }

    fn connect<'a>(&'a self, target: &'a Target) -> Pending<'a, Box<dyn Pipe>> {
        Box::pin(async move {
            self.targets.lock().unwrap().push(target.clone());
            let (io, mut peer) = duplex(32 * 1024);
            let received = self.received.clone();
            tokio::spawn(async move {
                let mut data = [0; 8192];
                while let Ok(size) = peer.read(&mut data).await {
                    if size == 0 {
                        break;
                    }
                    received.lock().unwrap().extend_from_slice(&data[..size]);
                    if peer.write_all(&data[..size]).await.is_err() {
                        break;
                    }
                }
            });
            Ok(Box::new(io) as Box<dyn Pipe>)
        })
    }
}

struct Replies(events::UnboundedSender<Value>);

impl io::Write for Replies {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.0
            .send(serde_json::from_slice(bytes)?)
            .map_err(|_| io::ErrorKind::BrokenPipe)?;
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

struct Bridge {
    port: u16,
    records: Arc<Records>,
    task: tokio::task::JoinHandle<()>,
    worker: Option<std::thread::JoinHandle<()>>,
    stop: Option<tokio::sync::oneshot::Sender<()>>,
}

impl Bridge {
    async fn start(limits: Limits) -> Self {
        let records = Arc::new(Records::default());
        let target = Target {
            host: "approved.invalid".into(),
            port: 8080,
            allow_private: false,
        };
        let mut owner = proxy::Proxy::new(vec![target], &limits, records.clone());
        let (send, input) = mpsc::channel();
        let (output, mut receive) = events::unbounded_channel();
        let worker = std::thread::spawn(move || {
            let scratch = Scratch::new();
            let result = guard::serve(
                &input,
                Replies(output),
                &scratch.0,
                Duration::from_secs(5),
                guard::Mode::ReadOnly,
                limits.max_connections as u8,
            );
            assert_eq!(result.unwrap_err().kind(), io::ErrorKind::TimedOut);
        });
        assert_eq!(receive.recv().await.unwrap(), json!({"guard":1}));
        send.send("READY".into()).unwrap();
        let ready = receive.recv().await.unwrap();
        assert_eq!(ready["ready"], true);
        let port = ready["port"].as_u64().unwrap() as u16;
        let (stop, mut done) = tokio::sync::oneshot::channel();
        let task = tokio::spawn(async move {
            loop {
                send.send("PING".into()).unwrap();
                let report = receive.recv().await.unwrap();
                for command in owner.tick(report).unwrap() {
                    send.send(command).unwrap();
                }
                tokio::select! {
                    _ = &mut done => break,
                    _ = tokio::time::sleep(Duration::from_millis(2)) => {}
                }
            }
        });
        Self {
            port,
            records,
            task,
            worker: Some(worker),
            stop: Some(stop),
        }
    }

    async fn finish(mut self) {
        self.stop.take().unwrap().send(()).unwrap();
        (&mut self.task).await.unwrap();
        self.worker.take().unwrap().join().unwrap();
    }

    async fn send(&self, header: &[u8]) -> TcpStream {
        let mut stream = TcpStream::connect(("127.0.0.1", self.port)).await.unwrap();
        stream.write_all(header).await.unwrap();
        stream
    }

    async fn tunnel(&self) -> TcpStream {
        let mut stream = self
            .send(b"CONNECT approved.invalid:8080 HTTP/1.1\r\n\r\n")
            .await;
        expect(&mut stream, b"HTTP/1.1 200 Connection Established\r\n\r\n").await;
        stream
    }
}

async fn expect(stream: &mut TcpStream, bytes: &[u8]) {
    let mut observed = vec![0; bytes.len()];
    timeout(Duration::from_secs(5), stream.read_exact(&mut observed))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(observed, bytes);
}

async fn closed(stream: &mut TcpStream) {
    let mut byte = [0];
    assert_eq!(
        timeout(Duration::from_secs(5), stream.read(&mut byte))
            .await
            .unwrap()
            .unwrap(),
        0
    );
}

#[tokio::test]
async fn approved_http_rewrites_the_authority_and_removes_proxy_credentials() {
    let bridge = Bridge::start(Limits::default()).await;
    let mut stream = bridge
        .send(
            b"GET http://approved.invalid:8080/f?q=1 HTTP/1.1\r\nHost: different.invalid\r\n\
          Proxy-Authorization: secret\r\nX-Keep: kept\r\n\r\n",
        )
        .await;
    let expected = b"GET /f?q=1 HTTP/1.1\r\nHost: approved.invalid:8080\r\nConnection: close\r\nX-Keep: kept\r\n\r\n";
    expect(&mut stream, expected).await;
    assert_eq!(bridge.records.received.lock().unwrap().as_slice(), expected);
    let targets = bridge.records.targets.lock().unwrap().clone();
    assert_eq!(targets.len(), 1);
    assert_eq!(targets[0].host, "approved.invalid");
    assert_eq!(targets[0].port, 8080);
    assert!(!targets[0].allow_private);
    bridge.finish().await;
}

#[tokio::test]
async fn target_and_port_must_both_be_approved_before_a_dial() {
    let bridge = Bridge::start(Limits::default()).await;
    for authority in ["approved.invalid:8081", "other.invalid:8080", "[::1]:8080"] {
        let mut stream = bridge
            .send(format!("CONNECT {authority} HTTP/1.1\r\n\r\n").as_bytes())
            .await;
        expect(
            &mut stream,
            b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n",
        )
        .await;
        closed(&mut stream).await;
    }
    assert!(bridge.records.targets.lock().unwrap().is_empty());
    bridge.finish().await;
}

#[tokio::test]
async fn invalid_or_ambiguous_requests_never_reach_the_host_connector() {
    let bridge = Bridge::start(Limits::default()).await;
    for header in [
        "CONNECT user@approved.invalid:8080 HTTP/1.1",
        "CONNECT approved.invalid:8080/path HTTP/1.1",
        "GET http://approved.invalid:8080/ HTTP/1.1\r\n Proxy-Authorization: token",
        "GET http://approved.invalid:8080/ HTTP/1.1\r\nTransfer-Encoding: chunked\r\nContent-Length: 3",
    ] {
        let mut stream = bridge.send(format!("{header}\r\n\r\n").as_bytes()).await;
        closed(&mut stream).await;
    }
    assert!(bridge.records.targets.lock().unwrap().is_empty());
    bridge.finish().await;
}

#[tokio::test]
async fn tunnel_preserves_binary_frames_larger_than_the_control_message_limit() {
    let bridge = Bridge::start(Limits::default()).await;
    let mut stream = bridge.tunnel().await;
    let data = (0u8..=255).collect::<Vec<_>>().repeat(300);
    stream.write_all(&data).await.unwrap();
    expect(&mut stream, &data).await;
    assert_eq!(*bridge.records.received.lock().unwrap(), data);
    bridge.finish().await;
}

#[tokio::test]
async fn withdrawing_permission_stops_an_open_tunnel_before_new_bytes_leave() {
    let bridge = Bridge::start(Limits::default()).await;
    let mut stream = bridge.tunnel().await;
    stream.write_all(b"first").await.unwrap();
    expect(&mut stream, b"first").await;
    bridge.records.revoked.store(true, Ordering::Release);
    stream.write_all(b"revoked").await.unwrap();
    closed(&mut stream).await;
    assert_eq!(bridge.records.received.lock().unwrap().as_slice(), b"first");
    bridge.finish().await;
}

#[tokio::test]
async fn the_two_directions_share_one_budget_across_connections() {
    let bridge = Bridge::start(Limits {
        max_transfer_bytes: 9,
        ..Limits::default()
    })
    .await;
    let mut first = bridge.tunnel().await;
    first.write_all(b"four").await.unwrap();
    expect(&mut first, b"four").await;
    let mut second = bridge.tunnel().await;
    second.write_all(b"over").await.unwrap();
    closed(&mut second).await;
    assert_eq!(bridge.records.received.lock().unwrap().as_slice(), b"four");
    bridge.finish().await;
}

#[tokio::test]
async fn capacity_is_enforced_before_opening_a_second_socket() {
    let bridge = Bridge::start(Limits {
        max_connections: 1,
        ..Limits::default()
    })
    .await;
    let _first = bridge.tunnel().await;
    let mut second = bridge
        .send(b"CONNECT approved.invalid:8080 HTTP/1.1\r\n\r\n")
        .await;
    expect(
        &mut second,
        b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n",
    )
    .await;
    assert_eq!(bridge.records.targets.lock().unwrap().len(), 1);
    bridge.finish().await;
}

#[tokio::test]
async fn an_idle_tunnel_releases_its_connection() {
    let bridge = Bridge::start(Limits {
        idle_timeout_seconds: 0.15,
        ..Limits::default()
    })
    .await;
    let mut stream = bridge.tunnel().await;
    closed(&mut stream).await;
    bridge.finish().await;
}
