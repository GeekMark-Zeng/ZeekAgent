use super::*;

pub(in crate::configuration::resources) fn decorate(
    db: &Connection,
    server: &mut Value,
) -> Result<()> {
    if server["connection"]["auth"]["type"] != "oauth2" {
        return Ok(());
    }
    let id = field(server, "id")?;
    let waiting:bool=db.prepare_cached(
        "SELECT 1 FROM zeek_mcp_authorizations WHERE server_id=? AND phase IN ('preparing','pending','exchanging')
            AND julianday(expires_at)>julianday('now')")?.exists([id])?;
    server["authorization_status"] = json!(if waiting {
        "pending"
    } else if runtime::credential(db, server).is_ok_and(|v| v.is_some()) {
        "authorized"
    } else {
        "required"
    });
    Ok(())
}

pub(in crate::configuration::resources::mcp) fn credential_id(
    db: &Connection,
    server: &Value,
) -> Result<Option<String>> {
    let auth = &server["connection"]["auth"];
    if auth.is_null() || auth["type"] == "none" {
        return Ok(None);
    }
    if auth["type"] == "bearer" {
        return Ok(Some(field(auth, "credential_ref")?.into()));
    }
    let reference = auth["credential_ref"].as_str();
    let binding = fingerprint(server)?;
    let dynamic: Option<String> = db
        .query_row(
            "SELECT credential_id FROM zeek_mcp_grants g
        JOIN zeek_mcp_authorizations a ON a.id=g.authorization_id
        WHERE g.server_id=? AND g.connection_digest=? AND a.server_id=g.server_id
          AND a.connection_digest=g.connection_digest AND a.phase='authorized' AND g.refresh IS NULL
          AND json_extract(a.snapshot_json,'$.credential_ref')=g.credential_id",
            params![field(server, "id")?, binding],
            |r| r.get(0),
        )
        .optional()?;
    if let Some(value) = dynamic {
        return Ok(Some(value));
    }
    if let Some(id) = reference
        && !db
            .prepare_cached(
                "SELECT 1 FROM zeek_mcp_authorizations
        WHERE json_extract(snapshot_json,'$.credential_ref')=?",
            )?
            .exists([id])?
    {
        return Ok(Some(id.to_owned()));
    }
    Err(forbidden())
}

fn approved_scopes(route: &Route, data: &Value) -> Result<Vec<String>> {
    let actual = data["scope"]
        .as_str()
        .map(|s| {
            s.split_ascii_whitespace()
                .map(str::to_owned)
                .collect::<Vec<_>>()
        })
        .unwrap_or_else(|| route.scopes.clone());
    if actual.len() != route.scopes.len() || !route.scopes.iter().all(|s| actual.contains(s)) {
        return Err(forbidden());
    }
    Ok(actual)
}

fn secret(route: &Route, mut data: Value, previous: Option<&str>) -> Result<Secret> {
    let scopes = approved_scopes(route, &data)?;
    let mut token = json!({"scopes":scopes});
    token["access_token"] = data["access_token"].take();
    if data["refresh_token"].is_string() {
        token["refresh_token"] = data["refresh_token"].take();
    } else if let Some(key) = previous {
        token["refresh_token"] = json!(key);
    }
    if let Some(ttl) = data["expires_in"].as_i64() {
        let expiry = OffsetDateTime::now_utc()
            .checked_add(time::Duration::seconds(ttl))
            .ok_or_else(unavailable)?;
        token["expires_at"] = json!(expiry.format(&Rfc3339).map_err(|_| unavailable())?);
    }
    Secret::new(token).map_err(|_| unavailable())
}

fn response(tx: &Transaction) -> Result<Reply> {
    let message = match tx.phase.as_str() {
        "authorized" => "Authorization completed. You can return to Studio.",
        "denied" => "Authorization was declined.",
        _ => "Authorization could not be completed.",
    };
    Ok(Reply::json(
        200,
        json!({"authorization_id":tx.id()?,"status":tx.phase,"message":message}),
    ))
}

pub(super) fn consume(
    db: &Connection,
    req: &Call,
    id: &str,
    alias: &str,
    nonce: &str,
    issuer: Option<&str>,
    deny: bool,
) -> Result<Transaction> {
    let mut tx = Transaction::load(db, id)?;
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_mcp_authorizations WHERE id=? AND callback=? AND state_digest=?",
        )?
        .exists(params![id, alias, nonce])?
    {
        return Err(forbidden());
    }
    if tx.phase != "pending" {
        return Err(conflict());
    }
    if tx.expiry()? <= OffsetDateTime::now_utc() {
        tx.update(db, req, "expired")?;
        return Ok(tx);
    }
    if deny {
        tx.update(db, req, "denied")?;
    } else if tx.access(db).is_err() || !tx.route(db)?.accepts_issuer(issuer) {
        return Err(forbidden());
    } else {
        tx.update(db, req, "exchanging")?;
    }
    Ok(tx)
}

