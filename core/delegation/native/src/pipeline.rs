//! A delivery graph is a declaration, not a capability or a verification
//! receipt. Runtime relationships may cycle. Build prerequisites may not.
use crate::{Error, Result, leaf, nonempty};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Serialize, Deserialize, Debug, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Module {
    pub id: String,
    pub owner_key: String,
    pub objective: String,
    pub files: Vec<String>,
    pub acceptance_criteria: Vec<String>,
    #[serde(default)]
    pub depends_on: Vec<String>,
    #[serde(default)]
    pub dependency_notes: String,
    #[serde(default)]
    pub interface_contract: String,
    pub parallel_notes: String,
}

#[derive(Clone, Serialize, Deserialize, Debug, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Relationship {
    pub id: String,
    pub source: String,
    pub target: String,
    pub kind: String,
    pub contract: String,
}

#[derive(Clone, Serialize, Deserialize, Debug, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct CheckScope {
    pub id: String,
    pub level: String,
    pub module_ids: Vec<String>,
    #[serde(default)]
    pub requirement_ids: Vec<String>,
    #[serde(default)]
    pub relationship_ids: Vec<String>,
    #[serde(default)]
    pub input_paths: Vec<String>,
    pub check: Value,
}

impl CheckScope {
    pub fn enabled(&self) -> bool {
        self.check["enabled"] != false
    }
    pub fn required(&self) -> bool {
        self.enabled() && self.check["required"] != false
    }
}

#[derive(Clone, Serialize, Deserialize, Debug, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ModulePlan {
    pub design_summary: String,
    pub requirements: BTreeMap<String, String>,
    pub modules: Vec<Module>,
    #[serde(default)]
    pub relationships: Vec<Relationship>,
    #[serde(default)]
    pub scopes: Vec<CheckScope>,
    #[serde(default)]
    pub non_goals: Vec<String>,
}

