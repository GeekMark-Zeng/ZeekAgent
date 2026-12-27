//! CLI-only image preparation. A service task has no route to this opt-in operation.
//! Only the pinned local engine may handle a pull, without credentials or redirection.
use super::{Engine, Error, Result, Settings, hex_id};
use serde_json::{Value, json};

#[cfg(test)]
mod tests;

pub struct ImageSelection<'a> {
    pub reference: &'a str,
    pub endpoint: Option<&'a str>,
    pub pull: bool,
    pub command: bool,
    pub routed: bool,
}

enum Reference<'a> {
    LocalId,
    Repository {
        name: &'a str,
        selector: Option<&'a str>,
    },
}

fn pinned(text: &str) -> bool {
    text.strip_prefix("sha256:").is_some_and(hex_id)
}

fn validate_endpoint(endpoint: Option<&str>) -> Result<&'static str> {
    let local = Settings::local_endpoint();
    if endpoint.is_some_and(|value| value != local) {
        return Err(Error::Definition);
    }
    Ok(local)
}

fn valid_component(label: &str) -> bool {
    let boundary = |byte: u8| byte.is_ascii_lowercase() || byte.is_ascii_digit();
    let bytes = label.as_bytes();
    bytes.first().is_some_and(|&b| boundary(b))
        && bytes.last().is_some_and(|&b| boundary(b))
        && bytes
            .iter()
            .all(|&b| boundary(b) || matches!(b, b'.' | b'_' | b'-'))
        && !label.contains("..")
}

// A repository, an optional local registry port, and at most one tag or digest.
// Reject query syntax, path traversal, credentials, empty tags and imported URLs.
fn parse(reference: &str) -> Result<Reference<'_>> {
    if reference.is_empty() || reference.len() > 512 || !reference.is_ascii() {
        return Err(Error::Definition);
    }
    if reference.starts_with("sha256:") {
        return pinned(reference)
            .then_some(Reference::LocalId)
            .ok_or(Error::Definition);
    }
    let (name, selector) = if let Some((name, digest)) = reference.split_once('@') {
        if !pinned(digest) {
            return Err(Error::Definition);
        }
        (name, Some(digest))
    } else if let Some((name, tag)) = reference
        .rsplit_once(':')
        .filter(|(_, tag)| !tag.contains('/'))
    {
        if tag.is_empty()
            || tag.len() > 128
            || tag.starts_with(['.', '-'])
            || !tag
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_'))
        {
            return Err(Error::Definition);
        }
        (name, Some(tag))
    } else {
        (reference, None)
    };
    if name.len() > 255 {
        return Err(Error::Definition);
    }
    for (i, component) in name.split('/').enumerate() {
        let label = if let Some((registry, port)) = component.split_once(':') {
            if i != 0
                || !name.contains('/')
                || !port.bytes().all(|b| b.is_ascii_digit())
                || !port.parse::<u16>().is_ok_and(|value| value > 0)
            {
                return Err(Error::Definition);
            }
            registry
        } else {
            component
        };
        if !valid_component(label) {
            return Err(Error::Definition);
        }
    }
    Ok(Reference::Repository { name, selector })
}

// Engine may acknowledge the request with HTTP 200 and then emit a stream error.
// A mutable tag is usable only when the reported manifest agrees with inspection.
fn manifest_digest(data: &[u8]) -> Result<String> {
    let mut found = None;
    for line in std::str::from_utf8(data)
        .map_err(|_| Error::Protocol)?
        .lines()
    {
        let row = zeekagent_domain::strict_json(line).map_err(|_| Error::Protocol)?;
        if !row.is_object() || row.get("error").is_some() || row.get("errorDetail").is_some() {
            return Err(Error::Protocol);
        }
        if let Some(hash) = row["status"]
            .as_str()
            .and_then(|s| s.strip_prefix("Digest: "))
        {
            if !pinned(hash) || found.is_some() {
                return Err(Error::Protocol);
            }
            found = Some(hash.to_owned());
        }
    }
    found.ok_or(Error::Protocol)
}

impl Engine {
    /// Read-only engine status. No model, Studio profile or container is opened.
    pub async fn sandbox_status(&self, endpoint: Option<&str>) -> Result<Value> {
        let local = validate_endpoint(endpoint)?;
        self.require_linux().await?;
        Ok(json!({"status":"available", "endpoint":local, "os":"linux", "image_downloaded":false}))
    }

    /// Return a settings fragment, never write user settings or start a container.
    pub async fn prepare_image(&self, choice: &ImageSelection<'_>) -> Result<Value> {
        let local = validate_endpoint(choice.endpoint)?;
        let reference = parse(choice.reference)?;
        let pull = match reference {
            Reference::Repository {
                name,
                selector: Some(selector),
            } => Some((name, selector)),
            _ if choice.pull => return Err(Error::Definition),
            _ => None,
        };
        self.require_linux().await?;
        let expected = match pull {
            Some((name, selector)) if choice.pull => {
                let digest = manifest_digest(&self.pull_progress(name, selector).await?)?;
                if pinned(selector) && selector != digest {
                    return Err(Error::Authority);
                }
                Some(digest)
            }
            Some((_, selector)) if pinned(selector) => Some(selector.to_owned()),
            _ => None,
        };
        let path = format!("/images/{}/json", choice.reference);
        let image = self.request("GET", &path, None, 200).await?;
        let id = image["Id"]
            .as_str()
            .filter(|value| pinned(value))
            .ok_or(Error::Unsupported)?;
        if matches!(reference, Reference::LocalId) && id != choice.reference {
            return Err(Error::Authority);
        }
        if let Some(hash) = expected {
            let matched = image["RepoDigests"].as_array().is_some_and(|rows| {
                rows.iter().any(|entry| {
                    entry
                        .as_str()
                        .and_then(|s| s.rsplit_once('@'))
                        .is_some_and(|(_, digest)| digest == hash)
                })
            });
            if !matched {
                return Err(Error::Authority);
            }
        }
        Self::check_image(&image, id, choice.command, choice.routed)?;
        let settings = json!({"enabled":true, "image":id, "endpoint":local});
        Settings::parse(&settings)?;
        Ok(json!({"image_id":id, "settings":{"sandbox":settings}, "pull_requested": choice.pull}))
    }
}