pub(super) fn publish(
    db: &Connection,
    req: &Call,
    id: &str,
    vault: Option<&OAuthVault>,
    secret: Option<&Secret>,
) -> Result<Reply> {
    let mut tx = Transaction::load(db, id)?;
    if tx.phase != "exchanging" {
        return Err(conflict());
    }
    if let (Some(vault), Some(secret)) = (vault, secret)
        && tx.expiry()? > OffsetDateTime::now_utc()
        && tx.access(db).is_ok()
    {
        let credential = vault.save(db, req, tx.workspace.as_deref(), secret)?;
        db.execute("INSERT INTO zeek_mcp_grants(server_id,credential_id,authorization_id,connection_digest,
            token_revision,expires_at) VALUES(?,?,?,?,1,?) ON CONFLICT(server_id) DO UPDATE SET
            credential_id=excluded.credential_id,authorization_id=excluded.authorization_id,connection_digest=excluded.connection_digest,
            token_revision=zeek_mcp_grants.token_revision+1,expires_at=excluded.expires_at,refresh=NULL",
            params![tx.server,credential,id,tx.digest,secret.expose()["expires_at"].as_str()])?;
        tx.snapshot["credential_ref"] = json!(credential);
        tx.update(db, req, "authorized")?;
    } else {
        tx.update(db, req, "failed")?;
    }
    response(&tx)
}

pub(super) async fn finish(store: &Store, mut req: Call, alias: String) -> Result<Reply> {
    if req.query.keys().any(|k| {
        !matches!(
            k.as_str(),
            "code" | "error" | "state" | "iss" | "error_description"
        )
    }) {
        return Err(invalid("Unexpected authorization callback field."));
    }
    let code = req.query.remove("code").map(Zeroizing::new);
    let denial = req.query.remove("error");
    let issuer = req.query.remove("iss");
    if code.is_some() == denial.is_some()
        || code
            .as_ref()
            .is_some_and(|v| v.trim().is_empty() || v.len() > 8192)
        || denial.as_ref().is_some_and(|v| v.trim().is_empty())
    {
        return Err(invalid("Supply exactly one authorization code or denial."));
    }
    let state = req
        .query
        .remove("state")
        .filter(|s| !s.is_empty() && s.len() <= 512)
        .ok_or_else(forbidden)?;
    let nonce = digest(&json!(state))?;
    req.query.clear();
    let callback_uri = url(store, &alias)?;
    let callback = callback_uri.clone();
    let (id, owner) = store
        .read(move |db| {
            let id: String = db
                .query_row(
                    "SELECT id FROM zeek_mcp_authorizations WHERE state_digest=? AND callback=?",
                    params![nonce, alias],
                    |r| r.get(0),
                )
                .optional()?
                .ok_or_else(forbidden)?;
            let tx = Transaction::load(db, &id)?;
            if tx.snapshot["callback_url"] != callback {
                return Err(forbidden());
            }
            if tx.phase != "pending" {
                return Err(conflict());
            }
            Ok(((id, alias, nonce), tx.workspace))
        })
        .await?;
    refresh(store, owner.as_deref(), None, "mcp").await?;
    let (id, alias, nonce) = id;
    let tx = store
        .write(move |db| {
            consume(
                db,
                &req,
                &id,
                &alias,
                &nonce,
                issuer.as_deref(),
                denial.is_some(),
            )
        })
        .await?;
    if tx.phase == "expired" {
        return Err(Error::new(
            410,
            "preview_expired",
            "The authorization expired.",
        ));
    }
    if tx.phase == "denied" {
        return response(&tx);
    }
    let id = tx.id()?.to_owned();
    let work = async {
        let vault = OAuthVault::acquire(store).await?;
        let key = vault.open(
            &id,
            owner.as_deref(),
            tx.challenge.as_deref().ok_or_else(conflict)?,
        )?;
        let route = store
            .read(move |db| {
                tx.access(db)?;
                tx.route(db)
            })
            .await?;
        let callback = callback_uri;
        let data = route
            .redeem(&callback, code.ok_or_else(conflict)?.as_str(), &key)
            .await
            .map_err(failure)?;
        Ok::<_, Error>((vault, secret(&route, data, None)?))
    };
    let result = work.await.ok();
    let authorized = refresh(store, owner.as_deref(), None, "mcp").await.is_ok();
    let request = runtime::request(store);
    store
        .write(move |db| match result {
            Some((key, token)) if authorized => {
                publish(db, &request, &id, Some(&key), Some(&token))
            }
            _ => publish(db, &request, &id, None, None),
        })
        .await
}

