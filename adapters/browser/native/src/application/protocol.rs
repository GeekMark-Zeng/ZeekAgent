//! Parse the paired host envelope before it reaches the project runtime.
//! Project response bytes cannot set host headers or redirect off-mount.
use super::{Error, Result};
use base64::{Engine, engine::general_purpose::STANDARD};
use percent_encoding::percent_decode_str;
use serde::Deserialize;
use serde_json::{Value, json};
use url::{Position, Url};

const BODY_LIMIT: usize = 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request {
    pub id: String,
    pub method: String,
    pub path: String,
    pub port: u16,
    pub content_type: String,
    body: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Reply {
    pub sequence: u64,
    pub status: u16,
    pub content_type: String,
    body: String,
    pub location: String,
}

fn media(text: &str) -> bool {
    text.len() <= 256 && text.bytes().all(|b| (32..127).contains(&b))
}

fn body(text: &str) -> Result<Vec<u8>> {
    let raw = STANDARD.decode(text).map_err(|_| Error::Invalid)?;
    if raw.len() > BODY_LIMIT || STANDARD.encode(&raw) != text {
        return Err(Error::Invalid);
    }
    Ok(raw)
}

fn mounted(url: &Url, port: u16, mount: &str) -> bool {
    let path = url.path();
    if url.scheme() != "http"
        || url.host_str() != Some("127.0.0.1")
        || url.port_or_known_default() != Some(port)
        || !url.username().is_empty()
        || url.password().is_some()
        || url.fragment().is_some()
        || !(path == mount
            || path
                .strip_prefix(mount)
                .is_some_and(|tail| tail.starts_with('/')))
    {
        return false;
    }
    // WSGI exposes decoded path segments. Never admit encoded separators,
    // alternate parent references or control characters.
    path.split('/').all(|s| {
        let decoded = percent_decode_str(s).collect::<Vec<_>>();
        !matches!(decoded.as_slice(), b"." | b"..")
            && decoded
                .iter()
                .all(|&b| !b.is_ascii_control() && !matches!(b, b'/' | b'\\'))
    })
}

impl Request {
    pub fn parse(value: Value, mount: &str) -> Result<(Self, Vec<u8>)> {
        let item: Self = serde_json::from_value(value).map_err(|_| Error::Invalid)?;
        let key = uuid::Uuid::parse_str(&item.id).map_err(|_| Error::Invalid)?;
        if key.to_string() != item.id
            || item.port == 0
            || item.path.len() > 4096
            || !item.path.starts_with('/')
            || item.path.starts_with("//")
            || !media(&item.content_type)
            || !matches!(
                item.method.as_str(),
                "GET" | "HEAD" | "POST" | "PUT" | "PATCH" | "DELETE"
            )
        {
            return Err(Error::Invalid);
        }
        let url = item.url()?;
        if !mounted(&url, item.port, mount) || url[Position::BeforePath..] != item.path {
            return Err(Error::Denied);
        }
        let payload = body(&item.body)?;
        Ok((item, payload))
    }

    fn url(&self) -> Result<Url> {
        Url::parse(&format!("http://127.0.0.1:{}{}", self.port, self.path))
            .map_err(|_| Error::Invalid)
    }

    pub fn encode(&self, n: u64) -> Result<Vec<u8>> {
        serde_json::to_vec(
            &json!({"sequence":n,"method":self.method,"path":self.path,"port":self.port,
            "content_type":self.content_type,"body":self.body}),
        )
        .map_err(|_| Error::Invalid)
    }
}

impl Reply {
    pub fn parse(data: &[u8], req: &Request, n: u64, mount: &str) -> Result<(Self, Vec<u8>)> {
        let mut item: Self = serde_json::from_slice(data).map_err(|_| Error::Unknown)?;
        if !(200..=599).contains(&item.status) || item.sequence != n || !media(&item.content_type) {
            return Err(Error::Unknown);
        }
        let payload = body(&item.body).map_err(|_| Error::Unknown)?;
        if !item.location.is_empty() {
            let text = &item.location;
            let mut target = if text.len() <= 4096
                && !text.contains('\\')
                && text.bytes().all(|b| (33..127).contains(&b))
            {
                req.url()?
                    .join(text)
                    .ok()
                    .filter(|url| mounted(url, req.port, mount))
            } else {
                None
            };
            // Only local validated path + query may become an HTTP header.
            // An invalid Location must not count as an implied resource.
            item.location = target
                .take()
                .map(|u| u[Position::BeforePath..].to_owned())
                .ok_or(Error::Unknown)?;
        }
        Ok((item, payload))
    }
    pub fn public(&self) -> Value {
        let mut value =
            json!({"status":self.status,"content_type":self.content_type,"body":self.body});
        if !self.location.is_empty() {
            value["location"] = json!(self.location);
        }
        value
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn request(path: &str) -> Value {
        json!({"id":"80600029-c090-45ca-945a-2f15c17ccdf1","method":"POST","port":9123,
           "path":path,"content_type":"application/json","body":"e30="})
    }
    fn reply(location: &str) -> String {
        json!({"sequence":2,"status":201,"content_type":"application/json","body":"e30=","location":location}).to_string()
    }
    #[test]
    fn route_and_decoded_mount_must_both_be_owned() {
        for path in [
            "/api%2fkey",
            "/api/../escape",
            "/api2",
            "/api/%2F..",
            "/api/%5c",
            "/api/%00",
            "//host/api",
            "#/api",
        ] {
            assert!(Request::parse(request(path), "/api").is_err(), "{path}");
        }
        assert!(Request::parse(request("/api/orders?ref=1"), "/api").is_ok());
    }

    #[test]
    fn a_redirect_cannot_select_another_port_or_mount() {
        let (item, _) = Request::parse(request("/api/orders"), "/api").unwrap();
        for target in [
            "http://127.0.0.1:9124/api/7",
            "/private/7",
            "https://127.0.0.1:9123/api/7",
            "//example.invalid/api/7",
            "/api/7\r\nLocation: /",
            "http://e@127.0.0.1:9123/api/7",
            "/api/%2e%2e/root",
        ] {
            assert!(
                Reply::parse(reply(target).as_bytes(), &item, 2, "/api").is_err(),
                "{target}"
            );
        }
        let (result, _) = Reply::parse(
            reply("http://127.0.0.1:9123/api/items/7").as_bytes(),
            &item,
            2,
            "/api",
        )
        .unwrap();
        assert_eq!(result.location, "/api/items/7");
    }

    #[test]
    fn a_delayed_response_cannot_answer_another_request() {
        let (item, _) = Request::parse(request("/api/orders"), "/api").unwrap();
        assert!(Reply::parse(reply("/api/7").as_bytes(), &item, 3, "/api").is_err());
    }
}
