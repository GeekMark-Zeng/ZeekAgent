use fernet::Fernet;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use time::{OffsetDateTime, format_description::well_known::Rfc3339};
use zeroize::{Zeroize, Zeroizing};

use crate::{Error, Result};

#[derive(Debug, Clone, Copy, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    ProviderApiKey,
    McpToken,
    McpOauth,
    SearchApiKey,
    GithubToken,
}

#[derive(Clone, Copy, Debug)]
pub struct Identity<'a> {
    pub credential_id: &'a str,
    pub workspace_id: Option<&'a str>,
    pub kind: Kind,
}

impl Identity<'_> {
    fn scope(&self) -> Result<&'static str> {
        if self.credential_id.is_empty() || self.workspace_id == Some("") {
            return Err(Error::Invalid);
        }
        Ok(if self.workspace_id.is_some() {
            "workspace"
        } else {
            "user"
        })
    }
}

/// No Debug, Clone, Display or Serialize implementation for plaintext.
pub struct Secret(Value);

fn clear(value: &mut Value) {
    match value {
        Value::String(text) => text.zeroize(),
        Value::Object(fields) => fields.values_mut().for_each(clear),
        Value::Array(values) => values.iter_mut().for_each(clear),
        _ => (),
    }
}

impl Drop for Secret {
    fn drop(&mut self) {
        clear(&mut self.0);
    }
}

fn nonempty(value: &Value) -> bool {
    value.as_str().is_some_and(|text| !text.is_empty())
}

impl Secret {
    pub fn new(value: Value) -> Result<Self> {
        let mut secret = Self(value);
        if nonempty(&secret.0) {
            return Ok(secret);
        }
        let fields = secret.0.as_object_mut().ok_or(Error::Invalid)?;
        if fields.keys().any(|name| {
            !matches!(
                name.as_str(),
                "access_token" | "refresh_token" | "scopes" | "expires_at"
            )
        }) || !fields.get("access_token").is_some_and(nonempty)
            || fields
                .get("refresh_token")
                .is_some_and(|token| !nonempty(token))
            || fields.get("scopes").is_some_and(|items| {
                !items
                    .as_array()
                    .is_some_and(|items| items.iter().all(Value::is_string))
            })
            || fields.get("expires_at").is_some_and(|time| {
                !time
                    .as_str()
                    .is_some_and(|timestamp| OffsetDateTime::parse(timestamp, &Rfc3339).is_ok())
            })
        {
            return Err(Error::Invalid);
        }
        fields
            .entry("scopes")
            .or_insert_with(|| Value::Array(vec![]));
        Ok(secret)
    }

    pub fn expose(&self) -> &Value {
        &self.0
    }

    pub fn into_token(mut self) -> Result<Zeroizing<String>> {
        if !self.0.is_string() {
            return Err(Error::Unavailable);
        }
        let Value::String(token) = self.0.take() else {
            unreachable!()
        };
        Ok(Zeroizing::new(token))
    }
}

#[derive(Serialize)]
struct Envelope<'a> {
    schema_version: u8,
    credential_id: &'a str,
    scope: &'a str,
    workspace_id: Option<&'a str>,
    kind: Kind,
    secret: &'a Value,
}

/// Version-one Fernet envelopes are readable by the historical service.
pub struct Master(Fernet);

impl Master {
    pub fn from_encoded(key: &str) -> Result<Self> {
        Fernet::new(key).map(Self).ok_or(Error::Keyring)
    }

    pub fn seal(&self, identity: Identity<'_>, secret: &Secret) -> Result<Vec<u8>> {
        let payload = Envelope {
            schema_version: 1,
            credential_id: identity.credential_id,
            scope: identity.scope()?,
            workspace_id: identity.workspace_id,
            kind: identity.kind,
            secret: secret.expose(),
        };
        let bytes = Zeroizing::new(serde_json::to_vec(&payload).map_err(|_| Error::Invalid)?);
        Ok(self.0.encrypt(&bytes).into_bytes())
    }

