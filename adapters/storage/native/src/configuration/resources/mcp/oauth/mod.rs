//! Single-use MCP authorization transactions. Callback parameters do not
//! enter a request journal. Tokens and verifiers use scoped OS-backed seals.
use super::*;
use crate::{
    execution, new_id,
    providers::{McpCredential, OAuthVault},
};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use time::{OffsetDateTime, format_description::well_known::Rfc3339};
use zeekagent_credentials::Secret;
use zeekagent_mcp::oauth::Route;
use zeroize::Zeroizing;
mod grants;

pub(in crate::configuration::resources) use grants::decorate;
pub(super) use grants::{credential_id, refresh_access};
#[cfg(test)]
mod tests;

fn unavailable() -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        "OAuth authorization is unavailable for this server.",
    )
}
fn callback(server: &str) -> Result<String> {
    Ok(format!(
        "oauth_callback_{}",
        &digest(&json!(server))?[7..39]
    ))
}
fn fingerprint(server: &Value) -> Result<String> {
    digest(&json!([
        server["id"],
        server["source"]["scope_id"],
        server["connection"]
    ]))
}
fn url(store: &Store, alias: &str) -> Result<String> {
    let host = store.mcp.address().get().ok_or_else(unavailable)?;
    Ok(format!(
        "http://{host}/api/v1/authorizations/{alias}/callback"
    ))
}
fn token() -> Result<Zeroizing<String>> {
    let mut bytes = Zeroizing::new([0u8; 32]);
    getrandom::fill(&mut bytes[..]).map_err(|_| unavailable())?;
    Ok(Zeroizing::new(URL_SAFE_NO_PAD.encode(&bytes[..])))
}

#[derive(Clone)]
struct Transaction {
    snapshot: Value,
    phase: String,
    server: String,
    workspace: Option<String>,
    session: Option<String>,
    revision: Option<u64>,
    digest: String,
    challenge: Option<Vec<u8>>,
    route: Option<Value>,
}

