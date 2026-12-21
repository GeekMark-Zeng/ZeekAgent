//! OAuth never receives a general credential read/write interface.
use super::{
    credentials::{NewCredential, Reservation},
    secrets::{credential_error, unavailable},
};
use crate::{Call, Result, Store, new_id};
use rusqlite::{Connection, params};
use zeekagent_credentials::{Identity, Kind, Master, Secret};
use zeroize::Zeroizing;

pub(crate) struct OAuthVault {
    key_id: String,
    key: Master,
}

impl OAuthVault {
    pub async fn acquire(store: &Store) -> Result<Self> {
        let reservation = store.write(|db| Reservation::acquire(db)).await?;
        tokio::task::spawn_blocking(move || {
            let key = reservation.key()?;
            Ok(Self {
                key_id: reservation.id,
                key,
            })
        })
        .await
        .map_err(|_| unavailable())?
    }

    #[cfg(test)]
    pub fn synthetic(key_id: &str, key: Master) -> Self {
        Self {
            key_id: key_id.to_owned(),
            key,
        }
    }

    pub fn seal(
        &self,
        db: &Connection,
        id: &str,
        workspace: Option<&str>,
        token: &str,
    ) -> Result<Vec<u8>> {
        Reservation::commit(db, &self.key_id)?;
        let identity = Identity {
            credential_id: id,
            workspace_id: workspace,
            kind: Kind::McpOauth,
        };
        let secret =
            Secret::new(serde_json::Value::String(token.into())).map_err(credential_error)?;
        self.key.seal(identity, &secret).map_err(credential_error)
    }

    pub fn open(
        &self,
        id: &str,
        workspace: Option<&str>,
        sealed: &[u8],
    ) -> Result<Zeroizing<String>> {
        let identity = Identity {
            credential_id: id,
            workspace_id: workspace,
            kind: Kind::McpOauth,
        };
        self.key
            .open(identity, 1, sealed)
            .and_then(Secret::into_token)
            .map_err(credential_error)
    }

    pub fn save(
        &self,
        db: &Connection,
        req: &Call,
        scope: Option<&str>,
        secret: &Secret,
    ) -> Result<String> {
        let id = new_id("credential");
        let mut item = NewCredential {
            id: id.clone(),
            kind: Kind::McpOauth,
            workspace_id: scope.map(str::to_owned),
            label: "MCP OAuth".into(),
            source: "system_keyring".into(),
            env: None,
            encrypted: None,
        };
        item.encrypt(&self.key, &self.key_id, secret)?;
        item.save(db, req)?;
        Ok(id)
    }

    /// Rotation belongs to the same grant, using its own guarded sequence.
    /// A revoke, replacement or detached workspace always invalidates it.
    pub fn rotate(
        &self,
        db: &Connection,
        id: &str,
        scope: Option<&str>,
        v: u64,
        secret: &Secret,
    ) -> Result<()> {
        let identity = Identity {
            credential_id: id,
            workspace_id: scope,
            kind: Kind::McpOauth,
        };
        let bytes = self.key.seal(identity, secret).map_err(credential_error)?;
        if db.execute("UPDATE zeek_credentials SET ciphertext=? WHERE id=? AND workspace_id IS ?
            AND key_id=? AND version=? AND format_version=1 AND kind='mcp_oauth' AND revoked_at IS NULL
            AND NOT EXISTS(SELECT 1 FROM zeek_detached_credentials d WHERE d.id=zeek_credentials.id)",
            params![bytes,id,scope,self.key_id,v])?!=1{return Err(unavailable())}
        Ok(())
    }
}
