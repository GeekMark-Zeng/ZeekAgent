//! A durable, profile-bound intent precedes each replacement. Recovery accepts
//! only the exact old or new bytes, never a request reconstructed from a path.
use super::{
    conflict, document,
    files::{Change, hash},
    unlocked,
};
use crate::{Call, Error, Reply, RequestKey, Result, Store, new_id, utc_now};
use ring::{
    aead, hkdf,
    rand::{SecureRandom, SystemRandom},
};
use rusqlite::{Connection, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
    sync::Arc,
};
use zeroize::Zeroizing;

const DOMAIN: &[u8] = b"ZeekAgent configuration journal v1";
const SALT: usize = 32;
const HEADER: usize = SALT + aead::NONCE_LEN;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Batch {
    id: String,
    epoch: String,
    operation: String,
    issued_at: String,
    parameters: BTreeMap<String, String>,
    body: Value,
    version: Option<i64>,
    key: Option<[String; 4]>,
    facts: Value,
    changes: Vec<Change>,
}

fn derive(profile: &[u8; 32], salt: &[u8], domain: &[u8]) -> Result<aead::LessSafeKey> {
    let secret = hkdf::Salt::new(hkdf::HKDF_SHA256, salt).extract(profile);
    let label = [domain];
    let bytes = secret
        .expand(&label, &aead::AES_256_GCM)
        .map_err(|_| Error::unavailable())?;
    Ok(aead::LessSafeKey::new(bytes.into()))
}

fn master(db: &Connection) -> Result<Zeroizing<[u8; 32]>> {
    let raw = db.query_row(
        "SELECT signing_key FROM native_profile WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    Ok(Zeroizing::new(raw))
}

fn nonce(value: &[u8]) -> Result<aead::Nonce> {
    aead::Nonce::try_assume_unique_for_key(value).map_err(|_| Error::unavailable())
}

pub(super) fn seal_record(
    key: &[u8; 32],
    domain: &[u8],
    identity: &[u8],
    payload: &impl Serialize,
) -> Result<Vec<u8>> {
    let mut head = [0; HEADER];
    SystemRandom::new()
        .fill(&mut head)
        .map_err(|_| Error::unavailable())?;
    let mut bytes = Zeroizing::new(serde_json::to_vec(payload)?);
    derive(key, &head[..SALT], domain)?
        .seal_in_place_append_tag(
            nonce(&head[SALT..])?,
            aead::Aad::from(identity),
            &mut *bytes,
        )
        .map_err(|_| Error::unavailable())?;
    let mut output = head.to_vec();
    output.extend_from_slice(&bytes);
    Ok(output)
}

pub(super) fn open_record<T: serde::de::DeserializeOwned>(
    key: &[u8; 32],
    domain: &[u8],
    identity: &[u8],
    bytes: Vec<u8>,
) -> Result<T> {
    let mut storage = Zeroizing::new(bytes);
    let (head, ciphertext) = storage
        .split_at_mut_checked(HEADER)
        .ok_or_else(Error::unavailable)?;
    let data = derive(key, &head[..SALT], domain)?
        .open_in_place(nonce(&head[SALT..])?, aead::Aad::from(identity), ciphertext)
        .map_err(|_| Error::unavailable())?;
    Ok(serde_json::from_slice(data)?)
}

impl Batch {
    fn seal(&self, key: &[u8; 32]) -> Result<Vec<u8>> {
        seal_record(
            key,
            DOMAIN,
            &serde_json::to_vec(&(&self.id, &self.epoch))?,
            self,
        )
    }

    fn open(id: &str, epoch: &str, key: &[u8; 32], bytes: Vec<u8>) -> Result<Self> {
        let batch: Self = open_record(key, DOMAIN, &serde_json::to_vec(&(id, epoch))?, bytes)?;
        if batch.epoch != epoch || batch.id != id || batch.changes.is_empty() {
            return Err(conflict());
        }
        Ok(batch)
    }

    fn request(&self, profile: &Path) -> Result<(Call, Option<RequestKey>)> {
        if !super::writable(&self.operation) {
            return Err(conflict());
        }
        let mut req = Call::new(&self.operation);
        req.now = self.issued_at.clone();
        req.version = self.version;
        req.path = self.parameters.clone();
        req.body = self.body.clone();
        req.epoch = self.epoch.clone();
        req.prepared = self.facts.clone();
        req.prepared["profile_root"] = json!(profile);
        let key = self
            .key
            .as_ref()
            .map(|parts| RequestKey::restore(parts, &req))
            .transpose()?;
        Ok((req, key))
    }

    fn owners(&self) -> BTreeSet<&str> {
        self.changes.iter().map(|c| c.scope.key()).collect()
    }

    fn validate(&self, db: &Connection, profile: &Path) -> Result<()> {
        let mut paths = BTreeSet::new();
        for item in &self.changes {
            item.scope.verify(db, profile, true)?;
            if !paths.insert((item.scope.key(), item.path.to_ascii_lowercase())) {
                return Err(conflict());
            }
            if item.path == item.scope.file("config.yaml") {
                let before = hash(item.before.as_deref().map(str::as_bytes));
                if !db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_configuration_sources WHERE scope=? AND digest=?",
                    )?
                    .exists(params![item.scope.key(), before])?
                {
                    return Err(conflict());
                }
            }
        }
        Ok(())
    }

    fn apply(&self) -> Result<()> {
        for item in &self.changes {
            if !item.matches(false)? && !item.matches(true)? {
                return Err(conflict());
            }
        }
        for item in &self.changes {
            item.apply(true)?;
        }
        for item in &self.changes {
            if !item.matches(true)? {
                return Err(conflict());
            }
        }
        Ok(())
    }

    fn retire(&self, db: &Connection) -> Result<()> {
        if db
            .prepare_cached("DELETE FROM zeek_configuration_pending WHERE id=? AND epoch=?")?
            .execute(params![self.id, self.epoch])?
            != 1
        {
            return Err(conflict());
        }
        Ok(())
    }
}

