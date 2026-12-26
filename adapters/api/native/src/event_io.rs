//! A blocked socket stops Hyper from polling the event body. Apply the
//! deadline to the transport itself, while leaving idle subscriptions alone.
use std::{
    io::{self, IoSlice},
    net::SocketAddr,
    pin::Pin,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    task::{Context, Poll},
    time::Duration,
};

use axum::{
    extract::connect_info::Connected,
    serve::{IncomingStream, Listener},
};
use tokio::{
    io::{AsyncRead, AsyncWrite, ReadBuf},
    net::{TcpListener, TcpStream},
    time::{Sleep, sleep},
};

#[cfg(test)]
mod tests;

/// Only successful SSE handlers attach this extension. Request headers and
/// user-provided artifact media types cannot switch on the event deadline.
#[derive(Clone, Copy)]
pub(super) struct EventResponse;

pub(super) struct LocalListener {
    inner: TcpListener,
    pub(super) send_timeout: Duration,
}

impl LocalListener {
    pub(super) fn new(inner: TcpListener) -> Self {
        Self {
            inner,
            send_timeout: Duration::from_secs(15),
        }
    }
}

impl Listener for LocalListener {
    type Io = EventIo<TcpStream>;
    type Addr = SocketAddr;

    async fn accept(&mut self) -> (Self::Io, Self::Addr) {
        let (socket, address) = Listener::accept(&mut self.inner).await;
        (EventIo::new(socket, self.send_timeout), address)
    }

    fn local_addr(&self) -> io::Result<Self::Addr> {
        self.inner.local_addr()
    }
}

#[derive(Clone)]
pub(super) struct Peer {
    pub(super) address: SocketAddr,
    streaming: Arc<AtomicBool>,
}

impl Connected<IncomingStream<'_, LocalListener>> for Peer {
    fn connect_info(stream: IncomingStream<'_, LocalListener>) -> Self {
        Self {
            address: *stream.remote_addr(),
            streaming: stream.io().streaming.clone(),
        }
    }
}

impl Peer {
    // The local HTTP/1 listener processes one response at a time per connection.
    pub(super) fn responding(&self, response: &axum::response::Response) {
        let active = response.extensions().get::<EventResponse>().is_some();
        self.streaming.store(active, Ordering::Release);
    }
}

#[derive(Default)]
struct Stall(Option<Pin<Box<Sleep>>>);

impl Stall {
    fn limit<T>(
        &mut self,
        cx: &mut Context<'_>,
        result: Poll<io::Result<T>>,
        active: &AtomicBool,
        timeout: Duration,
    ) -> Poll<io::Result<T>> {
        if result.is_ready() || !active.load(Ordering::Acquire) {
            self.0 = None;
            return result;
        }
        let deadline = self.0.get_or_insert_with(|| Box::pin(sleep(timeout)));
        if deadline.as_mut().poll(cx).is_ready() {
            return Poll::Ready(Err(io::ErrorKind::TimedOut.into()));
        }
        Poll::Pending
    }
}

pub(super) struct EventIo<T> {
    inner: T,
    streaming: Arc<AtomicBool>,
    timeout: Duration,
    write: Stall,
    flush: Stall,
}

impl<T> EventIo<T> {
    fn new(inner: T, timeout: Duration) -> Self {
        Self {
            inner,
            streaming: Arc::new(AtomicBool::new(false)),
            timeout,
            write: Stall::default(),
            flush: Stall::default(),
        }
    }
}

impl<T: AsyncRead + Unpin> AsyncRead for EventIo<T> {
    fn poll_read(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        data: &mut ReadBuf<'_>,
    ) -> Poll<io::Result<()>> {
        Pin::new(&mut self.get_mut().inner).poll_read(cx, data)
    }
}

impl<T: AsyncWrite + Unpin> AsyncWrite for EventIo<T> {
    fn poll_write(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        data: &[u8],
    ) -> Poll<io::Result<usize>> {
        let this = self.get_mut();
        let result = Pin::new(&mut this.inner).poll_write(cx, data);
        this.write.limit(cx, result, &this.streaming, this.timeout)
    }

    fn poll_write_vectored(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        data: &[IoSlice<'_>],
    ) -> Poll<io::Result<usize>> {
        let this = self.get_mut();
        let result = Pin::new(&mut this.inner).poll_write_vectored(cx, data);
        this.write.limit(cx, result, &this.streaming, this.timeout)
    }

    fn is_write_vectored(&self) -> bool {
        self.inner.is_write_vectored()
    }

    fn poll_flush(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        let this = self.get_mut();
        let result = Pin::new(&mut this.inner).poll_flush(cx);
        this.flush.limit(cx, result, &this.streaming, this.timeout)
    }

    fn poll_shutdown(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        let this = self.get_mut();
        let result = Pin::new(&mut this.inner).poll_shutdown(cx);
        this.flush.limit(cx, result, &this.streaming, this.timeout)
    }
}
