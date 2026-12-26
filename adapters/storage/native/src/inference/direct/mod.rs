//! Direct requests have no run or job owner. A separate, one-shot ledger
//! preserves their authorization and receipts across HTTP disconnects and
//! service restarts without introducing a synthetic executable job.
use crate::{Error, Result, new_id};
use rusqlite::{Connection, params};
use serde_json::json;
use std::sync::Arc;
pub(crate) mod document;
pub(crate) mod history;
use zeekagent_models::Binding;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Kind {
    Summary,
    Development,
}

pub(crate) type Validate = Arc<dyn Fn(&Connection, &str) -> Result<()> + Send + Sync>;

/// All parameters come from a frozen service-side selection. The callback
/// checks that selection against its own clock and pending durable owner.
#[derive(Clone)]
pub(crate) struct Target {
    pub session: String,
    pub workspace: Option<String>,
    pub version: u64,
    pub model: Binding,
    pub kind: Kind,
    pub validate: Validate,
}

fn changed() -> Error {
    Error::new(
        412,
        "version_conflict",
        "The selected input or model authorization changed.",
    )
}
use crate::{Store, inference, providers};
use std::sync::Mutex;
use zeekagent_models::{
    ModelRequest, ModelResponse,
    client::{
        Access, Authority, Cancellation, Client, ClientOptions, Denied, Failure, Invocation,
        Material, Outcome, Purpose, Receipt,
    },
};

fn unavailable() -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        "The selected model is unavailable.",
    )
}

struct Gate<'a> {
    store: &'a Store,
    selection: &'a Target,
    owner: &'a str,
    invocation: Invocation,
    last: Mutex<Option<Receipt>>,
}
type Checked<T> = std::result::Result<T, Denied>;

impl Gate<'_> {
    fn check(&self, a: &Access<'_>) -> Checked<()> {
        if a.invocation.operation_id != self.invocation.operation_id
            || a.invocation.generation != self.invocation.generation
            || a.invocation.workspace_id != self.selection.workspace
            || a.invocation.session_id.as_deref() != Some(&self.selection.session)
            || self.proxy_for(a.endpoint)?.as_ref() != a.proxy
            || a.purpose != Purpose::Inference
            || !inference::routes(&self.selection.model, a.ordinal)
                .any(|b| b.fingerprint() == a.binding.fingerprint())
        {
            return Err(Denied::Scope);
        }
        Ok(())
    }
}

fn flush(db: &Connection, owner: &str, r: &Receipt) -> Result<()> {
    if r.response_digest.is_empty()||db.prepare_cached(
        "UPDATE zeek_direct_requests SET receipt_json=? WHERE owner_id=? AND operation_id=?
            AND ordinal=? AND provider_id=? AND provider_version=? AND request_digest=? AND receipt_json IS NULL"
    )?.execute(params![serde_json::to_string(r)?,owner,r.operation_id,r.ordinal,
        r.provider_id,r.provider_version,r.request_digest])?!=1{
        return Err(changed())
    }
    Ok(())
}

impl Authority for Gate<'_> {
    fn proxy_for(&self, target: &url::Url) -> std::result::Result<Option<url::Url>, Denied> {
        crate::inference::provider_route(target)
    }

    async fn resolve(&self, a: &Access<'_>) -> Checked<Material> {
        self.check(a)?;
        let target = self.selection.clone();
        let id = self.owner.to_string();
        self.store
            .read(move |db| (target.validate)(db, &id))
            .await
            .map_err(|_| Denied::Changed)?;
        providers::resolve_credential(self.store, a)
            .await
            .map_err(|_| Denied::CredentialUnavailable)
    }
    async fn admit(&self, a: &Access<'_>, revision: u64) -> Checked<()> {
        self.check(a)?;
        let target = self.selection.clone();
        crate::configuration::refresh(self.store, target.workspace.as_deref())
            .await
            .map_err(|_| Denied::Changed)?;
        let id = self.owner.to_string();
        let op = self.invocation.operation_id.clone();
        let request = format!("sha256:{}", hex::encode(a.request_digest));
        let (binding, ordinal, method) = (a.binding.clone(), a.ordinal, a.method);
        let previous = self.last.lock().map_err(|_| Denied::Storage)?.clone();
        self.store.write(move|db|{
            (target.validate)(db,&id)?;
            providers::verify_access(db,&binding,target.workspace.as_deref(),Purpose::Inference,revision)?;
            if let Some(r)=previous{flush(db,&id,&r)?;}
            let source=binding.source();
            let root=target.model.source();
            let issued=|index:u32,provider:&str|->Result<bool>{
                Ok(db.prepare_cached("SELECT 1 FROM zeek_direct_requests WHERE
                   owner_id=? AND operation_id=? AND ordinal=? AND provider_id=? AND receipt_json IS NOT NULL")?
                   .exists(params![id,op,index,provider])?)
            };
            if (ordinal!=0&&!issued(0,&root.id)?)||
                (binding.fingerprint()!=target.model.fingerprint()&&!issued((ordinal&255)-128,&root.id)?)||
                (ordinal>=256&&!issued(ordinal&255,&source.id)?)||
                db.prepare_cached("SELECT 1 FROM zeek_direct_requests WHERE
                   owner_id=? AND provider_id=? AND (credential_revision<>? OR provider_version<>?)")?
                   .exists(params![id,source.id,revision,source.version])?{
                return Err(changed())
            }
            if db.execute("INSERT INTO zeek_direct_requests(summary_id,route_id,operation_id,ordinal,provider_id,
                provider_version,credential_revision,request_digest,method,admitted_at)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                params![(target.kind==Kind::Summary).then_some(&id),(target.kind==Kind::Development).then_some(&id),op,ordinal,source.id,source.version,revision,request,method,crate::utc_now()])?!=1{
                return Err(changed())
            }
            Ok(())
        }).await.map_err(|_|Denied::Changed)?;
        *self.last.lock().map_err(|_| Denied::Storage)? = None;
        Ok(())
    }
    fn observe(&self, r: &Receipt) -> Checked<()> {
        if r.operation_id != self.invocation.operation_id
            || r.generation != self.selection.version
            || r.purpose != Purpose::Inference
            || !inference::routes(&self.selection.model, r.ordinal)
                .any(|b| b.source().id == r.provider_id && b.source().version == r.provider_version)
        {
            return Err(Denied::Scope);
        }
        let mut guard = self.last.lock().map_err(|_| Denied::Storage)?;
        if guard.is_some() {
            return Err(Denied::Duplicate);
        }
        *guard = Some(r.clone());
        Ok(())
    }
}

