//! Choose the listener before the endpoint is announced or a request can start.
use std::{net::SocketAddr, sync::LazyLock};
use tokio::net::TcpListener;
use zeekagent_storage::{Error, Result};

// https://fetch.spec.whatwg.org/#port-blocking
// The HTTP snapshot host and the Rust service publish URLs to Fetch clients.
static BLOCKED: LazyLock<Vec<u16>> = LazyLock::new(|| {
    serde_json::from_str(include_str!(
        "../../../../contracts/api/fetch-blocked-ports.json"
    ))
    .expect("embedded Fetch port list")
});

pub(super) async fn bind(address: SocketAddr) -> Result<(TcpListener, SocketAddr)> {
    select(address, async |requested| {
        let listener = TcpListener::bind(requested)
            .await
            .map_err(|_| Error::unavailable())?;
        let bound = listener.local_addr().map_err(|_| Error::unavailable())?;
        Ok((listener, bound))
    })
    .await
}

async fn select<T>(
    address: SocketAddr,
    mut open: impl AsyncFnMut(SocketAddr) -> Result<(T, SocketAddr)>,
) -> Result<(T, SocketAddr)> {
    if address.port() != 0 {
        return open(address).await;
    }
    // Keep rejected sockets bound until another OS allocation succeeds.
    // They never accept requests. A bind error still fails immediately.
    let mut rejected = Vec::new();
    for _ in 0..8 {
        let (listener, assigned) = open(address).await?;
        if !BLOCKED.contains(&assigned.port()) {
            return Ok((listener, assigned));
        }
        rejected.push(listener);
    }
    Err(Error::unavailable())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn an_ephemeral_http_listener_skips_fetch_blocked_ports_before_publication() {
        let internal: SocketAddr = "127.0.0.1:0".parse().unwrap();
        let mut ports = [10080, 6000, 6667, 5061, 12094].into_iter();
        let (bound, endpoint) = select(internal, async |mut requested| {
            assert_eq!(requested, internal);
            let port = ports.next().unwrap();
            requested.set_port(port);
            Ok((port, requested))
        })
        .await
        .unwrap();
        assert_eq!(bound, 12094);
        assert_eq!(endpoint, "127.0.0.1:12094".parse::<SocketAddr>().unwrap());
    }

    #[tokio::test]
    async fn unavailable_dynamic_ports_do_not_trigger_a_fixed_port_fallback() {
        let internal: SocketAddr = "[::1]:0".parse().unwrap();
        let mut attempts = 0;
        let result = select(internal, async |mut requested| {
            attempts += 1;
            assert!(attempts <= 16);
            assert_eq!(requested, internal);
            requested.set_port(4190);
            Ok(((), requested))
        })
        .await;
        assert!(result.is_err());
    }

    #[tokio::test]
    async fn an_explicit_listener_is_never_moved_to_another_port() {
        let explicit: SocketAddr = "127.0.0.1:6000".parse().unwrap();
        let mut attempts = 0;
        let (_, endpoint) = select(explicit, async |requested| {
            attempts += 1;
            Ok(((), requested))
        })
        .await
        .unwrap();
        assert_eq!(attempts, 1);
        assert_eq!(endpoint, explicit);
    }
}
