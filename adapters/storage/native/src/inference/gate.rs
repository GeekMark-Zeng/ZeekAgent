use super::*;
use crate::Store;
use std::sync::Mutex;
use zeekagent_models::client::{Access, Authority, Denied, Material};

type GateResult<T> = std::result::Result<T, Denied>;

/// Only the service can construct this gate. All model-facing requests are
/// typed, with neither caller-provided destinations nor arbitrary headers.
pub(super) struct Gate {
    pub store: Arc<Store>,
    pub scope: Scope,
    pub binding: Binding,
    pub invocation: Invocation,
    pub purpose: Purpose,
    pub pending: Received,
}

/// Each transport issues one request at a time. Save the previous response
/// alongside the next admission or final disposition, including decode errors.
#[derive(Default, Clone)]
pub(super) struct Received {
    pending: Arc<Mutex<Option<Receipt>>>,
    prior: Option<Arc<(Invocation, String)>>,
}

impl Received {
    /// A second format exchange must be sent only to the exact recipients
    /// authorized for, and confirmed by, the first exchange.
    pub fn correction(inv: Invocation, actual_model_ref: String) -> Self {
        Self {
            prior: Some(Arc::new((inv, actual_model_ref))),
            ..Self::default()
        }
    }

    fn verify_prior(
        &self,
        db: &Connection,
        current: &Invocation,
        root: &Binding,
        binding: &Binding,
        ordinal: u32,
        revision: u64,
    ) -> Result<()> {
        let Some((first, selected)) = self.prior.as_deref() else {
            return Ok(());
        };
        if first.session_id != current.session_id
            || first.workspace_id != current.workspace_id
            || first.generation != current.generation
            || (binding.fingerprint() != root.fingerprint()
                && binding.model_ref().as_ref() != Some(selected))
            || !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_operations first
                 JOIN zeek_operations next ON next.job_id=first.job_id
                       AND next.logical_key='provider/format/' || first.id
                 JOIN zeek_model_requests r ON r.operation_id=first.id
                 WHERE first.id=? AND first.status='succeeded' AND next.id=?
                       AND r.ordinal=? AND r.provider_id=? AND r.provider_version=?
                       AND r.credential_revision=? AND r.receipt_json IS NOT NULL",
                )?
                .exists(params![
                    first.operation_id,
                    current.operation_id,
                    ordinal & 255,
                    binding.source().id,
                    binding.source().version,
                    revision
                ])?
            || !authorized_at_delivery(db, first, root, Purpose::Inference)?
        {
            return Err(conflict());
        }
        Ok(())
    }

    pub fn flush(&self, db: &Connection, inv: &Invocation) -> Result<()> {
        let entry = self.pending.lock().map_err(|_| Error::unavailable())?;
        if let Some(r) = entry.as_ref() {
            save(db, inv, std::slice::from_ref(r))?;
        }
        Ok(())
    }
    pub fn verify(&self, db: &Connection, inv: &Invocation, reported: &[Receipt]) -> Result<()> {
        self.flush(db, inv)?;
        if reported.is_empty() || db.prepare_cached(
            "SELECT 1 FROM zeek_model_requests WHERE operation_id=? AND receipt_json IS NULL"
        )?.exists([&inv.operation_id])?{return Err(conflict());}
        let mut lookup=db.prepare_cached(
            "SELECT 1 FROM zeek_model_requests WHERE operation_id=? AND ordinal=? AND receipt_json=?"
        )?;
        for item in reported {
            if !lookup.exists(params![
                inv.operation_id,
                item.ordinal,
                serde_json::to_string(item)?
            ])? {
                return Err(conflict());
            }
        }
        Ok(())
    }
}

fn refused(e: Error) -> Denied {
    match (e.status, e.code.as_str()) {
        (409, "idempotency_conflict") => Denied::Duplicate,
        (403, _) | (404, _) => Denied::Scope,
        (409, _) | (412, _) => Denied::Changed,
        _ => Denied::Storage,
    }
}

/// A completed network exchange remains billable after revocation. Its payload
/// may be published only if the exact credentials that authorized its requests
/// are still live. Polls and repeated checks share the same authorization tuple.
pub(super) fn authorized_at_delivery(
    db: &Connection,
    inv: &Invocation,
    binding: &Binding,
    purpose: Purpose,
) -> Result<bool> {
    current_access(db, inv, binding, purpose, false, None)
}

fn primary_run(scope: &Scope) -> Option<&Arc<Lease>> {
    match scope {
        Scope::Run {
            lease,
            fallback: None,
            ..
        } => Some(lease),
        _ => None,
    }
}

