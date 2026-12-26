//! Operator-owned routes for model providers only. Never fetch a PAC script,
//! resolve a host, or consult workspace, certificate or credential settings.
use std::{collections::BTreeMap, ffi::OsString, net::IpAddr};
use url::{Host, Url};
use zeekagent_system_proxy::{ManualProxy, Unavailable};

#[derive(Clone, Copy, Debug, Eq, PartialEq, thiserror::Error)]
#[error("The configured provider proxy is unavailable or invalid.")]
pub struct InvalidProxy;

pub fn proxy_for(target: &Url) -> Result<Option<Url>, InvalidProxy> {
    route(
        target,
        |key| std::env::var_os(key),
        zeekagent_system_proxy::current_user,
    )
}

fn route(
    target: &Url,
    env: impl Fn(&str) -> Option<OsString>,
    system: impl FnOnce() -> Result<Option<ManualProxy>, Unavailable>,
) -> Result<Option<Url>, InvalidProxy> {
    let local = match target.host().ok_or(InvalidProxy)? {
        Host::Domain(name) => {
            let name = name.trim_end_matches('.');
            name == "localhost" || name.ends_with(".localhost")
        }
        Host::Ipv4(ip) => ip.is_loopback(),
        Host::Ipv6(ip) => {
            ip.is_loopback() || ip.to_ipv4_mapped().is_some_and(|ip| ip.is_loopback())
        }
    };
    if local {
        return Ok(None);
    }
    if !matches!(target.scheme(), "http" | "https") || target.port() == Some(0) {
        return Err(InvalidProxy);
    }

    // CGI promotes a request header to HTTP_PROXY. Windows cannot distinguish
    // upper and lower case here, so neither spelling is trusted under CGI.
    let cgi = env("REQUEST_METHOD").is_some();
    let read = |lower: &str, upper: &str| {
        let raw = if cgi && upper == "HTTP_PROXY" {
            if cfg!(windows) { None } else { env(lower) }
        } else {
            env(lower).or_else(|| env(upper))
        };
        raw.filter(|value| !value.is_empty())
    };
    let http = read("http_proxy", "HTTP_PROXY");
    let https = read("https_proxy", "HTTPS_PROXY");
    let all = read("all_proxy", "ALL_PROXY");
    let excluded = read("no_proxy", "NO_PROXY");
    let scheme = target.scheme();
    let (proxy, bypass, windows) =
        if http.is_some() || https.is_some() || all.is_some() || excluded.is_some() {
            let (selected, other) = if scheme == "https" {
                (https, http)
            } else {
                (http, https)
            };
            let parse = |value: OsString| endpoint(value.to_str().ok_or(InvalidProxy)?);
            let proxy = selected.or(all).map(parse).transpose()?;
            // An unrelated protocol cannot replace this route, but malformed
            // settings must never turn off system routing and select direct.
            if proxy.is_none()
                && let Some(value) = other
            {
                parse(value)?;
            }
            let bypass = excluded
                .unwrap_or_default()
                .into_string()
                .map_err(|_| InvalidProxy)?;
            (proxy, bypass, false)
        } else {
            let Some(settings) = system().map_err(|_| InvalidProxy)? else {
                return Ok(None);
            };
            (
                manual_route(&settings.server, scheme)?,
                settings.bypass,
                true,
            )
        };
    if bypasses(target, &bypass, windows)? {
        return Ok(None);
    }
    Ok(proxy)
}

fn manual_route(server: &str, scheme: &str) -> Result<Option<Url>, InvalidProxy> {
    if !server.contains('=') {
        return endpoint(server).map(Some);
    }
    let mut routes = BTreeMap::new();
    for pair in server.strip_suffix(';').unwrap_or(server).split(';') {
        let (key, value) = pair.trim().split_once('=').ok_or(InvalidProxy)?;
        let key = key.to_ascii_lowercase();
        if !matches!(key.as_str(), "http" | "https" | "ftp") || routes.insert(key, value).is_some()
        {
            return Err(InvalidProxy);
        }
    }
    if let Some(value) = routes.get(scheme) {
        return endpoint(value).map(Some);
    }
    for value in routes.values() {
        endpoint(value)?;
    }
    Ok(None)
}

