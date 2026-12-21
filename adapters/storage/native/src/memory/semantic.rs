//! Only an explicitly configured user provider may see semantic search data.
//! All candidates carry versioned identities; an embedding is never a fact.
use super::*;
use crate::{execution, inference, providers};
use std::sync::Mutex;
use zeekagent_kernel::JobLease;
use zeekagent_memory::cosine;
use zeekagent_models::{
    Binding, Usage,
    client::{
        Access, Authority, Cancellation, Client, ClientOptions, Denied, Invocation, Material,
        Outcome, Purpose, Receipt,
    },
};

pub(super) fn unavailable() -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        "The selected semantic memory index is unavailable.",
    )
}

pub(super) fn selected(db: &Connection, retrieval: bool) -> Result<Option<Binding>> {
    let settings = settings::read(db)?;
    let memory = &settings["memory"];
    if retrieval && memory["retrieval_enabled"] != true {
        return Ok(None);
    }
    memory["embedding_provider_ref"]
        .as_str()
        .map(|name| providers::load_embedding(db, name))
        .transpose()
}

pub(super) fn signature(binding: &Binding) -> String {
    hex::encode(binding.fingerprint())
}

pub(super) fn sources(db: &Connection, scope: &Scope) -> Result<Vec<Value>> {
    let mut stmt=db.prepare_cached(
        "SELECT id,version FROM zeek_memory_catalog WHERE scope=? AND scope_id=? AND status='active' AND deleted=0
            ORDER BY id")?;
    let rows = stmt.query_map(params![scope.kind, scope.id], |r| {
        Ok(json!([r.get::<_, String>(0)?, r.get::<_, i64>(1)?]))
    })?;
    Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
}

#[derive(Clone)]
pub(super) struct Entry {
    pub(super) id: String,
    pub(super) version: i64,
    pub(super) text: String,
}

impl Entry {
    pub(super) fn matches(&self, db: &Connection, scope: &Scope) -> Result<bool> {
        match facts::current(db, &self.id, false, false) {
            Ok((actual, item)) => Ok(scope == &actual
                && item["version"] == self.version
                && item["status"] == "active"
                && item["content"] == self.text),
            Err(e) if e.status == 404 => Ok(false),
            Err(e) => Err(e),
        }
    }
}

#[derive(Clone)]
pub(crate) struct Batch {
    pub(super) scope: Scope,
    pub(super) target: Binding,
    pub(super) entries: Vec<Entry>,
    pub(crate) job: Option<Arc<JobLease>>,
}

impl Batch {
    pub(crate) fn texts(&self) -> Vec<String> {
        self.entries.iter().map(|e| e.text.clone()).collect()
    }
    pub(crate) fn validate(&self, db: &Connection) -> Result<()> {
        let binding = selected(db, false)?.ok_or_else(unavailable)?;
        if binding.fingerprint() != self.target.fingerprint() {
            return Err(conflict());
        }
        if let Some(job) = &self.job {
            if job.kind != "index_rebuild"
                || job.payload["index_name"] != "memory_semantic"
                || job.payload["fingerprint"] != signature(&binding)
                || job.payload["provider_id"] != binding.source().id
                || Scope::from_request(db, &job.payload, true)? != self.scope
            {
                return Err(conflict());
            }
            let mut req = Call::new("checkMemoryIndex");
            req.epoch = job.epoch.clone();
            execution::validate_job_lease(db, &req, job)?;
        }
        if self.scope.kind == "workspace" {
            Scope::load(db, Some("workspace"), Some(&self.scope.id), None, false)?;
        } else if user(db)? != self.scope.id || self.scope.kind != "user" {
            return Err(denied());
        }
        for entry in &self.entries {
            if !entry.matches(db, &self.scope)? {
                return Err(conflict());
            }
        }
        Ok(())
    }

    pub(crate) fn persist(&self, db: &Connection, vectors: &[Vec<f64>]) -> Result<()> {
        self.validate(db)?;
        if self.entries.len() != vectors.len() {
            return Err(unavailable());
        }
        let mut insert=db.prepare_cached("INSERT INTO zeek_memory_embeddings(id,version,binding,embedding)
            VALUES(?,?,?,?) ON CONFLICT(id,binding) DO UPDATE SET version=excluded.version,embedding=excluded.embedding")?;
        let signature = signature(&self.target);
        for (entry, vector) in self.entries.iter().zip(vectors) {
            cosine(vector, vector).map_err(|_| unavailable())?;
            insert.execute(params![
                entry.id,
                entry.version,
                signature,
                serde_json::to_string(vector)?
            ])?;
        }
        Ok(())
    }
}

struct Query<'a> {
    store: &'a Store,
    work: Batch,
    invocation: Invocation,
    receipt: Mutex<Option<Receipt>>,
}
type AccessResult<T> = std::result::Result<T, Denied>;

impl Query<'_> {
    fn check(&self, a: &Access<'_>) -> AccessResult<()> {
        if a.binding.fingerprint() != self.work.target.fingerprint()
            || a.invocation.operation_id != self.invocation.operation_id
            || a.invocation.generation != 1
            || a.ordinal != 0
            || a.invocation.workspace_id.is_some()
            || a.invocation.session_id.is_some()
            || a.purpose != Purpose::Embedding
            || a.method != "POST"
            || a.proxy.is_some()
        {
            return Err(Denied::Scope);
        }
        Ok(())
    }
}

