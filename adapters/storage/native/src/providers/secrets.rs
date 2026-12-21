use rusqlite::{Connection, OptionalExtension};
use serde_json::{Value, json};
use zeekagent_credentials::{
    Error as CredentialError, Identity, Kind, Master, Secret, SystemVault,
};

use super::{changed, credentials::NewCredential, forbidden, workspace};
use crate::{Error, Result};

pub(crate) fn github_credential(db: &Connection, id: &str, owner: Option<&str>) -> Result<i64> {
    let value = Credential::require(db, id, Kind::GithubToken, owner)?;
    i64::try_from(value.revision).map_err(|_| unavailable())
}

pub(crate) async fn resolve_github_token(
    store: &crate::Store,
    id: &str,
    workspace: Option<&str>,
    version: i64,
) -> Result<zeroize::Zeroizing<String>> {
    token(
        store,
        id,
        workspace,
        Kind::GithubToken,
        version.try_into().map_err(|_| unavailable())?,
    )
    .await
}

pub(crate) fn search_identity(
    db: &Connection,
    id: &str,
    workspace: Option<&str>,
) -> Result<(u64, Option<String>)> {
    let record = Credential::require(db, id, Kind::SearchApiKey, workspace)?;
    Ok((record.revision, record.workspace_id))
}

pub(crate) async fn search_token(
    store: &crate::Store,
    binding: &zeekagent_network::Search,
    workspace: Option<&str>,
) -> Result<zeroize::Zeroizing<String>> {
    token(
        store,
        &binding.credential_id,
        workspace,
        Kind::SearchApiKey,
        binding.revision,
    )
    .await
}

async fn token(
    store: &crate::Store,
    id: &str,
    workspace: Option<&str>,
    kind: Kind,
    version: u64,
) -> Result<zeroize::Zeroizing<String>> {
    let id = id.to_string();
    let workspace = workspace.map(String::from);
    let record = store
        .read(move |db| {
            let current = Credential::require(db, &id, kind, workspace.as_deref())?;
            current.check_revision(version)?;
            Ok(current)
        })
        .await?;
    tokio::task::spawn_blocking(move || record.open()?.into_token().map_err(|_| unavailable()))
        .await
        .map_err(|_| unavailable())?
}

