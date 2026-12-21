//! Cursor signatures bind the database epoch, purpose and subscription scope.
//! The signing key is read from the same snapshot as the returned rows.

use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD as B64};
use hmac::{Hmac, Mac};
use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::Sha256;

use crate::{Error, Result};

pub(crate) struct Signing {
    pub epoch: String,
    signer: Hmac<Sha256>,
}

fn invalid() -> Error {
    Error::invalid("Invalid cursor for this scope.")
}

impl Signing {
    pub fn load(conn: &Connection) -> Result<Self> {
        let (epoch, key) = conn.query_row(
            "SELECT epoch, signing_key FROM native_profile WHERE id = 1",
            [],
            |r| Ok((r.get::<_, String>(0)?, r.get::<_, Vec<u8>>(1)?)),
        )?;
        if epoch.is_empty() || key.len() != 32 {
            return Err(Error::unavailable());
        }
        Ok(Self {
            epoch,
            signer: Hmac::new_from_slice(&key).map_err(|_| Error::unavailable())?,
        })
    }

    pub fn sign(&self, claims: &Value) -> Result<String> {
        let encoded = B64.encode(serde_json::to_vec(claims)?);
        let mut mac = self.signer.clone();
        mac.update(encoded.as_bytes());
        Ok(format!(
            "{}.{}",
            encoded,
            B64.encode(mac.finalize().into_bytes())
        ))
    }

    pub fn verify(&self, text: &str, expired: impl FnOnce() -> Error) -> Result<Value> {
        let (encoded, signature) = text.split_once('.').ok_or_else(invalid)?;
        let claims: Value = serde_json::from_slice(&B64.decode(encoded).map_err(|_| invalid())?)
            .map_err(|_| invalid())?;
        if claims["v"].as_i64() != Some(1) || !claims["epoch"].is_string() {
            return Err(invalid());
        }
        if claims["epoch"] != self.epoch {
            return Err(expired());
        }
        let mut mac = self.signer.clone();
        mac.update(encoded.as_bytes());
        mac.verify_slice(&B64.decode(signature).map_err(|_| invalid())?)
            .map_err(|_| invalid())?;
        Ok(claims)
    }
}

pub fn seal(conn: &Connection, scope: &str, data: &Value) -> Result<String> {
    let signing = Signing::load(conn)?;
    signing
        .sign(&json!({"v":1, "epoch":signing.epoch, "purpose":"page", "scope":scope, "data":data}))
}

pub fn unseal(conn: &Connection, scope: &str, cursor: &str) -> Result<Value> {
    if cursor.len() > 8192 {
        return Err(invalid());
    }
    let claims = Signing::load(conn)?.verify(cursor, || {
        Error::new(410, "snapshot_expired", "The page snapshot has expired.")
    })?;
    if claims["purpose"] != "page" || claims["scope"] != scope {
        return Err(invalid());
    }
    claims.get("data").cloned().ok_or_else(invalid)
}