pub(super) fn authorized_run_output(
    db: &Connection,
    inv: &Invocation,
    binding: &Binding,
    scope: &Scope,
    streaming: bool,
) -> Result<bool> {
    current_access(
        db,
        inv,
        binding,
        Purpose::Inference,
        streaming,
        primary_run(scope).map(Arc::as_ref),
    )
}

fn current_access(
    db: &Connection,
    inv: &Invocation,
    binding: &Binding,
    purpose: Purpose,
    streaming: bool,
    run: Option<&Lease>,
) -> Result<bool> {
    let mut stmt = db.prepare_cached(
        "SELECT DISTINCT provider_id,provider_version,credential_revision,purpose
         FROM zeek_model_requests WHERE operation_id=? AND (? OR receipt_json IS NOT NULL)",
    )?;
    let mut rows = stmt.query(params![inv.operation_id, streaming])?;
    let mut root = false;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let version: u64 = row.get(1)?;
        let revision: u64 = row.get(2)?;
        if row.get::<_, String>(3)? != purpose_name(purpose) {
            return Err(conflict());
        }
        let current = std::iter::once(binding)
            .chain(binding.dependencies().values())
            .find(|model| model.source().id == id && model.source().version == version)
            .ok_or_else(conflict)?;
        root |= current.source().id == binding.source().id;
        if let Err(error) = providers::verify_for_run(
            db,
            current,
            inv.workspace_id.as_deref(),
            purpose,
            revision,
            run,
        ) {
            if error.status < 500
                || matches!(
                    error.code.as_str(),
                    "credential_unavailable" | "dependency_unavailable"
                )
            {
                return Ok(false);
            }
            return Err(error);
        }
    }
    if !root {
        return Err(conflict());
    }
    Ok(true)
}

pub(crate) fn routes(binding: &Binding, ordinal: u32) -> impl Iterator<Item = &Binding> {
    let routed = binding.definition().route().protocol == zeekagent_models::Protocol::KalibrRouter;
    let leaf = routed && (128..=131).contains(&(ordinal & 255));
    (!routed || ordinal <= 3)
        .then_some(binding)
        .into_iter()
        .chain(binding.dependencies().values().filter(move |_| leaf))
}

impl Gate {
    fn routes(&self, ordinal: u32) -> impl Iterator<Item = &Binding> {
        routes(&self.binding, ordinal)
    }

    fn validate(&self, a: &Access<'_>) -> GateResult<()> {
        if a.invocation.operation_id != self.invocation.operation_id
            || a.invocation.generation != self.invocation.generation
            || a.invocation.session_id != self.invocation.session_id
            || a.invocation.workspace_id != self.invocation.workspace_id
            || !self
                .routes(a.ordinal)
                .any(|allowed| a.binding.fingerprint() == allowed.fingerprint())
            || a.purpose != self.purpose
            || self.proxy_for(a.endpoint)?.as_ref() != a.proxy
        {
            return Err(Denied::Scope);
        }
        Ok(())
    }
}

impl Authority for Gate {
    fn proxy_for(&self, target: &url::Url) -> std::result::Result<Option<url::Url>, Denied> {
        crate::inference::provider_route(target)
    }

    fn observe(&self, r: &Receipt) -> GateResult<()> {
        if r.operation_id != self.invocation.operation_id
            || r.generation != self.invocation.generation
            || !self.routes(r.ordinal).any(|allowed| {
                r.provider_id == allowed.source().id
                    && r.provider_version == allowed.source().version
            })
            || r.purpose != self.purpose
        {
            return Err(Denied::Changed);
        }
        let mut item = self.pending.pending.lock().map_err(|_| Denied::Storage)?;
        if item.is_some() {
            return Err(Denied::Duplicate);
        }
        *item = Some(r.clone());
        Ok(())
    }
    async fn resolve(&self, a: &Access<'_>) -> GateResult<Material> {
        self.validate(a)?;
        let scope = self.scope.clone();
        let mut req = Call::new("resolveModelAccess");
        req.epoch = self.store.epoch().to_owned();
        self.store
            .read(move |db| scope.verify(db, &req))
            .await
            .map_err(refused)?;
        providers::resolve_for_run(&self.store, a, primary_run(&self.scope).cloned())
            .await
            .map_err(|e| match e.status {
                403 | 404 => Denied::Scope,
                409 => Denied::Changed,
                _ => Denied::CredentialUnavailable,
            })
    }

