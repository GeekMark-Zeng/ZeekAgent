use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_credentials::{
    Identity, Kind, Master, Secret, SystemVault, environment, valid_variable,
};

use super::{
    changed, digest, expected, field, fields, invalid, publish,
    secrets::{Credential, credential_error, unavailable},
    workspace, write_scope,
};
use crate::{Call, Error, Reply, RequestKey, Result, Store, new_id};

pub(super) struct Reservation {
    pub id: String,
    initialized: bool,
}

impl Reservation {
    /// A pending reservation survives an interruption before keyring creation.
    /// Missing initialized keys and recovered ciphertext may never be replaced.
    pub fn acquire(db: &Connection) -> Result<Self> {
        let existing = db
            .query_row(
                "SELECT key_id,initialized FROM zeek_credential_vault WHERE id=1",
                [],
                |r| {
                    Ok(Self {
                        id: r.get(0)?,
                        initialized: r.get(1)?,
                    })
                },
            )
            .optional()?;
        if let Some(current) = existing
            && current.initialized
        {
            return Ok(current);
        }
        if db
            .prepare_cached("SELECT 1 FROM zeek_credentials WHERE ciphertext IS NOT NULL LIMIT 1")?
            .exists([])?
        {
            return Err(unavailable());
        }
        db.execute(
            "INSERT OR IGNORE INTO zeek_credential_vault(id,key_id,initialized) VALUES(1,?,0)",
            [SystemVault::new_key_id()],
        )?;
        Ok(Self {
            id: db.query_row(
                "SELECT key_id FROM zeek_credential_vault WHERE id=1",
                [],
                |r| r.get(0),
            )?,
            initialized: false,
        })
    }

    pub fn key(&self) -> Result<Master> {
        let result = if !self.initialized {
            SystemVault::initialize(&self.id)
        } else if self.id.starts_with("master_native_") {
            SystemVault::load(&self.id)
        } else {
            SystemVault::load_legacy(&self.id)
        };
        result.map_err(credential_error)
    }

    pub fn commit(db: &Connection, key_id: &str) -> Result<()> {
        if db.execute(
            "UPDATE zeek_credential_vault SET initialized=1 WHERE id=1 AND key_id=?",
            [key_id],
        )? != 1
        {
            return Err(changed());
        }
        Ok(())
    }
}

#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct NewCredential {
    pub id: String,
    pub kind: Kind,
    pub workspace_id: Option<String>,
    pub label: String,
    pub source: String,
    pub env: Option<String>,
    pub encrypted: Option<(String, Vec<u8>)>,
}

impl NewCredential {
    fn parse(body: &mut Value) -> Result<(Self, Option<Secret>)> {
        let source = field(body, "source")?.to_owned();
        let workspace_id = write_scope(body)?.map(str::to_owned);
        let kind = serde_json::from_value(body["kind"].clone())
            .map_err(|_| invalid("Invalid credential kind."))?;
        let label = body
            .get("label")
            .map(|value| {
                value
                    .as_str()
                    .ok_or_else(|| invalid("Invalid credential label."))
            })
            .transpose()?
            .unwrap_or_default()
            .to_owned();
        let (env, secret) = match source.as_str() {
            "env" => {
                fields(body, &["source", "kind", "write_scope", "label", "env_var"])?;
                let variable = field(body, "env_var")?;
                if !valid_variable(variable) {
                    return Err(invalid("Invalid environment variable name."));
                }
                (Some(variable.to_owned()), None)
            }
            "system_keyring" => {
                fields(body, &["source", "kind", "write_scope", "label", "secret"])?;
                let value = body
                    .as_object_mut()
                    .and_then(|obj| obj.remove("secret"))
                    .ok_or_else(|| invalid("Missing credential secret."))?;
                (None, Some(Secret::new(value).map_err(credential_error)?))
            }
            _ => return Err(invalid("Select a supported credential source.")),
        };
        Ok((
            Self {
                id: new_id("credential"),
                kind,
                workspace_id,
                label,
                source,
                env,
                encrypted: None,
            },
            secret,
        ))
    }

    pub fn encrypt(&mut self, key: &Master, id: &str, secret: &Secret) -> Result<()> {
        let identity = Identity {
            credential_id: &self.id,
            workspace_id: self.workspace_id.as_deref(),
            kind: self.kind,
        };
        self.encrypted = Some((
            id.into(),
            key.seal(identity, secret).map_err(credential_error)?,
        ));
        Ok(())
    }