fn publish(
    db: &Connection,
    batch: &Batch,
    profile: &Path,
    revisions: &[document::Revision],
) -> Result<Reply> {
    batch.validate(db, profile)?;
    let (req, key) = batch.request(profile)?;
    batch.retire(db)?;
    if let Some(key) = &key
        && key.saved(db)?.is_some()
    {
        return Err(conflict());
    }
    let response = super::apply(db, &req, revisions)?;
    if let Some(token) = key {
        token.save(db, &response)?;
    }
    Ok(response)
}

async fn finish(store: &Store, batch: Arc<Batch>) -> Result<Reply> {
    let work = batch.clone();
    let outcome = tokio::task::spawn_blocking(move || {
        let revisions = work
            .changes
            .iter()
            .filter_map(|f| document::read_revision(f).transpose())
            .collect::<Result<Vec<_>>>()?;
        work.apply()?;
        Ok::<_, Error>((work, revisions))
    })
    .await
    .map_err(|_| Error::outstanding())?;
    let result = match outcome {
        Ok((work, revisions)) => {
            let root = store.directory().to_owned();
            store
                .write(move |db| publish(db, &work, &root, &revisions))
                .await
        }
        Err(e) => Err(e),
    };
    if let Err(e) = result {
        if e.code == "operation_result_unknown" {
            return Err(e);
        }
        // A failed projection cannot authorize a changed file. Restore only paths still
        // matching our exact target. A concurrent editor always keeps their own bytes.
        let work = batch.clone();
        tokio::task::spawn_blocking(move || {
            for change in work.changes.iter().rev() {
                if change.matches(true)? {
                    change.apply(false)?;
                }
            }
            Ok::<_, Error>(())
        })
        .await
        .map_err(|_| Error::outstanding())??;
        store.write(move |db| batch.retire(db)).await?;
        return Err(e);
    }
    result
}

pub(super) async fn commit(
    store: &Store,
    req: Call,
    key: Option<RequestKey>,
    changes: Vec<Change>,
) -> Result<Reply> {
    if changes.is_empty() || req.epoch != store.epoch() || !super::writable(&req.operation) {
        return Err(conflict());
    }
    let batch = Batch {
        id: new_id("config"),
        epoch: req.epoch,
        operation: req.operation,
        issued_at: req.now,
        parameters: req.path,
        body: req.body,
        version: req.version,
        key: key.as_ref().map(RequestKey::recovery_parts),
        facts: req.prepared,
        changes,
    };
    let secret = store.read(master).await?;
    let (batch, sealed) = tokio::task::spawn_blocking(move || {
        let sealed = batch.seal(&secret)?;
        Ok::<_, Error>((Arc::new(batch), sealed))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    let work = batch.clone();
    let profile = store.directory().to_owned();
    let saved=store.write(move|db|{
        if let Some(key)=key && let Some(saved)=key.saved(db)?{return Ok(Some(saved))}
        work.validate(db,&profile)?;
        for owner in work.owners(){unlocked(db,owner)?;}
        db.execute("INSERT INTO zeek_configuration_pending(id,epoch,sealed,created_at) VALUES(?,?,?,?)",
            params![work.id,work.epoch,sealed,utc_now()])?;
        for owner in work.owners(){
            db.execute("INSERT INTO zeek_configuration_claims(scope,batch_id) VALUES(?,?)",
                params![owner,work.id])?;
        }
        Ok(None)
    }).await?;
    if let Some(reply) = saved {
        return Ok(reply);
    }
    finish(store, batch).await
}

pub(super) async fn recover(store: &Store) -> Result<()> {
    let records = store
        .read(|db| {
            let mut stmt = db.prepare_cached(
                "SELECT id FROM zeek_configuration_pending ORDER BY created_at,id",
            )?;
            Ok(stmt
                .query_map([], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?)
        })
        .await?;
    for id in records {
        let epoch = store.epoch().to_owned();
        let profile = store.directory().to_owned();
        let data = store
            .read(move |db| {
                let record: Option<Vec<u8>> = db
                    .query_row(
                        "SELECT sealed FROM zeek_configuration_pending WHERE id=? AND epoch=?",
                        params![id, epoch],
                        |r| r.get(0),
                    )
                    .optional()?;
                let secret = master(db)?;
                let batch = Batch::open(&id, &epoch, &secret, record.ok_or_else(conflict)?)?;
                let mut select = db.prepare_cached(
                    "SELECT scope FROM zeek_configuration_claims WHERE batch_id=?",
                )?;
                let claims = select
                    .query_map([&batch.id], |r| r.get::<_, String>(0))?
                    .collect::<rusqlite::Result<BTreeSet<_>>>()?;
                if !claims.iter().map(String::as_str).eq(batch.owners()) {
                    return Err(conflict());
                }
                batch.request(&profile)?;
                batch.validate(db, &profile)?;
                Ok(Arc::new(batch))
            })
            .await?;
        if let Err(e) = finish(store, data.clone()).await
            && (data.owners().contains("") || e.status >= 500)
        {
            return Err(e);
        }
    }
    Ok(())
}
