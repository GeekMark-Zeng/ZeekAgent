//! Immutable per-path delivery versions, retained assignment identities and
//! selective invalidation. All observations are supplied by the trusted host.
use crate::{CheckScope, Error, ModulePlan, Purpose, Result, TaskContract, digest, nonempty};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
pub struct File {
    pub digest: String,
    pub byte_length: u64,
    #[serde(default)]
    pub executable: bool,
}
pub type Files = BTreeMap<String, File>;
pub type Versions = BTreeMap<String, u64>;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Image {
    pub snapshot_id: String,
    pub capture_config_digest: String,
    pub files: Files,
    pub digest: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source_task_id: Option<String>,
}
impl Image {
    pub fn new(id: &str, capture: &str, files: Files, child: Option<&str>) -> Self {
        Self {
            snapshot_id: id.into(),
            capture_config_digest: capture.into(),
            digest: digest(&json!(files)),
            files,
            source_task_id: child.map(String::from),
        }
    }
    fn matches(&self, now: &Files) -> bool {
        !self.files.is_empty()
            && self.digest == digest(&json!(self.files))
            && self
                .files
                .iter()
                .all(|(path, file)| now.get(path) == Some(file))
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum DeliveryStatus {
    Delivered,
    Accepted,
    Stale,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Delivery {
    pub module_id: String,
    pub version: u64,
    pub snapshot: Image,
    pub dependency_versions: Versions,
    pub status: DeliveryStatus,
    pub summary: String,
    pub publication_key: String,
    pub owner_epoch: Option<u64>,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum CheckStatus {
    Queued,
    Passed,
    Failed,
    Blocked,
    Stale,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Check {
    pub scope_id: String,
    pub fingerprint: String,
    pub snapshot: Image,
    pub module_versions: Versions,
    pub status: CheckStatus,
    pub task_id: Option<String>,
    #[serde(default)]
    pub observed_task_revision: u64,
    pub run_id: String,
    pub report: Option<Value>,
    #[serde(default)]
    pub receipts: Vec<Value>,
    pub attempts: u64,
    pub recovery_context_digest: Option<String>,
    #[serde(default)]
    pub retained_process_ids: Vec<String>,
    #[serde(default)]
    pub policy_blocked: bool,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Pipeline {
    pub plan: ModulePlan,
    pub revision: u64,
    pub baseline_snapshot: Value,
    #[serde(default)]
    pub owners: BTreeMap<String, String>,
    #[serde(default)]
    pub deliveries: BTreeMap<String, Delivery>,
    #[serde(default)]
    pub publication_receipts: BTreeMap<String, Delivery>,
    #[serde(default)]
    pub checks: BTreeMap<String, Check>,
    pub repair_limit: Option<usize>,
    #[serde(default)]
    pub repair_batches: Vec<Value>,
    #[serde(default)]
    pub repair_requests: BTreeMap<String, String>,
}

fn next(n: u64) -> Result<u64> {
    n.checked_add(1).ok_or(Error::Limit)
}

impl Pipeline {
    pub fn configure(plan: ModulePlan, baseline: Value, limit: Option<usize>) -> Result<Self> {
        plan.validate()?;
        if !baseline.is_object() || limit.is_some_and(|n| n > 3) {
            return Err(Error::Contract);
        }
        let mut owners = BTreeMap::new();
        if plan.modules.iter().any(|m| m.owner_key == "main") {
            owners.insert("main".into(), "main".into());
        }
        Ok(Self {
            plan,
            revision: 1,
            baseline_snapshot: baseline,
            owners,
            deliveries: Default::default(),
            publication_receipts: Default::default(),
            checks: Default::default(),
            repair_limit: limit,
            repair_batches: vec![],
            repair_requests: Default::default(),
        })
    }
    pub fn changed(&mut self) -> Result<()> {
        self.revision = next(self.revision)?;
        Ok(())
    }
    pub fn extend(&mut self, plan: ModulePlan, revision: u64) -> Result<()> {
        if self.revision != revision {
            return Err(Error::Stale);
        }
        plan.extends(&self.plan)?;
        let mut invalid = BTreeSet::new();
        for previous in &self.plan.modules {
            let current = plan.module(&previous.id)?;
            if current != previous {
                if current.files != previous.files
                    && current.owner_key != "main"
                    && self.owners.contains_key(&current.owner_key)
                {
                    return Err(Error::Permission);
                }
                invalid.insert(previous.id.clone());
            }
            let local = |scope: &CheckScope| {
                scope.required()
                    && scope.level == "module"
                    && scope.module_ids.contains(&previous.id)
            };
            if plan
                .scopes
                .iter()
                .filter(|s| local(s))
                .any(|s| !self.plan.scopes.contains(s))
            {
                invalid.insert(previous.id.clone());
            }
        }
        if plan.modules.iter().any(|m| m.owner_key == "main") {
            self.owners.insert("main".into(), "main".into());
        }
        for m in &plan.modules {
            if m.owner_key != "main"
                && self.owners.contains_key(&m.owner_key)
                && self.plan.module(&m.id).is_err()
            {
                return Err(Error::Permission);
            }
        }
        self.plan = plan;
        self.invalidate(&invalid)?;
        self.changed()
    }

    pub fn owner_files(&self, owner: &str) -> BTreeSet<&str> {
        self.plan
            .modules
            .iter()
            .filter(|m| m.owner_key == owner)
            .flat_map(|m| m.files.iter().map(String::as_str))
            .collect()
    }
    pub fn bind(&mut self, id: &str, contract: &TaskContract) -> Result<()> {
        contract.validate()?;
        if contract.purpose != Purpose::Implementation {
            return if contract.owner_key.is_none() {
                Ok(())
            } else {
                Err(Error::Permission)
            };
        }
        let Some(owner) = contract.owner_key.as_ref() else {
            if self.plan.modules.iter().any(|m| {
                m.files.iter().any(|p| {
                    contract
                        .writable_paths
                        .iter()
                        .any(|w| crate::intersects(w, p))
                })
            }) {
                return Err(Error::Conflict);
            }
            return Ok(());
        };
        if owner == "main"
            || self.owner_files(owner)
                != contract.writable_paths.iter().map(String::as_str).collect()
        {
            return Err(Error::Permission);
        }
        if let Some(prior) = self.owners.get(owner) {
            return if prior == id {
                Ok(())
            } else {
                Err(Error::Conflict)
            };
        }
        if self.owners.values().any(|other| other == id) {
            return Err(Error::Conflict);
        }
        self.owners.insert(owner.clone(), id.into());
        self.changed()
    }
    pub fn owner_inputs(&self, owner: &str) -> Result<Option<Versions>> {
        let keys = self
            .plan
            .modules
            .iter()
            .filter(|m| m.owner_key == owner)
            .map(|m| m.id.clone())
            .collect::<Vec<_>>();
        if keys.is_empty() {
            return Err(Error::Contract);
        }
        let mut ready = Versions::new();
        for id in self.plan.prerequisites(&keys)? {
            if self.plan.module(&id)?.owner_key == owner {
                continue;
            }
            let Some(d) = self
                .deliveries
                .get(&id)
                .filter(|d| d.status == DeliveryStatus::Accepted)
            else {
                return Ok(None);
            };
            ready.insert(id, d.version);
        }
        Ok(Some(ready))
    }
    fn invalidate(&mut self, roots: &BTreeSet<String>) -> Result<()> {
        if roots.is_empty() {
            return Ok(());
        }
        let invalid = self.plan.affected(roots)?;
        for id in &invalid {
            if let Some(current) = self.deliveries.get_mut(id) {
                current.status = DeliveryStatus::Stale;
            }
        }
        for scope in &self.plan.scopes {
            if let Some(record) = self.checks.get_mut(&scope.id)
                && !self.plan.closure(scope)?.is_disjoint(&invalid)
            {
                record.status = CheckStatus::Stale;
            }
        }
        Ok(())
    }
    pub fn reconcile(&mut self, files: &Files) -> Result<bool> {
        let mut changed = false;
        let mut stale = BTreeSet::new();
        for (name, item) in &self.deliveries {
            if item.status == DeliveryStatus::Stale {
                continue;
            }
            let expected = self.delivery_inputs(name)?;
            if !item.snapshot.matches(files)
                || item.snapshot.files.keys().collect::<BTreeSet<_>>()
                    != expected.iter().collect::<BTreeSet<_>>()
                || !self.current_dependencies(item)?
            {
                stale.insert(name.clone());
            }
        }
        if !stale.is_empty() {
            self.invalidate(&stale)?;
            changed = true;
        }
        for record in self.checks.values_mut() {
            if record.status != CheckStatus::Stale && !record.snapshot.matches(files) {
                record.status = CheckStatus::Stale;
                changed = true;
            }
        }
        if changed {
            self.changed()?;
        }
        Ok(changed)
    }
    pub fn delivery_inputs(&self, id: &str) -> Result<BTreeSet<String>> {
        let module = self.plan.module(id)?;
        let mut files = module.files.iter().cloned().collect::<BTreeSet<_>>();
        for scope in self
            .plan
            .scopes
            .iter()
            .filter(|s| s.level == "module" && s.required() && s.module_ids[0] == id)
        {
            files.extend(scope.input_paths.iter().cloned());
        }
        Ok(files)
    }
    fn dependencies(&self, id: &str) -> Result<Versions> {
        let mut required = Versions::new();
        for key in self.plan.prerequisites(&[id.into()])? {
            let d = self
                .deliveries
                .get(&key)
                .filter(|d| d.status == DeliveryStatus::Accepted)
                .ok_or(Error::Dependency)?;
            required.insert(key, d.version);
        }
        Ok(required)
    }
    fn current_dependencies(&self, item: &Delivery) -> Result<bool> {
        match self.dependencies(&item.module_id) {
            Err(Error::Dependency) => Ok(false),
            Err(e) => Err(e),
            Ok(versions) => Ok(versions == item.dependency_versions),
        }
    }
    pub fn publish(
        &mut self,
        id: &str,
        summary: &str,
        image: Image,
        key: &str,
        owner: &str,
        epoch: Option<u64>,
    ) -> Result<Delivery> {
        let module = self.plan.module(id)?;
        if !nonempty(summary, 32_768)
            || !nonempty(key, 512)
            || self.owners.get(&module.owner_key).map(String::as_str) != Some(owner)
            || image.files.keys().cloned().collect::<BTreeSet<_>>() != self.delivery_inputs(id)?
            || image.digest != digest(&json!(image.files))
        {
            return Err(Error::Permission);
        }
        if let Some(prior) = self.publication_receipts.get(key) {
            return if prior.module_id == id
                && prior.summary == summary
                && prior.owner_epoch == epoch
            {
                Ok(prior.clone())
            } else {
                Err(Error::Conflict)
            };
        }
        if self.publication_receipts.len() >= 1024 {
            return Err(Error::Limit);
        }
        let version = next(self.deliveries.get(id).map(|d| d.version).unwrap_or(0))?;
        let next = Delivery {
            module_id: id.into(),
            version,
            snapshot: image,
            dependency_versions: self.dependencies(id)?,
            status: DeliveryStatus::Delivered,
            summary: summary.into(),
            publication_key: key.into(),
            owner_epoch: epoch,
        };
        self.invalidate(&BTreeSet::from([id.into()]))?;
        self.deliveries.insert(id.into(), next.clone());
        self.publication_receipts.insert(key.into(), next.clone());
        self.changed()?;
        Ok(next)
    }
    pub fn scope_versions(&self, scope: &CheckScope) -> Result<Option<Versions>> {
        let mut current = Versions::new();
        for id in self.plan.closure(scope)? {
            let Some(v) = self.deliveries.get(&id) else {
                return Ok(None);
            };
            if v.status == DeliveryStatus::Stale
                || !self.current_dependencies(v)?
                || (scope.level != "module" || !scope.module_ids.contains(&id))
                    && v.status != DeliveryStatus::Accepted
            {
                return Ok(None);
            }
            current.insert(id, v.version);
        }
        Ok(Some(current))
    }
    fn satisfied(&self, scope: &CheckScope) -> Result<bool> {
        let Some(proof) = self.checks.get(&scope.id) else {
            return Ok(false);
        };
        Ok(proof.status == CheckStatus::Passed
            && !proof.policy_blocked
            && !proof.receipts.is_empty()
            && self.scope_versions(scope)?.as_ref() == Some(&proof.module_versions))
    }
    pub fn require_local(&self, id: &str, version: u64) -> Result<()> {
        let current = self.deliveries.get(id).ok_or(Error::State)?;
        if current.status == DeliveryStatus::Stale
            || current.version != version
            || !self.current_dependencies(current)?
        {
            return Err(Error::Stale);
        }
        for scope in self
            .plan
            .scopes
            .iter()
            .filter(|s| s.required() && s.level == "module" && s.module_ids[0] == id)
        {
            if !self.satisfied(scope)? {
                return Err(Error::State);
            }
        }
        Ok(())
    }
    pub fn accept(&mut self, id: &str, version: u64) -> Result<Delivery> {
        self.require_local(id, version)?;
        let d = self.deliveries.get_mut(id).ok_or(Error::State)?;
        let changed = d.status != DeliveryStatus::Accepted;
        d.status = DeliveryStatus::Accepted;
        let result = d.clone();
        if changed {
            self.changed()?;
        }
        Ok(result)
    }
    pub fn complete(&self) -> Result<bool> {
        if !self.plan.coverage().empty()
            || self.plan.modules.iter().any(|m| {
                !self
                    .deliveries
                    .get(&m.id)
                    .is_some_and(|d| d.status == DeliveryStatus::Accepted)
            })
        {
            return Ok(false);
        }
        for scope in self.plan.scopes.iter().filter(|s| s.required()) {
            if !self.satisfied(scope)? {
                return Ok(false);
            }
        }
        Ok(true)
    }

    pub fn repair(
        &mut self,
        key: &str,
        batch: &str,
        ids: &[String],
        feedback: &str,
    ) -> Result<BTreeSet<String>> {
        if !nonempty(key, 512)
            || !nonempty(batch, 512)
            || !nonempty(feedback, 16384)
            || ids.is_empty()
            || ids.len() > 64
            || ids.iter().collect::<BTreeSet<_>>().len() != ids.len()
        {
            return Err(Error::Contract);
        }
        if self
            .repair_limit
            .is_some_and(|n| self.repair_batches.len() >= n)
            || self.repair_requests.len() >= 1024
        {
            return Err(Error::Limit);
        }
        if self.repair_requests.contains_key(key) {
            return Err(Error::Conflict);
        }
        let mut checks = BTreeMap::new();
        let mut owners = BTreeSet::new();
        for id in ids {
            let module = self.plan.module(id)?;
            owners.insert(
                self.owners
                    .get(&module.owner_key)
                    .ok_or(Error::State)?
                    .clone(),
            );
            let mut affected = false;
            for scope in self.plan.scopes.iter().filter(|s| s.required()) {
                if let Some(check) = self.checks.get(&scope.id)
                    && matches!(check.status, CheckStatus::Failed | CheckStatus::Blocked)
                    && !check.policy_blocked
                    && self.plan.closure(scope)?.contains(id)
                    && self.scope_versions(scope)?.as_ref() == Some(&check.module_versions)
                {
                    checks.insert(scope.id.clone(), check.fingerprint.clone());
                    affected = true;
                }
            }
            if !affected {
                return Err(Error::Dependency);
            }
        }
        let fingerprint = digest(&json!([checks, ids]));
        if self
            .repair_batches
            .iter()
            .any(|b| b["fingerprint"] == fingerprint)
        {
            return Err(Error::Conflict);
        }
        self.repair_batches.push(
            json!({"id":batch,"module_ids":ids,"scope_ids":checks.keys().collect::<Vec<_>>(),
            "feedback":feedback,"fingerprint":fingerprint,"issue_fingerprint":fingerprint,
            "check_fingerprints":checks,"dispatched":owners}),
        );
        self.repair_requests.insert(key.into(), batch.into());
        self.invalidate(&ids.iter().cloned().collect())?;
        self.changed()?;
        Ok(owners)
    }
}