impl Authority for Query<'_> {
    async fn resolve(&self, a: &Access<'_>) -> AccessResult<Material> {
        self.check(a)?;
        providers::resolve_credential(self.store, a)
            .await
            .map_err(|_| Denied::CredentialUnavailable)
    }
    async fn admit(&self, a: &Access<'_>, revision: u64) -> AccessResult<()> {
        self.check(a)?;
        crate::configuration::refresh(self.store, None)
            .await
            .map_err(|_| Denied::Changed)?;
        let work = self.work.clone();
        let id = self.invocation.operation_id.clone();
        let request_digest = format!("sha256:{}", hex::encode(a.request_digest));
        let epoch = self.store.epoch().to_string();
        self.store.write(move|db|{
            work.validate(db)?;
            providers::verify_access(db,&work.target,None,Purpose::Embedding,revision)?;
            let identity=digest(&json!([work.scope.kind,work.scope.id]))?;
            let modified=db.execute("INSERT INTO zeek_memory_queries(id,epoch,scope_digest,binding,credential_revision,
                request_digest,admitted_at,status) VALUES(?,?,?,?,?,?,?,'unknown') ON CONFLICT(id) DO NOTHING",
                params![id,epoch,identity,signature(&work.target),revision,request_digest,crate::utc_now()])?;
            if modified!=1{return Err(conflict())}
            Ok(())
        }).await.map_err(|_|Denied::Changed)
    }
    fn observe(&self, r: &Receipt) -> AccessResult<()> {
        if r.operation_id != self.invocation.operation_id
            || r.ordinal != 0
            || r.generation != 1
            || r.provider_id != self.work.target.source().id
            || r.provider_version != self.work.target.source().version
            || r.purpose != Purpose::Embedding
        {
            return Err(Denied::Changed);
        }
        let mut pending = self.receipt.lock().map_err(|_| Denied::Storage)?;
        if pending.is_some() {
            return Err(Denied::Duplicate);
        }
        *pending = Some(r.clone());
        Ok(())
    }
}

async fn exchange(
    store: &Store,
    work: Batch,
    query: Option<String>,
    cancel: &Cancellation,
) -> Result<(Vec<Vec<f64>>, Usage)> {
    let mut inputs = work.texts();
    let querying = query.is_some();
    if let Some(text) = query {
        inputs.push(text)
    }
    let invocation = Invocation {
        operation_id: new_id("memory_query"),
        generation: 1,
        session_id: None,
        workspace_id: None,
    };
    let gate = Query {
        store,
        work: work.clone(),
        invocation: invocation.clone(),
        receipt: Mutex::default(),
    };
    let client = Client::open(work.target.clone(), &gate, ClientOptions::default())
        .map_err(|_| unavailable())?;
    let result = client.embed(&invocation, &inputs, cancel).await;
    let receipt = gate.receipt.into_inner().map_err(|_| unavailable())?;
    let status = match &result {
        Ok(_) => "succeeded",
        Err(e) if e.outcome == Outcome::Unknown => return Err(Error::outstanding()),
        Err(e) if e.outcome == Outcome::NotSent => return Err(unavailable()),
        Err(_) => "failed",
    };
    let usage = result.as_ref().ok().map(|v| inference::usage(&v.usage));
    let current = crate::configuration::refresh(store, None).await.is_ok() && !cancel.cancelled();
    let Some(receipt) = receipt else {
        return Err(unavailable());
    };
    let authorized=store.write(move|db|{
        let revision:u64=db.query_row("UPDATE zeek_memory_queries SET status=?1,response_digest=?2,usage_json=?3
            WHERE id=?4 AND request_digest=?5 AND binding=?6 AND status='unknown' RETURNING credential_revision",
            params![status,receipt.response_digest,usage.map(|v|v.to_string()),invocation.operation_id,
                receipt.request_digest,signature(&work.target)],|r|r.get(0))?;
        if !current||work.validate(db).is_err()
            ||providers::verify_access(db,&work.target,None,Purpose::Embedding,revision).is_err(){return Ok(None)}
        if let Ok(result)=&result{
            let count=result.vectors.len().checked_sub(usize::from(querying)).ok_or_else(conflict)?;
            if count>0{work.persist(db,&result.vectors[..count])?;}
        }
        Ok(Some(result))
    }).await?;
    let reply = authorized
        .ok_or_else(unavailable)?
        .map_err(|_| unavailable())?;
    Ok((reply.vectors, reply.usage))
}