pub(crate) fn verify(db: &Connection, selection: &Target, owner: &str) -> Result<()> {
    let mut stmt = db.prepare_cached(
        "SELECT DISTINCT provider_id,provider_version,credential_revision,receipt_json IS NULL
           FROM zeek_direct_requests WHERE owner_id=?",
    )?;
    let mut rows = stmt.query([owner])?;
    let mut has_root = false;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let version: u64 = row.get(1)?;
        let model = &selection.model;
        let b = std::iter::once(model)
            .chain(model.dependencies().values())
            .find(|b| b.source().id == id && b.source().version == version)
            .ok_or_else(changed)?;
        has_root |= id == model.source().id;
        if row.get::<_, bool>(3)? {
            return Err(Error::outstanding());
        }
        providers::verify_access(
            db,
            b,
            selection.workspace.as_deref(),
            Purpose::Inference,
            row.get(2)?,
        )?;
    }
    if !has_root {
        return Err(changed());
    }
    Ok(())
}

pub(crate) async fn exchange(
    store: &Store,
    target: &Target,
    owner: &str,
    request: &ModelRequest,
) -> Result<ModelResponse> {
    let slots = store.memory_capacity.get().ok_or_else(unavailable)?;
    let permit = slots.acquire().await.map_err(|_| unavailable())?;
    let invocation = Invocation {
        operation_id: new_id("direct_request"),
        generation: target.version,
        workspace_id: target.workspace.clone(),
        session_id: Some(target.session.clone()),
    };
    let gate = Gate {
        store,
        selection: target,
        owner,
        invocation: invocation.clone(),
        last: Mutex::default(),
    };
    let client = Client::open(target.model.clone(), &gate, ClientOptions::default())
        .map_err(|_| unavailable())?;
    let reply = client
        .generate(&invocation, request, &[], None, &Cancellation::new())
        .await;
    drop(permit);
    let received = gate.last.into_inner().map_err(|_| unavailable())?;
    let id = owner.to_string();
    let current = reply.is_ok()
        && crate::configuration::refresh(store, target.workspace.as_deref())
            .await
            .is_ok();
    let captured = target.clone();
    store.write(move|db|{
        if let Some(r)=received{flush(db,&id,&r)?;}
        match reply{
            Ok(out)=>{
                if db.execute("UPDATE zeek_direct_requests SET usage_json=? WHERE
                    owner_id=? AND operation_id=? AND ordinal=? AND receipt_json=?",
                    params![inference::usage(&out.response.usage).to_string(),id,invocation.operation_id,
                        out.receipt.ordinal,serde_json::to_string(&out.receipt)?])?!=1{return Err(changed())}
                // Persist the exact exchange even if its result has since lost authority.
                if !current||(captured.validate)(db,&id).is_err()||verify(db,&captured,&id).is_err(){
                    return Ok(Err(changed()))
                }
                Ok(Ok(out.response))
            }
            Err(e)=>{
                if e.outcome==Outcome::Rejected{
                    db.execute("UPDATE zeek_direct_requests SET receipt_json=json_object(
                       'disposition','rejected','operation_id',operation_id,'ordinal',ordinal,
                       'request_digest',request_digest) WHERE owner_id=? AND operation_id=? AND receipt_json IS NULL",
                       params![id,invocation.operation_id])?;
                }
                Ok(Err(match (e.outcome,e.reason){
                    (Outcome::Unknown,_)=>Error::outstanding(),
                    (_,Failure::Authority(Denied::Changed|Denied::Scope))=>changed(),
                    (_,reason)=>provider_failure(reason),
                }))
            }
        }
    }).await?
}
fn provider_failure(reason: Failure) -> Error {
    let (code, retryable) = match reason {
        Failure::Authority(Denied::ProxyUnavailable) => ("invalid_system_proxy", false),
        Failure::Timeout => ("model_timeout", true),
        Failure::Network => ("model_connection_failed", true),
        Failure::Http(429) => ("model_rate_limited", true),
        Failure::Http(401 | 403)
        | Failure::Authority(Denied::CredentialUnavailable | Denied::IdentityUnavailable) => {
            ("model_authentication_failed", false)
        }
        Failure::Http(500..=599) => ("model_service_unavailable", true),
        Failure::Config(_) | Failure::Encoding => ("model_capability_unsupported", false),
        _ => ("model_response_failed", true),
    };
    let mut error = unavailable().details(json!({"reason":code}));
    error.retryable = retryable;
    error
}
