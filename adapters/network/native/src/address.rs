use super::*;
use std::net::{IpAddr, Ipv4Addr, SocketAddr};
use url::Host;

fn spelling(value: &str) -> Result<()> {
    if value.is_empty()
        || value.len() > 8192
        || value.contains('\\')
        || value.chars().any(|c| c.is_whitespace() || c.is_control())
    {
        return Err(Error::Target);
    }
    if let Some((_, suffix)) = value.split_once("://") {
        let host = suffix.split(['/', '?', '#']).next().unwrap_or_default();
        if host.is_empty() || host.contains(['%', '@']) {
            return Err(Error::Target);
        }
    }
    Ok(())
}

/// Preserve the original DNS name for TLS and Host. Fragments never reach a server.
pub fn normalize(value: &str) -> Result<Url> {
    spelling(value)?;
    if !value.contains("://") {
        return Err(Error::Target);
    }
    let mut target = Url::parse(value).map_err(|_| Error::Target)?;
    if !matches!(target.scheme(), "http" | "https")
        || target.host().is_none()
        || !target.username().is_empty()
        || target.password().is_some()
        || target.port_or_known_default().is_none_or(|n| n == 0)
    {
        return Err(Error::Target);
    }
    target.set_fragment(None);
    if target.as_str().len() > 8192 {
        return Err(Error::Target);
    }
    Ok(target)
}

pub(super) fn redirect(base: &Url, location: &str) -> Result<Url> {
    spelling(location)?;
    if let Some(host) = location.strip_prefix("//")
        && host
            .split(['/', '?', '#'])
            .next()
            .is_none_or(|v| v.is_empty() || v.contains(['@', '%']))
    {
        return Err(Error::Target);
    }
    if location
        .split(['/', '?', '#'])
        .next()
        .is_some_and(|v| v.contains(':'))
    {
        return normalize(location);
    }
    let target = base.join(location).map_err(|_| Error::Target)?;
    normalize(target.as_str())
}

fn allowed4(addr: Ipv4Addr, private: bool) -> bool {
    if addr.is_multicast() || addr.is_link_local() || addr.is_unspecified() || addr.is_broadcast() {
        return false;
    }
    let octets = addr.octets();
    if octets[0] == 0 || octets[0] >= 240 {
        return false;
    }
    if private && (addr.is_private() || addr.is_loopback()) {
        return true;
    }
    !addr.is_loopback()
        && !addr.is_private()
        && !addr.is_documentation()
        && !matches!(
            octets,
            [100, 64..=127, _, _] | [192, 0, 0, _] | [192, 88, 99, _] | [198, 18 | 19, _, _]
        )
}

pub(super) fn allowed(ip: IpAddr, private: bool) -> bool {
    match ip {
        IpAddr::V4(v) => allowed4(v, private),
        IpAddr::V6(v) => {
            if v.is_unspecified() || v.is_multicast() || v.is_unicast_link_local() {
                return false;
            }
            if let Some(mapped) = v.to_ipv4_mapped() {
                return allowed4(mapped, private);
            }
            if v.is_loopback() || v.is_unique_local() {
                return private;
            }
            let words = v.segments();
            // Never route an embedded non-public IPv4 address through an IPv6 relay.
            if words[..6] == [0x64, 0xff9b, 0, 0, 0, 0] {
                let tail = v.octets();
                return allowed4(Ipv4Addr::new(tail[12], tail[13], tail[14], tail[15]), false);
            }
            // Globally routed unicast only. Exclude protocol assignments,
            // transition networks, 6to4, site-local and documentation ranges.
            words[0] & 0xe000 == 0x2000
                && !matches!(
                    words,
                    [0x2001, 0..=0x1ff | 0x0db8, ..] | [0x2002, ..] | [0x3fff, 0..=0x0fff, ..]
                )
        }
    }
}

pub(super) async fn resolve(target: &Url, private: bool) -> Result<Vec<SocketAddr>> {
    let port = target.port_or_known_default().ok_or(Error::Target)?;
    let mut addresses = Vec::new();
    match target.host().ok_or(Error::Target)? {
        Host::Ipv4(v) => addresses.push(SocketAddr::new(v.into(), port)),
        Host::Ipv6(v) => addresses.push(SocketAddr::new(v.into(), port)),
        Host::Domain(name) => {
            let addresses_iter = tokio::net::lookup_host((name, port))
                .await
                .map_err(|_| Error::Unavailable)?;
            for addr in addresses_iter.take(64) {
                if !addresses.contains(&addr) {
                    addresses.push(addr)
                }
            }
        }
    }
    if addresses.is_empty() {
        return Err(Error::Unavailable);
    }
    if addresses
        .iter()
        .any(|s| s.port() != port || !allowed(s.ip(), private))
    {
        return Err(Error::Denied);
    }
    addresses.truncate(8);
    Ok(addresses)
}