fn endpoint(value: &str) -> Result<Url, InvalidProxy> {
    // Reject even empty userinfo, queries, fragments and paths that would
    // disappear during URL normalization, such as /private/.. .
    let authority = value.split_once("://").map_or(value, |(_, rest)| rest);
    let authority = authority.strip_suffix('/').unwrap_or(authority);
    if value.len() > 8192
        || authority.is_empty()
        || authority.ends_with(':')
        || authority.contains(['/', '?', '#', '@', '%', ';', ',', '='])
    {
        return Err(InvalidProxy);
    }
    let proxy = if value.contains("://") {
        crate::normalize(value)
    } else {
        crate::normalize(&format!("http://{value}"))
    }
    .map_err(|_| InvalidProxy)?;
    if let Some(Host::Domain(name)) = proxy.host() {
        let name = name.strip_suffix('.').unwrap_or(name);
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
            return Err(InvalidProxy);
        }
    }
    Ok(proxy)
}

fn bypasses(target: &Url, list: &str, windows: bool) -> Result<bool, InvalidProxy> {
    let host = target.host_str().ok_or(InvalidProxy)?.trim_end_matches('.');
    let separator = if windows { ';' } else { ',' };
    let mut bypass = false;
    for item in list
        .split(separator)
        .map(str::trim)
        .filter(|p| !p.is_empty())
    {
        let rule = item.to_ascii_lowercase();
        if !windows && rule.contains('/') {
            // CIDR exceptions apply only to IP literals. A DNS lookup here
            // would disclose a host before the route is approved.
            let network = rule.parse::<ipnet::IpNet>().map_err(|_| InvalidProxy)?;
            bypass |= match target.host() {
                Some(Host::Ipv4(ip)) => network.contains(&IpAddr::V4(ip)),
                Some(Host::Ipv6(ip)) => network.contains(&IpAddr::V6(ip)),
                _ => false,
            };
            continue;
        }
        if rule == "<local>" {
            bypass |= target.domain().is_some() && !host.contains('.');
            continue;
        }
        if rule.contains(['/', '?', '#', '@', '%', '\\', ';', ',', '='])
            || rule.chars().any(|c| c.is_whitespace() || c.is_control())
        {
            return Err(InvalidProxy);
        }
        let mut name = rule.as_str();
        if !name.ends_with(']')
            && name.parse::<IpAddr>().is_err()
            && let Some((pattern, port)) = name.rsplit_once(':')
        {
            let port = port
                .parse::<u16>()
                .ok()
                .filter(|n| *n > 0)
                .ok_or(InvalidProxy)?;
            if target.port_or_known_default() != Some(port) {
                continue;
            }
            name = pattern;
        }
        let name = name.strip_suffix('.').unwrap_or(name);
        if name.is_empty() {
            return Err(InvalidProxy);
        }
        if name.contains('*') {
            bypass |= wildcard(host, name);
        } else if name.contains(':') {
            let ip = name
                .strip_prefix('[')
                .and_then(|n| n.strip_suffix(']'))
                .unwrap_or(name);
            bypass |= target.host() == Some(Host::Ipv6(ip.parse().map_err(|_| InvalidProxy)?));
        } else {
            let suffix = name.strip_prefix('.').unwrap_or(name);
            bypass |= host == suffix
                || ((!windows || name.starts_with('.'))
                    && target.domain().is_some()
                    && host
                        .strip_suffix(suffix)
                        .is_some_and(|prefix| prefix.ends_with('.')));
        }
    }
    Ok(bypass)
}