/// Activation-only check. Never called by history ingestion or startup.
/// Avoid holding a write transaction while consulting the operating system.
pub(crate) fn verify_history_credentials(db: &Connection) -> Result<()> {
    if !db.is_autocommit() {
        return Err(unavailable());
    }
    let ids=db.prepare_cached("SELECT id FROM zeek_credentials WHERE revoked_at IS NULL
        AND NOT EXISTS(SELECT 1 FROM zeek_detached_credentials d WHERE d.id=zeek_credentials.id) ORDER BY id")?
        .query_map([],|row|row.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
    for id in ids {
        let item = Credential::load(db, &id).map_err(|_| unavailable())?;
        drop(item.open().map_err(|_| unavailable())?);
    }
    Ok(())
}

pub(super) fn unavailable() -> Error {
    Error::new(
        503,
        "credential_unavailable",
        "The configured credential is missing, revoked or unavailable.",
    )
    .details(json!({"configuration_required":"credential_ref"}))
}

pub(super) fn credential_error(error: CredentialError) -> Error {
    match error {
        CredentialError::Invalid => super::invalid("Invalid credential."),
        CredentialError::EnvMissing => Error::new(
            503,
            "env_missing",
            "The configured environment variable is missing.",
        ),
        CredentialError::Keyring => Error::new(
            503,
            "system_keyring_unavailable",
            "A supported system keyring is unavailable.",
        ),
        CredentialError::Unavailable => unavailable(),
    }
}

pub(super) struct Credential {
    pub id: String,
    pub revision: u64,
    pub workspace_id: Option<String>,
    pub kind: Kind,
    pub revoked: bool,
    pub snapshot: Value,
    source: String,
    key_id: Option<String>,
    env_var: Option<String>,
    ciphertext: Option<Vec<u8>>,
    format: u64,
    initialized: bool,
}

/// Never expose the provider credential resolution path to tools.
pub(crate) struct McpCredential(Credential);
impl McpCredential {
    pub fn require(
        db: &Connection,
        id: &str,
        workspace: Option<&str>,
        oauth: bool,
    ) -> Result<Self> {
        let expected = if oauth {
            Kind::McpOauth
        } else {
            Kind::McpToken
        };
        let credential = Credential::require(db, id, expected, workspace)?;
        if credential.workspace_id.as_deref() != workspace {
            return Err(unavailable());
        }
        Ok(Self(credential))
    }
    pub fn revision(&self) -> u64 {
        self.0.revision
    }
    pub fn open(self) -> Result<Secret> {
        self.0.open()
    }
}

impl Credential {
    pub fn load(db: &Connection, id: &str) -> Result<Self> {
        let row = db.query_row(
            "SELECT c.version,c.workspace_id,c.kind,
                    c.revoked_at IS NOT NULL OR EXISTS(SELECT 1 FROM zeek_detached_credentials d WHERE d.id=c.id),
                    c.snapshot_json,c.source,c.key_id,
                    c.env_var,c.ciphertext,c.format_version,ifnull(v.initialized,0),c.scope
             FROM zeek_credentials c LEFT JOIN zeek_credential_vault v ON v.key_id=c.key_id
             WHERE c.id=?",
            [id], |r|Ok((
                r.get::<_,u64>(0)?,r.get::<_,Option<String>>(1)?,r.get::<_,String>(2)?,r.get::<_,bool>(3)?,
                r.get::<_,String>(4)?,r.get::<_,String>(5)?,r.get::<_,Option<String>>(6)?,r.get::<_,Option<String>>(7)?,
                r.get::<_,Option<Vec<u8>>>(8)?,r.get::<_,u64>(9)?,r.get::<_,bool>(10)?,r.get::<_,String>(11)?,
            )),
        ).optional()?.ok_or_else(Error::missing)?;
        let (
            revision,
            workspace_id,
            kind,
            revoked,
            snapshot,
            source,
            key_id,
            env_var,
            ciphertext,
            format,
            initialized,
            scope,
        ) = row;
        let snapshot: Value = serde_json::from_str(&snapshot)?;
        if revision == 0
            || snapshot["id"] != id
            || snapshot["version"] != revision
            || snapshot["source"] != source
            || snapshot["kind"] != kind
            || snapshot["env_var"].as_str() != env_var.as_deref()
            || scope
                != if workspace_id.is_some() {
                    "workspace"
                } else {
                    "user"
                }
        {
            return Err(unavailable());
        }
        Ok(Self {
            id: id.into(),
            revision,
            workspace_id,
            kind: serde_json::from_value(Value::String(kind))?,
            revoked,
            snapshot,
            source,
            key_id,
            env_var,
            ciphertext,
            format,
            initialized,
        })
    }

    pub fn require(
        db: &Connection,
        id: &str,
        kind: Kind,
        provider_workspace: Option<&str>,
    ) -> Result<Self> {
        let record =
            Self::load(db, id).map_err(|e| if e.status == 404 { unavailable() } else { e })?;
        if record.kind != kind
            || record
                .workspace_id
                .as_deref()
                .is_some_and(|owner| Some(owner) != provider_workspace)
        {
            return Err(forbidden(
                "The credential belongs to another workspace or purpose.",
            ));
        }
        if record.revoked {
            return Err(unavailable());
        }
        workspace(db, record.workspace_id.as_deref(), true)?;
        Ok(record)
    }

    pub fn check_revision(&self, revision: u64) -> Result<()> {
        if revision != self.revision {
            return Err(changed());
        }
        Ok(())
    }

    fn master(&self) -> Result<(&str, Master)> {
        if self.revoked || !self.initialized || self.source != "system_keyring" {
            return Err(unavailable());
        }
        let id = self.key_id.as_deref().ok_or_else(unavailable)?;
        let key = if id.starts_with("master_native_") {
            SystemVault::load(id)
        } else {
            SystemVault::load_legacy(id)
        }
        .map_err(credential_error)?;
        Ok((id, key))
    }

    fn decrypt(&self, key: &Master) -> Result<Secret> {
        let identity = Identity {
            credential_id: &self.id,
            workspace_id: self.workspace_id.as_deref(),
            kind: self.kind,
        };
        key.open(
            identity,
            self.format,
            self.ciphertext.as_deref().ok_or_else(unavailable)?,
        )
        .map_err(credential_error)
    }

    /// Called on a blocking worker after explicit consent to a scope-bound copy.
    pub fn copy_to(&self, workspace_id: Option<String>) -> Result<NewCredential> {
        if self.revoked || self.workspace_id == workspace_id || self.kind != Kind::ProviderApiKey {
            return Err(unavailable());
        }
        let mut record = NewCredential {
            id: crate::new_id("credential"),
            source: self.source.clone(),
            kind: self.kind,
            workspace_id,
            label: self.snapshot["label"]
                .as_str()
                .unwrap_or_default()
                .to_owned(),
            env: self.env_var.clone(),
            encrypted: None,
        };
        if self.source == "system_keyring" {
            let (id, key) = self.master()?;
            let secret = self.decrypt(&key)?;
            record.encrypt(&key, id, &secret)?;
        }
        Ok(record)
    }

    /// Called only after the transaction has ended.
    pub fn open(&self) -> Result<Secret> {
        if self.revoked {
            return Err(unavailable());
        }
        match self.source.as_str() {
            "env" => {
                zeekagent_credentials::environment(self.env_var.as_deref().ok_or_else(unavailable)?)
                    .map_err(credential_error)
            }
            "system_keyring" => self.decrypt(&self.master()?.1),
            _ => Err(unavailable()),
        }
    }
}