/// A refresh token may rotate. A lost response consumes that attempt and
/// requires reauthorization. Never retransmit after an ambiguous outcome.
pub(in crate::configuration::resources::mcp) async fn refresh_access(
    store: &Store,
    server: &Value,
    credential: &str,
) -> Result<Option<Zeroizing<String>>> {
    let id = field(server, "id")?.to_owned();
    let owner = server["source"]["scope_id"].as_str().map(str::to_owned);
    let record = server.clone();
    let token = credential.to_owned();
    let initial = store
        .read(move |db| {
            if active(db, record["source"]["scope_id"].as_str(), &id)? != record
                || credential_id(db, &record)?.as_deref() != Some(&token)
            {
                return Err(forbidden());
            }
            let row = db
                .query_row(
                    "SELECT authorization_id,token_revision,expires_at FROM zeek_mcp_grants
            WHERE server_id=? AND credential_id=? AND refresh IS NULL",
                    params![id, token],
                    |r| {
                        Ok((
                            r.get::<_, String>(0)?,
                            r.get::<_, u64>(1)?,
                            r.get::<_, Option<String>>(2)?,
                        ))
                    },
                )
                .optional()?;
            let Some((auth, v, expires)) = row else {
                return Ok(None);
            };
            let rotate = expires
                .map(|stamp| {
                    OffsetDateTime::parse(&stamp, &Rfc3339)
                        .map(|s| s <= OffsetDateTime::now_utc() + time::Duration::seconds(30))
                        .map_err(|_| conflict())
                })
                .transpose()?
                .unwrap_or(false);
            let value =
                McpCredential::require(db, &token, record["source"]["scope_id"].as_str(), true)?;
            Ok(Some((auth, v, rotate, value)))
        })
        .await?;
    let Some((auth, v, rotate, value)) = initial else {
        return Ok(None);
    };
    let revision = value.revision();
    let current = tokio::task::spawn_blocking(move || value.open())
        .await
        .map_err(|_| unavailable())??;
    if !rotate {
        return Ok(Some(Zeroizing::new(
            field(current.expose(), "access_token")?.into(),
        )));
    }
    let refresh = field(current.expose(), "refresh_token")?;
    let key = OAuthVault::acquire(store).await?;
    let lease = new_id("refresh");
    let sent = lease.clone();
    let credential = credential.to_owned();
    let token = credential.clone();
    let signed = server.clone();
    let binding=store.write(move|db|{
        let tx=Transaction::load(db,&auth)?;
        if tx.phase!="authorized"||field(&tx.snapshot,"credential_ref")?!=token||tx.digest!=fingerprint(&signed)?
            ||active(db,tx.workspace.as_deref(),&tx.server)?!=signed
            ||McpCredential::require(db,&token,tx.workspace.as_deref(),true)?.revision()!=revision{return Err(forbidden())}
        if db.execute("UPDATE zeek_mcp_grants SET refresh=? WHERE credential_id=? AND token_revision=? AND refresh IS NULL",
            params![sent,token,v])?!=1{return Err(conflict())}
        tx.route(db)
    }).await?;
    let response = binding.refresh(refresh).await.map_err(failure)?;
    let next = secret(&binding, response, Some(refresh))?;
    let access = Zeroizing::new(field(next.expose(), "access_token")?.to_owned());
    super::super::super::refresh(store, owner.as_deref(), None, "mcp").await?;
    let source = server.clone();
    store.write(move|db|{
        if field(&source,"id").and_then(|id|active(db,owner.as_deref(),id))?!=source{return Err(conflict())}
        if db.execute("UPDATE zeek_mcp_grants SET refresh=NULL,token_revision=token_revision+1,expires_at=?
            WHERE credential_id=? AND refresh=? AND token_revision=?",
            params![next.expose()["expires_at"].as_str(),credential,lease,v])?!=1{return Err(conflict())}
        key.rotate(db,&credential,owner.as_deref(),revision,&next)?;
        Ok(())
    }).await?;
    Ok(Some(access))
}