fn wildcard(host: &str, rule: &str) -> bool {
    let mut parts = rule.split('*');
    let Some(rest) = host.strip_prefix(parts.next().unwrap_or_default()) else {
        return false;
    };
    let Some(mut rest) = rest.strip_suffix(parts.next_back().unwrap_or_default()) else {
        return false;
    };
    for part in parts {
        let Some((_, tail)) = rest.split_once(part) else {
            return false;
        };
        rest = tail;
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    const PROVIDER: &str = "https://model.example.invalid/v1";

    fn environment(target: &str, pairs: &[(&str, &str)]) -> Result<Option<Url>, InvalidProxy> {
        route(
            &Url::parse(target).unwrap(),
            |name| {
                pairs
                    .iter()
                    .find(|(key, _)| name == *key)
                    .map(|(_, value)| value.into())
            },
            || panic!("an explicit route must not inspect system settings"),
        )
    }

    fn manual(target: &str, server: &str, bypass: &str) -> Result<Option<Url>, InvalidProxy> {
        route(
            &Url::parse(target).unwrap(),
            |_| None,
            || {
                Ok(Some(ManualProxy {
                    server: server.into(),
                    bypass: bypass.into(),
                }))
            },
        )
    }

    #[test]
    fn local_targets_never_consult_either_source() {
        for target in [
            "http://localhost",
            "https://hooks.LOCALHOST.:123",
            "http://127.42.8.3",
            "http://[::1]",
            "https://[::ffff:127.0.0.2]",
            "http://127.1",
        ] {
            let result = route(&Url::parse(target).unwrap(), |_| panic!(), || panic!());
            assert_eq!(result, Ok(None), "{target}");
        }
    }

    #[test]
    fn lowercase_and_target_scheme_precede_the_catch_all() {
        let env = [
            ("HTTPS_PROXY", "uppercase.invalid:443"),
            ("https_proxy", "https://proxy.invalid:8181"),
            ("ALL_PROXY", "backup.invalid:9000"),
        ];
        assert_eq!(
            environment(PROVIDER, &env).unwrap().unwrap().as_str(),
            "https://proxy.invalid:8181/"
        );
        assert_eq!(
            environment("http://api.invalid", &env)
                .unwrap()
                .unwrap()
                .as_str(),
            "http://backup.invalid:9000/"
        );
        assert_eq!(
            environment(PROVIDER, &[("HTTP_PROXY", "proxy.invalid")]),
            Ok(None)
        );
    }

    #[test]
    fn cgi_cannot_supply_an_http_route_through_a_request_header() {
        let env = [
            ("REQUEST_METHOD", "GET"),
            ("HTTP_PROXY", "header.invalid"),
            ("all_proxy", "operator.invalid"),
        ];
        assert_eq!(
            environment("http://model.invalid", &env)
                .unwrap()
                .unwrap()
                .host_str(),
            Some("operator.invalid")
        );
    }

    #[test]
    fn exclusions_respect_dns_boundaries_and_effective_ports() {
        let env = [
            ("all_proxy", "proxy.invalid"),
            (
                "no_proxy",
                ".example.invalid:443,api.test,*.local.test,[2001:db8::1]:8443",
            ),
        ];
        for target in [
            PROVIDER,
            "https://example.invalid",
            "http://sub.api.test",
            "https://a.local.test",
            "https://[2001:db8::1]:8443",
        ] {
            assert_eq!(environment(target, &env), Ok(None), "{target}");
        }
        for target in [
            "https://otherexample.invalid",
            "http://model.example.invalid",
            "https://api.test.other",
            "https://[2001:db8::1]",
        ] {
            assert!(environment(target, &env).unwrap().is_some(), "{target}");
        }
        assert_eq!(
            environment(
                PROVIDER,
                &[("NO_PROXY", "*"), ("HTTPS_PROXY", "proxy.invalid")]
            ),
            Ok(None)
        );
    }

    #[test]
    fn bypass_networks_match_only_numeric_hosts_in_their_address_family() {
        let env = [
            ("ALL_PROXY", "edge.invalid"),
            ("NO_PROXY", "192.0.2.0/25,2001:db8::/33"),
        ];
        for target in [
            "https://192.0.2.0",
            "http://192.0.2.127:8443",
            "https://[2001:db8:7fff:ffff::1]",
        ] {
            assert_eq!(environment(target, &env), Ok(None), "{target}");
        }
        for target in [
            "https://192.0.2.128",
            "http://[2001:db8:8000::]",
            "https://192.0.2.1.other.invalid",
        ] {
            assert!(environment(target, &env).unwrap().is_some(), "{target}");
        }
    }

    #[test]
    fn invalid_network_exceptions_never_select_a_direct_route() {
        for item in [
            "192.0.2.0/33",
            "2001:db8::/129",
            "proxy.invalid/32",
            "*/0",
            "http://proxy.invalid",
        ] {
            let rules = format!("*,{item}");
            let env = [("ALL_PROXY", "edge.invalid"), ("NO_PROXY", rules.as_str())];
            assert_eq!(environment(PROVIDER, &env), Err(InvalidProxy));
        }
    }

    #[test]
    fn system_mapping_uses_an_http_transport_unless_the_route_names_https() {
        let rules = "http=one.invalid:80;https=two.invalid:8080";
        assert_eq!(
            manual(PROVIDER, rules, "").unwrap().unwrap().as_str(),
            "http://two.invalid:8080/"
        );
        assert_eq!(
            manual("http://api.invalid", rules, "")
                .unwrap()
                .unwrap()
                .as_str(),
            "http://one.invalid/"
        );
        assert_eq!(
            manual(PROVIDER, "https://[::1]:8443/", "")
                .unwrap()
                .unwrap()
                .as_str(),
            "https://[::1]:8443/"
        );
    }

    #[test]
    fn system_bypass_matches_local_names_globs_and_ports_without_dns() {
        let patterns = "<local>;*.internal.invalid;edge-*.test:8080";
        for target in [
            "https://printer",
            "http://api.internal.invalid",
            "https://EDGE-01.test:8080",
        ] {
            assert_eq!(manual(target, "proxy.invalid", patterns), Ok(None));
        }
        for target in [
            "https://[2001:db8::2]",
            "https://edge-01.test:8081",
            "https://api.internal.invalid.example",
        ] {
            assert!(manual(target, "proxy.invalid", patterns).unwrap().is_some());
        }
    }

    #[test]
    fn absent_and_unreadable_system_settings_have_distinct_results() {
        let url = Url::parse(PROVIDER).unwrap();
        assert_eq!(route(&url, |_| None, || Ok(None)), Ok(None));
        assert_eq!(
            route(&url, |_| None, || Err(Unavailable)),
            Err(InvalidProxy)
        );
    }

    #[test]
    fn independent_protocols_do_not_override_a_valid_matching_route() {
        let proxy = Some(Url::parse("http://proxy.invalid").unwrap());
        assert_eq!(
            environment(
                PROVIDER,
                &[("HTTP_PROXY", "bad/path"), ("HTTPS_PROXY", "proxy.invalid")]
            ),
            Ok(proxy.clone())
        );
        assert_eq!(
            manual(PROVIDER, "http=bad/path;https=proxy.invalid", ""),
            Ok(proxy)
        );
    }

    #[test]
    fn invalid_configuration_never_falls_back_to_a_direct_connection() {
        for env in [
            &[("http_proxy", "http://alias@proxy.invalid")][..],
            &[("HTTPS_PROXY", "proxy.invalid/path"), ("NO_PROXY", "*")],
            &[
                ("ALL_PROXY", "proxy.invalid"),
                ("no_proxy", "*,example.invalid:bad"),
            ],
        ] {
            assert_eq!(environment(PROVIDER, env), Err(InvalidProxy));
        }
        assert_eq!(manual(PROVIDER, "http=bad/path", "*"), Err(InvalidProxy));
    }

    #[test]
    fn proxy_authority_is_checked_before_url_normalization_or_any_fallback() {
        for value in [
            "http://operator:secret@proxy.invalid",
            "http://@proxy.invalid",
            "http://operator%40proxy.invalid",
            "http://proxy.invalid:0",
            "http://proxy.invalid:",
            "http://proxy.invalid:65536",
            "http://",
            "socks5://proxy.invalid",
            "http:///proxy.invalid",
            "http://proxy.invalid/path/..",
            "http://proxy.invalid//",
            "http://proxy.invalid?",
            "http://proxy.invalid#",
            "proxy.invalid\\private",
            "proxy.invalid\n",
            "proxy.invalid:8080/path",
            "bad..host",
        ] {
            let outcome = environment(
                PROVIDER,
                &[("HTTPS_PROXY", value), ("all_proxy", "backup.invalid")],
            );
            assert_eq!(outcome, Err(InvalidProxy));
            assert!(!format!("{outcome:?}").contains("secret"));
        }
        for server in [
            "https=",
            "https=bad/path;http=other.invalid",
            "http=a;http=b",
            "http=one;bad",
        ] {
            assert_eq!(manual(PROVIDER, server, ""), Err(InvalidProxy));
        }
    }
}