    async fn admit(&self, a: &Access<'_>, revision: u64) -> GateResult<()> {
        self.validate(a)?;
        let workspace = a.invocation.workspace_id.as_deref();
        match &self.scope {
            Scope::Run { .. } => {
                crate::configuration::refresh_resources(&self.store, workspace, None).await
            }
            Scope::Job(job) if job.kind == crate::memory::experience::KIND => {
                crate::configuration::refresh(&self.store, job.payload["source_workspace"].as_str())
                    .await
            }
            Scope::Job(job)
                if matches!(
                    job.kind.as_str(),
                    "session_title" | "memory_extraction" | "workflow_conversion"
                ) =>
            {
                crate::configuration::refresh_resources(&self.store, workspace, None).await
            }
            _ => crate::configuration::refresh(&self.store, workspace).await,
        }
        .map_err(refused)?;
        let scope = self.scope.clone();
        let binding = a.binding.clone();
        let root = self.binding.clone();
        let inv = self.invocation.clone();
        let ordinal = a.ordinal;
        let method = a.method;
        let purpose = a.purpose;
        let digest = format!("sha256:{}", hex::encode(a.request_digest));
        let epoch = self.store.epoch().to_owned();
        let pending = self.pending.clone();
        self.store.write(move|db|{
            let mut req=Call::new("admitModelAccess");
            req.epoch=epoch;
            scope.verify(db,&req)?;
            scope.handoff_route(db,&root)?;
            match &scope {
                Scope::Run{lease,attempt_id,..}=>{
                    crate::configuration::verify_selection(db,&lease.configuration)?;
                    crate::context::summaries::before_request(db,lease,attempt_id)?;
                }
                Scope::Job(job) if matches!(job.kind.as_str(),"session_title"|"memory_extraction"|"workflow_conversion")=>
                    crate::configuration::verify_selection(db,&job.payload["configuration"])?,
                _=>()
            }
            if root.fingerprint()!=binding.fingerprint(){
                let model=root.model_ref().ok_or_else(conflict)?;
                if providers::load_binding(db,inv.workspace_id.as_deref(),&model)?.fingerprint()!=root.fingerprint(){
                    return Err(conflict());
                }
            }
            providers::verify_for_run(db,&binding,inv.workspace_id.as_deref(),purpose,revision,
                primary_run(&scope).map(Arc::as_ref))?;
            pending.verify_prior(db,&inv,&root,&binding,ordinal,revision)?;
            pending.flush(db,&inv)?;
            let owner=scope.owner();
            let current=effects::get(db,&inv.operation_id)?;
            if current["target"]["binding_digest"]!=format!("sha256:{}",hex::encode(root.fingerprint()))
                ||current["normalized_action"]["purpose"]!=purpose_name(purpose)
                ||current["run_id"]!=json!(owner.run())||current["job_id"]!=json!(owner.job())
                ||current["generation"]!=json!(owner.generation()){return Err(conflict());}
            if ordinal==0{
                if current["status"]!="not_started"{return Err(duplicate());}
                effects::start(db,&req,owner,&current)?;
            }else{
                if current["status"]!="running" || !db.prepare_cached(
                    "SELECT 1 FROM zeek_model_requests r JOIN zeek_operations o ON r.operation_id=o.id
                     WHERE o.id=? AND o.claim_token=? AND r.ordinal=0"
                )?.exists(params![inv.operation_id,owner.token()])? {return Err(conflict());}
                if root.fingerprint()!=binding.fingerprint() && !db.prepare_cached(
                    "SELECT 1 FROM zeek_model_requests WHERE operation_id=? AND ordinal=?
                     AND provider_id=? AND provider_version=? AND receipt_json IS NOT NULL"
                )?.exists(params![inv.operation_id,(ordinal&255)-128,root.source().id,root.source().version])?{
                    return Err(conflict());
                }
                if db.prepare_cached(
                    "SELECT 1 FROM zeek_model_requests WHERE operation_id=? AND provider_id=?
                     AND (provider_version<>? OR credential_revision<>?)"
                )?.exists(params![inv.operation_id,binding.source().id,binding.source().version,revision])?{
                    return Err(conflict());
                }
                if ordinal>=256 && !db.prepare_cached(
                    "SELECT 1 FROM zeek_model_requests WHERE operation_id=? AND ordinal=? AND provider_id=?"
                )?.exists(params![inv.operation_id,ordinal&255,binding.source().id])?{return Err(conflict());}
            }
            if db.prepare_cached(
                "INSERT INTO zeek_model_requests(operation_id,ordinal,provider_id,provider_version,
                     request_digest,credential_revision,purpose,method,admitted_at)
                 VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(operation_id,ordinal) DO NOTHING"
            )?.execute(params![inv.operation_id,ordinal,binding.source().id,binding.source().version,digest,revision,
                purpose_name(purpose),method,req.now])?!=1{return Err(duplicate());}
            Ok(())
        }).await.map_err(refused)?;
        *self.pending.pending.lock().map_err(|_| Denied::Storage)? = None;
        Ok(())
    }
}

fn duplicate() -> Error {
    Error::new(
        409,
        "idempotency_conflict",
        "A model request was already admitted.",
    )
}