    pub fn open(
        &self,
        identity: Identity<'_>,
        format_version: u64,
        ciphertext: &[u8],
    ) -> Result<Secret> {
        if format_version != 1 {
            return Err(Error::Unavailable);
        }
        let encoded = std::str::from_utf8(ciphertext).map_err(|_| Error::Unavailable)?;
        let bytes = Zeroizing::new(self.0.decrypt(encoded).map_err(|_| Error::Unavailable)?);
        let text = std::str::from_utf8(&bytes).map_err(|_| Error::Unavailable)?;
        let mut payload =
            Secret(zeekagent_domain::strict_json(text).map_err(|_| Error::Unavailable)?);
        let fields = payload.0.as_object_mut().ok_or(Error::Unavailable)?;
        if fields.len() != 6
            || fields.get("schema_version").and_then(Value::as_u64) != Some(1)
            || fields.get("credential_id").and_then(Value::as_str) != Some(identity.credential_id)
            || fields.get("scope").and_then(Value::as_str) != Some(identity.scope()?)
            || fields.get("workspace_id") != Some(&Value::from(identity.workspace_id))
            || fields.get("kind")
                != Some(&serde_json::to_value(identity.kind).map_err(|_| Error::Unavailable)?)
        {
            return Err(Error::Unavailable);
        }
        let value = fields.remove("secret").ok_or(Error::Unavailable)?;
        Secret::new(value).map_err(|_| Error::Unavailable)
    }
}

const BACKUP_DOMAIN: &[u8] = b"ZeekAgent native backup key v1\0";

impl Master {
    /// Distinct binary envelopes keep recovery keys outside all provider
    /// credential formats. The backup id is authenticated with the key.
    pub fn wrap_backup(&self, id: &str, key: &[u8; 32]) -> Result<Vec<u8>> {
        let name = id.strip_prefix("backup_").ok_or(Error::Invalid)?;
        if name.len() != 32 || !name.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(Error::Invalid);
        }
        let mut data = Zeroizing::new(Vec::with_capacity(BACKUP_DOMAIN.len() + id.len() + 32));
        data.extend_from_slice(BACKUP_DOMAIN);
        data.extend_from_slice(id.as_bytes());
        data.extend_from_slice(key);
        Ok(self.0.encrypt(&data).into_bytes())
    }

    pub fn unwrap_backup(&self, id: &str, sealed: &[u8]) -> Result<Zeroizing<[u8; 32]>> {
        if sealed.len() > 1024
            || !id
                .strip_prefix("backup_")
                .is_some_and(|s| s.len() == 32 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        {
            return Err(Error::Unavailable);
        }
        let token = std::str::from_utf8(sealed).map_err(|_| Error::Unavailable)?;
        let data = Zeroizing::new(self.0.decrypt(token).map_err(|_| Error::Unavailable)?);
        let key = data
            .strip_prefix(BACKUP_DOMAIN)
            .and_then(|b| b.strip_prefix(id.as_bytes()))
            .filter(|b| b.len() == 32)
            .ok_or(Error::Unavailable)?;
        let mut out = Zeroizing::new([0u8; 32]);
        out.copy_from_slice(key);
        Ok(out)
    }
}

#[cfg(test)]
mod backups {
    use super::*;
    fn key() -> Master {
        Master::from_encoded(&Fernet::generate_key()).unwrap()
    }
    const A: &str = "backup_aaaabbbbccccddddeeeeffff11112222";
    const B: &str = "backup_0000bbbbccccddddeeeeffff11112222";

    #[test]
    fn a_recovery_envelope_cannot_authorize_another_backup() {
        let master = key();
        let sealed = master.wrap_backup(A, &[7; 32]).unwrap();
        assert_eq!(&*master.unwrap_backup(A, &sealed).unwrap(), &[7; 32]);
        assert!(master.unwrap_backup(B, &sealed).is_err());
        assert!(key().unwrap_backup(A, &sealed).is_err());
    }
    #[test]
    fn altered_recovery_data_is_not_decrypted() {
        let master = key();
        let mut sealed = master.wrap_backup(A, &[1; 32]).unwrap();
        sealed[31] ^= 1;
        assert!(master.unwrap_backup(A, &sealed).is_err());
    }
    #[test]
    fn an_api_secret_cannot_act_as_the_key_for_a_backup() {
        let master = key();
        let user = Identity {
            credential_id: A,
            workspace_id: None,
            kind: Kind::ProviderApiKey,
        };
        let sealed = master
            .seal(user, &Secret::new(Value::String("text".into())).unwrap())
            .unwrap();
        assert!(master.unwrap_backup(A, &sealed).is_err());
        let wrapped = master.wrap_backup(A, &[3; 32]).unwrap();
        assert!(master.open(user, 1, &wrapped).is_err());
    }
}
