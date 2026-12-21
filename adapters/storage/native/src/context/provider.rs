//! Manual requests have no run or job owner. A separate, one-shot ledger
//! preserves their authorization and receipts across HTTP disconnects and
//! service restarts without introducing a synthetic executable job.
use super::{selection::Selection, *};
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
        "The selected summary model is unavailable.",
    )
}

struct Gate<'a> {
    store: &'a Store,
    selection: &'a Selection,
    preview: &'a str,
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
            || a.proxy.is_some()
            || a.purpose != Purpose::Inference
            || !inference::routes(&self.selection.model, a.ordinal)
                .any(|b| b.fingerprint() == a.binding.fingerprint())
        {
            return Err(Denied::Scope);
        }
        Ok(())
    }
}

fn pending(db: &Connection, target: &Selection, preview: &str) -> Result<()> {
    target.validate(db)?;
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_context_previews WHERE id=? AND session_id=? AND context_epoch=? AND
            context_version=? AND capture_digest=? AND status='pending'")?
        .exists(params![preview,target.session,target.epoch,target.version,target.digest])?{
        return Err(changed())
    }
    Ok(())
}

fn flush(db: &Connection, preview: &str, r: &Receipt) -> Result<()> {
    if r.response_digest.is_empty()||db.prepare_cached(
        "UPDATE zeek_context_preview_requests SET receipt_json=? WHERE preview_id=? AND operation_id=?
            AND ordinal=? AND provider_id=? AND provider_version=? AND request_digest=? AND receipt_json IS NULL"
    )?.execute(params![serde_json::to_string(r)?,preview,r.operation_id,r.ordinal,
        r.provider_id,r.provider_version,r.request_digest])?!=1{
        return Err(changed())
    }
    Ok(())
}

impl Authority for Gate<'_> {
    async fn resolve(&self, a: &Access<'_>) -> Checked<Material> {
        self.check(a)?;
        let target = self.selection.clone();
        let id = self.preview.to_string();
        self.store
            .read(move |db| pending(db, &target, &id))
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
        let id = self.preview.to_string();
        let op = self.invocation.operation_id.clone();
        let request = format!("sha256:{}", hex::encode(a.request_digest));
        let (binding, ordinal, method) = (a.binding.clone(), a.ordinal, a.method);
        let previous = self.last.lock().map_err(|_| Denied::Storage)?.clone();
        self.store.write(move|db|{
            pending(db,&target,&id)?;
            providers::verify_access(db,&binding,target.workspace.as_deref(),Purpose::Inference,revision)?;
            if let Some(r)=previous{flush(db,&id,&r)?;}
            let source=binding.source();
            let root=target.model.source();
            let issued=|index:u32,provider:&str|->Result<bool>{
                Ok(db.prepare_cached("SELECT 1 FROM zeek_context_preview_requests WHERE
                   preview_id=? AND operation_id=? AND ordinal=? AND provider_id=? AND receipt_json IS NOT NULL")?
                   .exists(params![id,op,index,provider])?)
            };
            if (ordinal!=0&&!issued(0,&root.id)?)||
                (binding.fingerprint()!=target.model.fingerprint()&&!issued((ordinal&255)-128,&root.id)?)||
                (ordinal>=256&&!issued(ordinal&255,&source.id)?)||
                db.prepare_cached("SELECT 1 FROM zeek_context_preview_requests WHERE
                   preview_id=? AND provider_id=? AND (credential_revision<>? OR provider_version<>?)")?
                   .exists(params![id,source.id,revision,source.version])?{
                return Err(changed())
            }
            if db.execute("INSERT INTO zeek_context_preview_requests(preview_id,operation_id,ordinal,provider_id,
                provider_version,credential_revision,request_digest,method,admitted_at)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                params![id,op,ordinal,source.id,source.version,revision,request,method,crate::utc_now()])?!=1{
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

pub(super) fn verify(db: &Connection, selection: &Selection, preview: &str) -> Result<()> {
    let mut stmt = db.prepare_cached(
        "SELECT DISTINCT provider_id,provider_version,credential_revision,receipt_json IS NULL
           FROM zeek_context_preview_requests WHERE preview_id=?",
    )?;
    let mut rows = stmt.query([preview])?;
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

pub(super) async fn exchange(
    store: &Store,
    target: &Selection,
    preview: &str,
    request: &ModelRequest,
) -> Result<ModelResponse> {
    let slots = store.memory_capacity.get().ok_or_else(unavailable)?;
    let permit = slots.acquire().await.map_err(|_| unavailable())?;
    let invocation = Invocation {
        operation_id: new_id("summary_request"),
        generation: target.version,
        workspace_id: target.workspace.clone(),
        session_id: Some(target.session.clone()),
    };
    let gate = Gate {
        store,
        selection: target,
        preview,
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
    let id = preview.to_string();
    let current = reply.is_ok()
        && crate::configuration::refresh(store, target.workspace.as_deref())
            .await
            .is_ok();
    let captured = target.clone();
    store.write(move|db|{
        if let Some(r)=received{flush(db,&id,&r)?;}
        match reply{
            Ok(out)=>{
                if db.execute("UPDATE zeek_context_preview_requests SET usage_json=? WHERE
                    preview_id=? AND operation_id=? AND ordinal=? AND receipt_json=?",
                    params![inference::usage(&out.response.usage).to_string(),id,invocation.operation_id,
                        out.receipt.ordinal,serde_json::to_string(&out.receipt)?])?!=1{return Err(changed())}
                // Persist the exact exchange even if its result has since lost authority.
                if !current||pending(db,&captured,&id).is_err()||verify(db,&captured,&id).is_err(){
                    return Ok(Err(changed()))
                }
                Ok(Ok(out.response))
            }
            Err(e)=>{
                if e.outcome==Outcome::Rejected{
                    db.execute("UPDATE zeek_context_preview_requests SET receipt_json=json_object(
                       'disposition','rejected','operation_id',operation_id,'ordinal',ordinal,
                       'request_digest',request_digest) WHERE preview_id=? AND operation_id=? AND receipt_json IS NULL",
                       params![id,invocation.operation_id])?;
                }
                Ok(Err(match (e.outcome,e.reason){
                    (Outcome::Unknown,_)=>Error::outstanding(),
                    (_,Failure::Authority(Denied::Changed|Denied::Scope))=>changed(),
                    _=>unavailable(),
                }))
            }
        }
    }).await?
}
