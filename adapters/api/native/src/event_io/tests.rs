use super::*;
use axum::{Extension, http::header, response::IntoResponse};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt, BufWriter, duplex},
    time::timeout,
};

const LIMIT: Duration = Duration::from_millis(25);

fn stream<T>(inner: T) -> (EventIo<T>, Peer) {
    let io = EventIo::new(inner, LIMIT);
    let peer = Peer {
        address: "127.0.0.1:0".parse().unwrap(),
        streaming: io.streaming.clone(),
    };
    peer.responding(&(Extension(EventResponse), ()).into_response());
    (io, peer)
}

#[tokio::test]
async fn stalled_single_and_vectored_event_writes_time_out() {
    for vectored in [false, true] {
        let (sender, _receiver) = duplex(1);
        let (mut io, _) = stream(sender);
        io.write_all(b"x").await.unwrap();
        let result = timeout(Duration::from_secs(2), async {
            if vectored {
                io.write_vectored(&[IoSlice::new(b"y"), IoSlice::new(b"z")])
                    .await
            } else {
                io.write(b"y").await
            }
        })
        .await
        .unwrap();
        assert_eq!(result.unwrap_err().kind(), io::ErrorKind::TimedOut);
    }
}

#[tokio::test]
async fn pending_flush_times_out_even_after_the_writer_accepted_all_bytes() {
    let (sender, _receiver) = duplex(1);
    let (mut io, _) = stream(BufWriter::with_capacity(16, sender));
    io.write_all(b"queued").await.unwrap();
    let result = timeout(Duration::from_secs(2), io.flush()).await.unwrap();
    assert_eq!(result.unwrap_err().kind(), io::ErrorKind::TimedOut);
}

#[tokio::test]
async fn idle_subscription_can_deliver_later_heartbeats_and_events() {
    let (sender, mut receiver) = duplex(128);
    let (mut io, _) = stream(sender);
    for data in [b": keep-alive\n\n".as_slice(), b"data: next\n\n"] {
        sleep(LIMIT * 2).await;
        io.write_all(data).await.unwrap();
        io.flush().await.unwrap();
        let mut received = vec![0; data.len()];
        receiver.read_exact(&mut received).await.unwrap();
        assert_eq!(received, data);
    }
}

#[tokio::test]
async fn an_ordinary_response_with_an_event_media_type_does_not_inherit_the_deadline() {
    let (sender, _receiver) = duplex(1);
    let (mut io, peer) = stream(sender);
    peer.responding(&([(header::CONTENT_TYPE, "text/event-stream")], "file").into_response());
    assert!(
        timeout(LIMIT * 3, io.write_all(b"large file"))
            .await
            .is_err()
    );
}