impl Transaction {
    fn load(db: &Connection, id: &str) -> Result<Self> {
        let mut stmt=db.prepare_cached("SELECT server_id,scope_id,session_id,session_revision,connection_digest,phase,
            verifier,route_json,snapshot_json,callback,expires_at FROM zeek_mcp_authorizations WHERE id=?")?;
        let mut rows = stmt.query([id])?;
        let item = rows.next()?.ok_or_else(Error::missing)?;
        let snapshot: Value = serde_json::from_str(&item.get::<_, String>(8)?)?;
        let server = item.get::<_, String>(0)?;
        if snapshot["id"] != id
            || snapshot["server_id"] != server
            || snapshot["expires_at"] != item.get::<_, String>(10)?
            || callback(&server)? != item.get::<_, String>(9)?
        {
            return Err(conflict());
        }
        Ok(Self {
            snapshot,
            server,
            workspace: item.get(1)?,
            session: item.get(2)?,
            revision: item.get(3)?,
            digest: item.get(4)?,
            phase: item.get(5)?,
            challenge: item.get(6)?,
            route: item
                .get::<_, Option<String>>(7)?
                .map(|s| serde_json::from_str(&s))
                .transpose()?,
        })
    }
    fn id(&self) -> Result<&str> {
        field(&self.snapshot, "id")
    }
    fn access(&self, db: &Connection) -> Result<Value> {
        let owner = if let Some(session) = &self.session {
            if Some(execution::permission_revision(db, session)?) != self.revision {
                return Err(forbidden());
            }
            connections::session_workspace(db, session, true)?
        } else {
            self.workspace.clone()
        };
        if self.workspace.is_some() && owner != self.workspace {
            return Err(forbidden());
        }
        let server = active(db, owner.as_deref(), &self.server)?;
        if server["source"]["scope_id"] != json!(self.workspace)
            || fingerprint(&server)? != self.digest
        {
            return Err(forbidden());
        }
        Ok(server)
    }
    fn expiry(&self) -> Result<OffsetDateTime> {
        OffsetDateTime::parse(field(&self.snapshot, "expires_at")?, &Rfc3339)
            .map_err(|_| conflict())
    }
    fn route(&self, db: &Connection) -> Result<Route> {
        let data = self.route.as_ref().ok_or_else(conflict)?;
        let value = &data["route"];
        let signature = crate::unseal(db, "mcp-route", field(data, "seal")?)?;
        if signature
            != json!([
                self.id()?,
                self.digest,
                digest(value)?,
                self.snapshot["callback_url"]
            ])
        {
            return Err(conflict());
        }
        serde_json::from_value(value.clone()).map_err(|_| conflict())
    }
    fn update(&mut self, db: &Connection, req: &Call, phase: &str) -> Result<()> {
        connections::next(req, &mut self.snapshot)?;
        let waiting = matches!(phase, "preparing" | "pending" | "exchanging");
        self.snapshot["status"] = json!(if waiting { "pending" } else { phase });
        if phase != "pending" {
            self.snapshot["authorization_url"] = Value::Null;
        }
        if !waiting {
            self.challenge = None;
        }
        validation::check("Authorization", &self.snapshot)?;
        if db.execute(
            "UPDATE zeek_mcp_authorizations SET phase=?,route_json=?,verifier=?,snapshot_json=?
            WHERE id=? AND phase=?",
            params![
                phase,
                self.route.as_ref().map(Value::to_string),
                self.challenge,
                self.snapshot.to_string(),
                self.id()?,
                self.phase
            ],
        )? != 1
        {
            return Err(conflict());
        }
        self.phase = phase.into();
        Ok(())
    }
}

fn pending(db: &Connection, server: Option<&str>) -> Result<Vec<String>> {
    let mut stmt = db.prepare_cached(
        "SELECT id FROM zeek_mcp_authorizations
        WHERE phase IN ('preparing','pending','exchanging') AND (?1 IS NULL OR server_id=?1)",
    )?;
    let rows = stmt.query_map([server], |r| r.get::<_, String>(0))?;
    Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
}

pub(in crate::configuration) async fn recover(store: &Store) -> Result<()> {
    let req = runtime::request(store);
    store
        .write(move |db| {
            // No worker can complete a callback reserved before this startup.
            for id in pending(db, None)? {
                Transaction::load(db, &id)?.update(db, &req, "failed")?;
            }
            Ok(())
        })
        .await
}

pub(in crate::configuration::resources) fn changed(
    db: &Connection,
    req: &Call,
    row: &Entry,
) -> Result<()> {
    for id in pending(db, Some(row.id()))? {
        let mut tx = Transaction::load(db, &id)?;
        if tx.expiry()? <= OffsetDateTime::now_utc() {
            tx.update(db, req, "expired")?;
        } else if req.operation == "deleteMcpServer" {
            return Err(conflict());
        } else if !row.active() || tx.digest != fingerprint(&row.value)? {
            tx.update(db, req, "failed")?;
        }
    }
    if row.deleted || !row.active() {
        db.execute("DELETE FROM zeek_mcp_grants WHERE server_id=?", [row.id()])?;
    } else {
        db.execute(
            "DELETE FROM zeek_mcp_grants WHERE server_id=? AND connection_digest<>?",
            params![row.id(), fingerprint(&row.value)?],
        )?;
    }
    Ok(())
}

struct Start {
    server: Value,
    scope: Option<String>,
    revision: Option<u64>,
    session: Option<String>,
    alias: String,
    callback: String,
}

fn start(
    db: &Connection,
    req: &Call,
    begin: Start,
    state: &str,
    vault: &OAuthVault,
    verifier: &str,
    id: &str,
) -> Result<Reply> {
    let now = OffsetDateTime::now_utc();
    let limits = crate::configuration::document::oauth_limits(db)?;
    let mut count = 0usize;
    let server = field(&begin.server, "id")?;
    for key in pending(db, None)? {
        let mut tx = Transaction::load(db, &key)?;
        if tx.expiry()? <= now {
            tx.update(db, req, "expired")?;
        } else if tx.server == server {
            return Err(conflict());
        } else {
            count += 1
        }
    }
    if count >= limits.pending_authorizations {
        return Err(Error::new(
            429,
            "capacity_exceeded",
            "Too many pending authorizations.",
        ));
    }
    let expires = (now + time::Duration::seconds(limits.authorization_ttl_seconds))
        .format(&Rfc3339)
        .map_err(|_| unavailable())?;
    let owner = begin.server["source"]["scope_id"].as_str();
    if active(db, begin.scope.as_deref(), server)? != begin.server {
        return Err(conflict());
    }
    if let Some(sid) = &begin.session
        && Some(execution::permission_revision(db, sid)?) != begin.revision
    {
        return Err(conflict());
    }
    let snapshot = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "server_id":server,"callback_url":begin.callback,"status":"pending","expires_at":expires,
        "authorization_url":null,"credential_ref":null,"diagnostics":[]});
    validation::check("Authorization", &snapshot)?;
    let protected = vault.seal(db, id, owner, verifier)?;
    db.execute("INSERT INTO zeek_mcp_authorizations(id,server_id,scope_id,session_id,session_revision,callback,
        state_digest,connection_digest,phase,expires_at,verifier,snapshot_json) VALUES(?,?,?,?,?,?,?,?,'preparing',?,?,?)",
        params![id,server,owner,begin.session,begin.revision,begin.alias,digest(&json!(state))?,
            fingerprint(&begin.server)?,expires,protected,snapshot.to_string()])?;
    Ok(Reply::json(201, snapshot)
        .version(1)
        .location(format!("/api/v1/authorizations/{id}")))
}