fn id(name: &str) -> bool {
    (1..=64).contains(&name.len())
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
}
fn valid_keys(keys: &[String], max: usize) -> bool {
    keys.len() <= max
        && keys.iter().all(|v| id(v))
        && keys.iter().collect::<BTreeSet<_>>().len() == keys.len()
}
fn folded(path: &str) -> Result<String> {
    leaf(path)?;
    if !nonempty(path, 4096) || path.contains(['*', '?', '[', ']']) {
        return Err(Error::Path);
    }
    Ok(path.to_uppercase().to_lowercase())
}
fn files(paths: &[String], max: usize) -> Result<()> {
    if paths.len() > max {
        return Err(Error::Limit);
    }
    let mut seen = BTreeSet::new();
    for path in paths {
        if !seen.insert(folded(path)?) {
            return Err(Error::Conflict);
        }
    }
    Ok(())
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct CoverageGaps {
    pub modules: BTreeSet<String>,
    pub requirements: BTreeSet<String>,
    pub relationships: BTreeSet<String>,
}
impl CoverageGaps {
    pub fn empty(&self) -> bool {
        self.modules.is_empty() && self.requirements.is_empty() && self.relationships.is_empty()
    }
}

impl ModulePlan {
    pub fn module(&self, key: &str) -> Result<&Module> {
        self.modules
            .iter()
            .find(|v| v.id == key)
            .ok_or(Error::Dependency)
    }
    pub fn scope(&self, key: &str) -> Result<&CheckScope> {
        self.scopes
            .iter()
            .find(|v| v.id == key)
            .ok_or(Error::Dependency)
    }
    pub fn validate(&self) -> Result<()> {
        if !nonempty(&self.design_summary, 4096)
            || !(1..=64).contains(&self.requirements.len())
            || self
                .requirements
                .iter()
                .any(|(k, v)| !id(k) || !nonempty(v, 4096))
            || !(1..=64).contains(&self.modules.len())
            || self.scopes.len() > 128
            || self.relationships.len() > 128
            || self.non_goals.len() > 64
            || self.non_goals.iter().any(|v| !nonempty(v, 4096))
        {
            return Err(Error::Contract);
        }
        let mut ownership = BTreeMap::new();
        let mut ids = BTreeSet::new();
        for module in &self.modules {
            if !id(&module.id)
                || !id(&module.owner_key)
                || !ids.insert(module.id.clone())
                || module.files.is_empty()
                || !nonempty(&module.objective, 4096)
                || !nonempty(&module.parallel_notes, 4096)
                || !(1..=64).contains(&module.acceptance_criteria.len())
                || module
                    .acceptance_criteria
                    .iter()
                    .any(|v| !nonempty(v, 4096))
                || !valid_keys(&module.depends_on, 64)
                || !module.depends_on.is_empty() && !nonempty(&module.dependency_notes, 4096)
                || module.dependency_notes.chars().count() > 4096
                || module.interface_contract.chars().count() > 4096
            {
                return Err(Error::Contract);
            }
            files(&module.files, 256)?;
            for file in &module.files {
                let prior = ownership.insert(folded(file)?, (&module.owner_key, file));
                if prior.is_some_and(|(owner, path)| owner != &module.owner_key || path != file) {
                    return Err(Error::Conflict);
                }
            }
        }
        for path in ownership.keys() {
            if path
                .match_indices('/')
                .any(|(end, _)| ownership.contains_key(&path[..end]))
            {
                return Err(Error::Conflict);
            }
        }
        let mut edges = BTreeSet::new();
        for link in &self.relationships {
            if !id(&link.id)
                || link.source == link.target
                || !edges.insert(&link.id)
                || !matches!(link.kind.as_str(), "call" | "data" | "shared_state")
                || !nonempty(&link.contract, 4096)
                || !ids.contains(&link.source)
                || !ids.contains(&link.target)
            {
                return Err(Error::Dependency);
            }
        }
        let mut labels = BTreeSet::new();
        let mut checks = BTreeSet::new();
        for scope in &self.scopes {
            let check = &scope.check;
            let name = check["name"].as_str().ok_or(Error::Contract)?;
            if !id(&scope.id)
                || !labels.insert(&scope.id)
                || !id(name)
                || !checks.insert(name)
                || !matches!(check["stage"].as_str(), Some("test" | "lint" | "review"))
                || !check["instructions"]
                    .as_str()
                    .is_some_and(|v| nonempty(v, 32768))
                || !check["enabled"].is_null() && !check["enabled"].is_boolean()
                || !check["required"].is_null() && !check["required"].is_boolean()
                || !check["requires_process"].is_null() && !check["requires_process"].is_boolean()
                || !matches!(scope.level.as_str(), "module" | "group" | "overall")
                || scope.module_ids.is_empty()
                || !valid_keys(&scope.module_ids, 64)
                || !valid_keys(&scope.requirement_ids, 64)
                || !valid_keys(&scope.relationship_ids, 64)
                || scope.level == "module" && scope.module_ids.len() != 1
                || scope.level == "group" && scope.module_ids.len() < 2
                || scope.module_ids.iter().any(|k| !ids.contains(k))
                || scope
                    .requirement_ids
                    .iter()
                    .any(|k| !self.requirements.contains_key(k))
            {
                return Err(Error::Contract);
            }
            for edge in &scope.relationship_ids {
                let relation = self
                    .relationships
                    .iter()
                    .find(|v| v.id == *edge)
                    .ok_or(Error::Dependency)?;
                if !scope.module_ids.contains(&relation.source)
                    || !scope.module_ids.contains(&relation.target)
                {
                    return Err(Error::Dependency);
                }
            }
            files(&scope.input_paths, 1024)?;
            match check["executor"].as_str().unwrap_or("worker") {
                "command" if check["command"].is_object() && check["template_ref"].is_null() => {}
                "worker" if check["command"].is_null() => {}
                _ => return Err(Error::Contract),
            }
        }
        // Local tests can depend on another module's declared file, even if
        // the plan didn't name the serial dependency directly.
        let mut resolved = BTreeSet::new();
        while resolved.len() < ids.len() {
            let mut progress = false;
            for module in &self.modules {
                if !resolved.contains(&module.id) && self.direct(module).is_subset(&resolved) {
                    resolved.insert(module.id.clone());
                    progress = true;
                }
            }
            if !progress {
                return Err(Error::Dependency);
            }
        }
        Ok(())
    }
    fn direct(&self, module: &Module) -> BTreeSet<String> {
        let mut deps = module.depends_on.iter().cloned().collect::<BTreeSet<_>>();
        for scope in self
            .scopes
            .iter()
            .filter(|s| s.required() && s.level == "module" && s.module_ids.contains(&module.id))
        {
            for other in &self.modules {
                if other.id != module.id
                    && other.owner_key != module.owner_key
                    && other.files.iter().any(|p| scope.input_paths.contains(p))
                {
                    deps.insert(other.id.clone());
                }
            }
        }
        deps
    }
    pub fn prerequisites(&self, roots: &[String]) -> Result<BTreeSet<String>> {
        let mut todo = roots.to_vec();
        let mut result = BTreeSet::new();
        while let Some(key) = todo.pop() {
            for dep in self.direct(self.module(&key)?) {
                if result.insert(dep.clone()) {
                    todo.push(dep)
                }
            }
        }
        Ok(result)
    }
    pub fn coverage(&self) -> CoverageGaps {
        let mut gaps = CoverageGaps {
            modules: self.modules.iter().map(|v| v.id.clone()).collect(),
            requirements: self.requirements.keys().cloned().collect(),
            relationships: self.relationships.iter().map(|v| v.id.clone()).collect(),
        };
        for scope in self.scopes.iter().filter(|s| s.required()) {
            for value in &scope.module_ids {
                gaps.modules.remove(value);
            }
            for value in &scope.requirement_ids {
                gaps.requirements.remove(value);
            }
            for value in &scope.relationship_ids {
                gaps.relationships.remove(value);
            }
        }
        gaps
    }
    pub fn closure(&self, scope: &CheckScope) -> Result<BTreeSet<String>> {
        let mut roots = scope.module_ids.clone();
        for other in &self.modules {
            if other.files.iter().any(|p| scope.input_paths.contains(p))
                && !roots.contains(&other.id)
            {
                roots.push(other.id.clone());
            }
        }
        let mut ids = self.prerequisites(&roots)?;
        ids.extend(roots);
        Ok(ids)
    }
    pub fn paths(&self, scope: &CheckScope) -> Result<BTreeSet<String>> {
        let mut closed = scope.input_paths.iter().cloned().collect::<BTreeSet<_>>();
        for module in self.closure(scope)? {
            closed.extend(self.module(&module)?.files.iter().cloned())
        }
        Ok(closed)
    }
    /// Already-approved requirements and owners survive incremental design.
    /// A new requirement can add obligations, never withdraw an existing one.
    pub fn extends(&self, before: &Self) -> Result<()> {
        self.validate()?;
        if before
            .requirements
            .iter()
            .any(|(k, v)| self.requirements.get(k) != Some(v))
            || before.non_goals.iter().any(|v| !self.non_goals.contains(v))
            || before
                .relationships
                .iter()
                .any(|r| !self.relationships.contains(r))
        {
            return Err(Error::Permission);
        }
        for prior in &before.modules {
            let now = self.module(&prior.id)?;
            if prior.owner_key != now.owner_key
                || prior.objective != now.objective
                || prior.files.iter().any(|p| !now.files.contains(p))
                || prior
                    .acceptance_criteria
                    .iter()
                    .any(|c| !now.acceptance_criteria.contains(c))
                || prior.depends_on.iter().any(|d| !now.depends_on.contains(d))
            {
                return Err(Error::Permission);
            }
        }
        for prior in before.scopes.iter().filter(|s| s.required()) {
            if self.scope(&prior.id)? != prior {
                return Err(Error::Permission);
            }
        }
        Ok(())
    }
    pub fn affected(&self, changed: &BTreeSet<String>) -> Result<BTreeSet<String>> {
        let mut result = changed.clone();
        for module in &self.modules {
            let own = std::slice::from_ref(&module.id);
            if !self.prerequisites(own)?.is_disjoint(changed) {
                result.insert(module.id.clone());
            }
        }
        Ok(result)
    }
}
