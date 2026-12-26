use std::time::Duration;

use serde_json::json;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpSocket,
    sync::oneshot,
    time::timeout,
};
use zeekagent_storage::{Call, Store, emit};

use crate::Server;

#[tokio::test]
async fn a_stalled_subscriber_cannot_hold_the_service_or_profile_open() {
    let temp = tempfile::tempdir().unwrap();
    let root = temp.path().join("profile");
    let mut server = Server::bind("127.0.0.1:0".parse().unwrap(), root.clone(), vec![])
        .await
        .unwrap();
    assert_eq!(server.listener.send_timeout, Duration::from_secs(15));
    server.listener.send_timeout = Duration::from_millis(400);
    let address = server.address();
    let store = server.resources().store;
    let (stop, shutdown) = oneshot::channel();
    let service = tokio::spawn(server.serve(async {
        let _ = shutdown.await;
    }));
    let socket = TcpSocket::new_v4().unwrap();
    socket.set_recv_buffer_size(1024).unwrap();
    let mut client = BufReader::new(socket.connect(address).await.unwrap());
    let request = format!("GET /api/v1/events HTTP/1.1\r\nHost: {address}\r\n\r\n");
    client.write_all(request.as_bytes()).await.unwrap();
    timeout(Duration::from_secs(5), async {
        let mut line = String::new();
        client.read_line(&mut line).await.unwrap();
        assert!(line.starts_with("HTTP/1.1 200"), "{line}");
        loop {
            line.clear();
            assert_ne!(client.read_line(&mut line).await.unwrap(), 0);
            if line == "\r\n" {
                break;
            }
        }
        let mut call = Call::new("syntheticEvent");
        call.epoch = store.epoch().to_owned();
        store
            .write(move |db| {
                let frame = json!({"text":"x".repeat(64 * 1024)});
                for _ in 0..128 {
                    emit(db, &call, "message.delta", frame.clone(), json!({}))?;
                }
                Ok(())
            })
            .await
            .unwrap();
        assert!(!client.fill_buf().await.unwrap().is_empty());
    })
    .await
    .expect("the event stream must start before the peer stops reading");
    drop(store);
    // Keep the subscriber connected while the server fills the send buffer.
    tokio::time::sleep(Duration::from_millis(250)).await;
    stop.send(()).unwrap();
    timeout(Duration::from_secs(3), service)
        .await
        .expect("a blocked client must not prevent shutdown")
        .unwrap()
        .unwrap();
    let replacement = Store::open(root).await.unwrap();
    replacement.shutdown().await.unwrap();
    drop(client);
}