fn prompt(
    db: &Connection,
    req: &Call,
    id: &str,
    route: &Route,
    authorization: &str,
) -> Result<Value> {
    let mut tx = Transaction::load(db, id)?;
    if tx.phase != "preparing" || tx.expiry()? <= OffsetDateTime::now_utc() {
        return Err(conflict());
    }
    tx.access(db)?;
    let route = json!(route);
    let seal = crate::seal(
        db,
        "mcp-route",
        &json!([id, tx.digest, digest(&route)?, tx.snapshot["callback_url"]]),
    )?;
    tx.snapshot["authorization_url"] = json!(authorization);
    tx.route = Some(json!({"route":route,"seal":seal}));
    tx.update(db, req, "pending")?;
    Ok(tx.snapshot)
}

async fn begin(store: &Store, req: Call, key: RequestKey) -> Result<Reply> {
    validation::check("AuthorizationCreate", &req.body)?;
    let server = req
        .parameter("server_id")
        .ok_or_else(Error::missing)?
        .to_owned();
    let lookup = server.clone();
    let session = req.body["session_id"].as_str().map(str::to_owned);
    let scopes: Vec<String> = req.body["scopes"]
        .as_array()
        .map(|v| serde_json::from_value(json!(v)))
        .transpose()?
        .unwrap_or_default();
    let (scope, session, revision) = store
        .read(move |db| {
            let owner = catalog::owner(db, "mcp", &lookup)?;
            let scope = if let Some(sid) = &session {
                connections::session_workspace(db, sid, true)?
            } else {
                owner.clone()
            };
            if owner.is_some() && owner != scope {
                return Err(forbidden());
            }
            let rev = session
                .as_ref()
                .map(|sid| execution::permission_revision(db, sid))
                .transpose()?;
            Ok((scope, session, rev))
        })
        .await?;
    crate::configuration::refresh(store, None).await?;
    refresh(store, scope.as_deref(), None, "mcp").await?;
    let alias = callback(&server)?;
    let callback = url(store, &alias)?;
    let source = scope.clone();
    let current = store
        .read(move |db| active(db, source.as_deref(), &server))
        .await?;
    let config = current["connection"].clone();
    if config["auth"]["type"] != "oauth2"
        || config["auth"]["pkce"] != true
        || config["transport"] == "stdio"
    {
        return Err(invalid("This server does not support OAuth with PKCE."));
    }
    let begin = Start {
        server: current,
        scope: scope.clone(),
        session,
        revision,
        alias,
        callback: callback.clone(),
    };
    let state = token()?;
    let verifier = token()?;
    let id = new_id("authorization");
    let (saved, nonce, proof) = (id.clone(), state.clone(), verifier.clone());
    let vault = OAuthVault::acquire(store).await?;
    let mut reply = store
        .mutate(
            req,
            key,
            |_, _| Ok(()),
            move |db, req| start(db, req, begin, &nonce, &vault, &proof, &saved),
        )
        .await?;
    if reply.body["id"] != id {
        return Ok(reply);
    }
    let outcome = tokio::time::timeout(
        std::time::Duration::from_secs(60),
        Route::discover(&config, scopes, &callback),
    )
    .await
    .ok()
    .and_then(std::result::Result::ok)
    .and_then(|route| {
        route
            .consent(&callback, &state, &verifier)
            .ok()
            .map(|url| (route, url))
    });
    let fresh = refresh(store, scope.as_deref(), None, "mcp").await.is_ok();
    let req = runtime::request(store);
    reply.body = store
        .write(move |db| {
            if fresh
                && let Some((route, authorization)) = outcome
                && let Ok(snapshot) = prompt(db, &req, &id, &route, &authorization)
            {
                return Ok(snapshot);
            }
            let mut tx = Transaction::load(db, &id)?;
            if tx.phase == "preparing" {
                tx.update(db, &req, "failed")?;
            }
            Ok(tx.snapshot)
        })
        .await?;
    let version = connections::version(&reply.body)?;
    Ok(reply.version(version))
}

pub(super) async fn dispatch(store: &Store, req: Call, key: Option<RequestKey>) -> Result<Reply> {
    if req.operation == "createMcpAuthorization" {
        let (key, prior) = super::super::super::replay(store, key).await?;
        if let Some(value) = prior {
            return Ok(value);
        }
        return begin(
            store,
            req,
            key.ok_or_else(|| invalid("An Idempotency-Key is required."))?,
        )
        .await;
    }
    let id = req
        .parameter("authorization_id")
        .ok_or_else(Error::missing)?
        .to_owned();
    if req.operation == "completeAuthorizationCallback" {
        if key.is_some() {
            return Err(forbidden());
        }
        return grants::finish(store, req, id).await;
    }
    store
        .write(move |db| {
            let mut tx = Transaction::load(db, &id)?;
            if tx.snapshot["status"] == "pending" && tx.expiry()? <= OffsetDateTime::now_utc() {
                tx.update(db, &req, "expired")?;
            }
            Ok(Reply::json(200, tx.snapshot.clone()).version(connections::version(&tx.snapshot)?))
        })
        .await
}