    pub fn save(self, db: &Connection, req: &Call) -> Result<Value> {
        workspace(db, self.workspace_id.as_deref(), true)?;
        let (key_id, ciphertext) = if let Some((id, bytes)) = self.encrypted {
            Reservation::commit(db, &id)?;
            (Some(id), Some(bytes))
        } else {
            if self.env.is_none() {
                return Err(unavailable());
            }
            (None, None)
        };
        let status = if self
            .env
            .as_ref()
            .is_some_and(|name| environment(name).is_err())
        {
            "env_missing"
        } else {
            "available"
        };
        let snapshot = json!({
            "id":self.id,"version":1,"created_at":req.now,"updated_at":req.now,
            "source":self.source,"kind":self.kind,"label":self.label,"env_var":self.env,
            "status":status,"diagnostics":[],
        });
        db.execute(
            "INSERT INTO zeek_credentials(id,version,created_at,updated_at,source,kind,scope,workspace_id,
                env_var,key_id,format_version,ciphertext,snapshot_json)
             VALUES(?1,1,?2,?2,?3,?4,?5,?6,?7,?8,1,?9,?10)",
            params![
                self.id,req.now,self.source,field(&snapshot,"kind")?,
                if self.workspace_id.is_some() {"workspace"} else {"user"},self.workspace_id,self.env,
                key_id,ciphertext,snapshot.to_string(),
            ],
        )?;
        publish(db, req, "credential", &snapshot, &digest(&snapshot))?;
        Ok(snapshot)
    }
}

pub(super) async fn create(store: &Store, mut req: Call, key: RequestKey) -> Result<Reply> {
    let (mut record, secret) = NewCredential::parse(&mut req.body)?;
    if let Some(secret) = secret {
        let owner = record.workspace_id.clone();
        let admission = store
            .write(move |db| {
                if let Some(result) = key.saved(db)? {
                    return Ok(Err(result));
                }
                workspace(db, owner.as_deref(), true)?;
                Ok(Ok((key, Reservation::acquire(db)?)))
            })
            .await?;
        let (key, reservation) = match admission {
            Ok(data) => data,
            Err(reply) => return Ok(reply),
        };
        let sealed = tokio::task::spawn_blocking(move || {
            record.encrypt(&reservation.key()?, &reservation.id, &secret)?;
            Ok::<_, Error>(record)
        })
        .await
        .map_err(|_| Error::unavailable())??;
        save(store, req, key, sealed).await
    } else {
        save(store, req, key, record).await
    }
}

async fn save(store: &Store, req: Call, key: RequestKey, record: NewCredential) -> Result<Reply> {
    store
        .mutate(
            req,
            key,
            |_, _| Ok(()),
            move |db, call| {
                let location = format!("/api/v1/credentials/{}", record.id);
                Ok(Reply::json(201, record.save(db, call)?)
                    .version(1)
                    .location(location))
            },
        )
        .await
}

pub(super) async fn get(store: &Store, req: Call) -> Result<Reply> {
    let record = store
        .read(move |db| {
            let record = Credential::load(
                db,
                req.parameter("credential_id").ok_or_else(Error::missing)?,
            )?;
            workspace(db, record.workspace_id.as_deref(), false)?;
            Ok(record)
        })
        .await?;
    tokio::task::spawn_blocking(move || {
        let mut snapshot = record.snapshot.clone();
        snapshot["diagnostics"] = json!([]);
        let status = if record.revoked {
            "revoked"
        } else if let Err(error) = record.open() {
            let status = match error.code.as_str() {
                "system_keyring_unavailable" => "system_keyring_unavailable",
                "env_missing" => "env_missing",
                _ => "unavailable",
            };
            snapshot["diagnostics"] =
                json!([{"code":error.code,"message":error.message,"severity":"error"}]);
            status
        } else {
            "available"
        };
        snapshot["status"] = json!(status);
        Ok(Reply::json(200, snapshot).version(record.revision as i64))
    })
    .await
    .map_err(|_| Error::unavailable())?
}

pub(super) fn revoke(db: &Connection, req: &Call) -> Result<Reply> {
    let id = req.parameter("credential_id").ok_or_else(Error::missing)?;
    let record = Credential::load(db, id)?;
    workspace(db, record.workspace_id.as_deref(), false)?;
    let mut snapshot = record.snapshot;
    let old = expected(req, &snapshot)?;
    snapshot["updated_at"] = json!(req.now);
    snapshot["version"] = json!(old.checked_add(1).ok_or_else(changed)?);
    snapshot["status"] = json!("revoked");
    snapshot["diagnostics"] = json!([]);
    if db.execute(
        "UPDATE zeek_credentials SET version=version+1,updated_at=?1,revoked_at=?1,ciphertext=NULL,
         snapshot_json=?2 WHERE id=?3 AND version=?4",
        params![req.now, snapshot.to_string(), id, old],
    )? != 1
    {
        return Err(changed());
    }
    publish(db, req, "credential", &snapshot, &digest(&snapshot))?;
    Ok(Reply::empty(204))
}