pub(super) fn usage(values: &[Usage]) -> Value {
    if values.is_empty() {
        return json!({"estimated":false,"source":"unavailable"});
    }
    let mut result = json!({"estimated":false,"source":"unavailable"});
    for name in [
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "cache_read_tokens",
        "cache_creation_tokens",
        "reasoning_tokens",
    ] {
        let sum = values.iter().try_fold(0u64, |count, v| {
            count.checked_add(inference::usage(v)[name].as_u64()?)
        });
        if let Some(value) = sum {
            result[name] = json!(value);
            result["source"] = json!("provider");
        }
    }
    result
}

pub(super) async fn search(store: &Arc<Store>, req: Call) -> Result<Reply> {
    validate_api("MemorySearch", &req.body)?;
    if req.body["mode"] == "keyword" {
        return store.read(move |db| recall::search(db, &req)).await;
    }
    crate::configuration::refresh(store, None).await?;
    let (req,work)=store.read(move|db|{
        let owner=Scope::from_request(db,&req.body,false)?;
        let Some(target)=selected(db,false)? else{return Ok((req,None))};
        let signature=signature(&target);
        let mut missing=vec![];
        let mut active=vec![];
        for pair in sources(db,&owner)?{
            let id=pair[0].as_str().ok_or_else(conflict)?;
            let value=match facts::current(db,id,false,false){
                Ok((_,v))=>v,Err(e) if e.status==404=>continue,Err(e)=>return Err(e)
            };
            let entry=Entry{id:id.into(),version:facts::version(&value)?,text:field(&value,"content")?.into()};
            if !db.prepare_cached("SELECT 1 FROM zeek_memory_embeddings WHERE id=? AND version=? AND binding=?")?
                .exists(params![entry.id,entry.version,signature])?{missing.push(entry.clone())}
            active.push(entry);
        }
        Ok((req,Some((owner,target,missing,active))))
    }).await?;
    let Some((scope, target, missing, active)) = work else {
        return store.read(move |db| recall::search(db, &req)).await;
    };
    if active.is_empty() {
        return Ok(Reply::json(
            200,
            json!({"mode":"semantic","items":[],"diagnostics":[],"usage":usage(&[])}),
        ));
    }
    let capacity = store.memory_capacity.get().ok_or_else(unavailable)?;
    let cancel = Cancellation::new();
    let mut costs = vec![];
    for rows in missing.chunks(32) {
        let work = Batch {
            scope: scope.clone(),
            target: target.clone(),
            entries: rows.to_vec(),
            job: None,
        };
        let _slot = capacity.acquire().await.map_err(|_| unavailable())?;
        let (_, cost) = exchange(store, work, None, &cancel).await?;
        costs.push(cost)
    }
    let work = Batch {
        scope: scope.clone(),
        target: target.clone(),
        entries: vec![],
        job: None,
    };
    let (vectors, cost) = {
        let _slot = capacity.acquire().await.map_err(|_| unavailable())?;
        exchange(
            store,
            work,
            Some(field(&req.body, "query")?.to_string()),
            &cancel,
        )
        .await?
    };
    costs.push(cost);
    let query = vectors.into_iter().next().ok_or_else(unavailable)?;
    let size = req.body["limit"].as_u64().unwrap_or(5) as usize;
    store.read(move|db|{
        let binding=signature(&target);
        if selected(db,false)?.is_none_or(|b|signature(&b)!=binding){return Err(conflict())}
        let mut hits=vec![];
        let mut q=db.prepare_cached("SELECT embedding FROM zeek_memory_embeddings WHERE id=? AND version=? AND binding=?")?;
        for entry in active{
            if !entry.matches(db,&scope)?{continue}
            let raw:String=q.query_row(params![entry.id,entry.version,binding],|r|r.get(0))?;
            let vector:Vec<f64>=serde_json::from_str(&raw)?;
            let score=cosine(&query,&vector).map_err(|_|unavailable())?;
            hits.push((score,entry.id));
        }
        hits.sort_by(|a,b|b.0.total_cmp(&a.0).then_with(||a.1.cmp(&b.1)));
        let mut seen=BTreeSet::new();
        let mut items=vec![];
        for (score,id) in hits{
            let (_,item)=facts::current(db,&id,false,false)?;
            if !seen.insert(field(&item,"content")?.to_string()){continue}
            items.push(json!({"score":score,"memory":item}));
            if items.len()==size{break}
        }
        Ok(Reply::json(200,json!({"mode":"semantic","items":items,"usage":usage(&costs),"diagnostics":[]})))
    }).await
}
