//! Durable assignments contain a bounded intent and a frozen capability
//! intersection. Display text never grants access to a file or an artifact.
use crate::{Error, Result, Target, digest, leaf, nonempty};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use zeekagent_security::{FileEffect, FileScope, PermissionLevel, WriteAllowance};

#[derive(Clone, Copy, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Purpose {
    Analysis,
    Implementation,
    Verification,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Ord, PartialOrd, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Capability {
    FileRead,
    FileEdit,
    Validation,
    WebRead,
    ArtifactRead,
    SkillRead,
}

impl Capability {
    fn tools(self) -> &'static [&'static str] {
        match self {
            Self::FileRead => &[
                "read_file",
                "list_directory",
                "search_content",
                "search_files",
                "git_status",
                "git_diff",
                "git_log",
            ],
            Self::FileEdit => &["write_file", "edit_file", "delete_file"],
            Self::Validation => &[
                "run_validation",
                "run_browser",
                "get_process",
                "stop_process",
            ],
            Self::WebRead => &["web_search", "web_fetch"],
            Self::ArtifactRead => &["read_artifact"],
            Self::SkillRead => &["use_skill"],
        }
    }
    fn entry(self) -> &'static [&'static str] {
        match self {
            Self::FileEdit => &["write_file", "edit_file", "delete_file"],
            Self::Validation => &["run_validation", "run_browser"],
            _ => self.tools(),
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct TaskContract {
    pub title: String,
    pub purpose: Purpose,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub role_brief: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub read_paths: Option<Vec<Target>>,
    pub template_ref: Option<String>,
    pub requested_capabilities: Option<Vec<Capability>>,
    pub task: String,
    #[serde(default)]
    pub context: String,
    pub acceptance_criteria: Vec<String>,
    #[serde(default)]
    pub non_goals: Vec<String>,
    #[serde(default)]
    pub writable_paths: Vec<String>,
    pub owner_key: Option<String>,
    #[serde(default)]
    pub depends_on: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub input_artifact_ids: Vec<String>,
    #[serde(default)]
    pub images: Vec<Value>,
}

fn distinct<T: Ord>(items: &[T], limit: usize) -> bool {
    items.len() <= limit && items.iter().collect::<BTreeSet<_>>().len() == items.len()
}

impl TaskContract {
    pub fn validate(&self) -> Result<()> {
        let implementation = self.purpose == Purpose::Implementation;
        if !nonempty(&self.title, 160)
            || !nonempty(&self.task, 32_768)
            || self.role_brief.chars().count() > 4096
            || self.context.chars().count() > 32_768
            || self
                .template_ref
                .as_deref()
                .is_some_and(|s| !nonempty(s, 512))
            || self.owner_key.as_deref().is_some_and(|s| {
                !nonempty(s, 64)
                    || !s
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
            })
            || !(1..=64).contains(&self.acceptance_criteria.len())
            || self.non_goals.len() > 64
            || self
                .acceptance_criteria
                .iter()
                .chain(&self.non_goals)
                .any(|s| !nonempty(s, 4096))
            || implementation == self.writable_paths.is_empty()
            || !distinct(&self.writable_paths, 256)
            || !distinct(&self.depends_on, 64)
            || !distinct(&self.input_artifact_ids, 4096)
            || self
                .depends_on
                .iter()
                .chain(&self.input_artifact_ids)
                .any(|s| !nonempty(s, 256))
            || self.images.len() > 16
        {
            return Err(Error::Contract);
        }
        if let Some(caps) = &self.requested_capabilities
            && (!distinct(caps, 6) || !implementation && caps.contains(&Capability::FileEdit))
        {
            return Err(Error::Contract);
        }
        if let Some(read) = &self.read_paths {
            if !distinct(read, 256) {
                return Err(Error::Contract);
            }
            for entry in read {
                entry.admitted()?;
            }
        }
        let mut keys = BTreeSet::new();
        for path in &self.writable_paths {
            leaf(path)?;
            let key = path.to_lowercase();
            if keys.iter().any(|v: &String| crate::intersects(v, &key))
                || !keys.insert(key)
                || self
                    .read_paths
                    .as_ref()
                    .is_some_and(|read| !read.iter().any(|v| v.matches(path)))
            {
                return Err(Error::Path);
            }
        }
        if self.images.iter().any(|item| {
            item["type"] != "image"
                || !item["artifact_id"]
                    .as_str()
                    .is_some_and(|id| nonempty(id, 256))
                || item
                    .get("detail")
                    .is_some_and(|v| !matches!(v.as_str(), Some("auto" | "low" | "high")))
                || item.as_object().is_none_or(|obj| {
                    obj.keys()
                        .any(|k| !matches!(k.as_str(), "artifact_id" | "detail" | "type"))
                })
        }) {
            return Err(Error::Contract);
        }
        Ok(())
    }

    pub fn capabilities(&self) -> Vec<Capability> {
        use Capability::*;
        self.requested_capabilities.clone().unwrap_or_else(|| {
            let mut output = vec![FileRead, ArtifactRead, SkillRead];
            if self.purpose == Purpose::Implementation {
                output.push(FileEdit)
            }
            if self.purpose != Purpose::Analysis {
                output.push(Validation)
            }
            output
        })
    }

    pub fn restrict(&self, scope: FileScope) -> Result<FileScope> {
        self.validate()?;
        let effective = match &self.read_paths {
            Some(selected) => {
                let targets = selected
                    .iter()
                    .map(Target::admitted)
                    .collect::<Result<Vec<_>>>()?;
                if targets.iter().any(|t| !scope.allows_input(t)) {
                    return Err(Error::Permission);
                }
                scope.restrict_read(targets)
            }
            None => scope,
        };
        let mut leaves = Vec::new();
        for path in &self.writable_paths {
            let target = leaf(path)?;
            if !effective.readable(path) {
                return Err(Error::Permission);
            }
            let operations = [FileEffect::Create, FileEffect::Write, FileEffect::Delete]
                .into_iter()
                .filter(|&op| effective.writable(path, op, false))
                .collect::<Vec<_>>();
            if operations.is_empty() {
                return Err(Error::Permission);
            }
            leaves.push(WriteAllowance { target, operations });
        }
        Ok(effective.restrict_write(leaves, Vec::new()))
    }
}

#[derive(Clone, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Template {
    pub reference: String,
    pub digest: String,
    pub permission: PermissionLevel,
    pub tools: BTreeSet<String>,
}

#[derive(Clone)]
pub struct Policy {
    pub standard: bool,
    pub enabled: bool,
    pub parent_depth: u32,
    pub permission: PermissionLevel,
    pub tools: BTreeSet<String>,
    pub template_refs: BTreeSet<String>,
    pub model_ref: String,
    pub definition_digest: String,
    pub readable_artifacts: BTreeSet<String>,
    pub input_images: BTreeSet<String>,
    pub files: FileScope,
}

#[derive(Clone, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Mandate {
    pub permission: PermissionLevel,
    pub tools: BTreeSet<String>,
    pub model_ref: String,
    pub definition_digest: String,
    pub template: Option<Template>,
    pub contract_digest: String,
    pub limits_digest: String,
}

impl Policy {
    pub fn admit(&self, contract: &TaskContract, template: Option<&Template>) -> Result<Mandate> {
        if !self.standard
            || !self.enabled
            || self.parent_depth != 0
            || !nonempty(&self.model_ref, 512)
            || !nonempty(&self.definition_digest, 256)
        {
            return Err(Error::Permission);
        }
        let limits = contract.restrict(self.files.clone())?;
        if contract.template_ref.as_deref() != template.map(|v| v.reference.as_str())
            || contract
                .template_ref
                .as_ref()
                .is_some_and(|key| !self.template_refs.contains(key))
        {
            return Err(Error::Permission);
        }
        for id in &contract.input_artifact_ids {
            if !self.readable_artifacts.contains(id) {
                return Err(Error::Permission);
            }
        }
        for image in &contract.images {
            let id = image["artifact_id"].as_str().ok_or(Error::Contract)?;
            if !self.input_images.contains(id)
                && !contract.input_artifact_ids.iter().any(|v| v == id)
            {
                return Err(Error::Permission);
            }
        }
        let wants_edit = contract.purpose == Purpose::Implementation;
        let mut permission = self.permission.min(if wants_edit {
            PermissionLevel::WorkspaceFull
        } else {
            PermissionLevel::WorkspaceReadonly
        });
        if let Some(limit) = template {
            permission = permission.min(limit.permission)
        }
        if wants_edit && permission < PermissionLevel::WorkspaceFull {
            return Err(Error::Permission);
        }
        let caps = contract.capabilities();
        let mut tools = BTreeSet::from(["report_agent_blocked".to_owned()]);
        if !caps.is_empty() {
            tools.extend(["search_tools".to_owned(), "manage_context".to_owned()]);
        }
        for capability in &caps {
            tools.extend(capability.tools().iter().map(|v| v.to_string()));
        }
        if wants_edit && contract.owner_key.is_some() {
            tools.insert("publish_module_delivery".to_owned());
        }
        tools.retain(|k| self.tools.contains(k) && template.is_none_or(|t| t.tools.contains(k)));
        if contract.requested_capabilities.is_some()
            && caps
                .iter()
                .any(|c| !c.entry().iter().any(|k| tools.contains(*k)))
        {
            return Err(Error::Permission);
        }
        if wants_edit
            && !Capability::FileEdit
                .entry()
                .iter()
                .any(|k| tools.contains(*k))
        {
            return Err(Error::Permission);
        }
        Ok(Mandate {
            permission,
            tools,
            model_ref: self.model_ref.clone(),
            definition_digest: self.definition_digest.clone(),
            template: template.cloned(),
            contract_digest: digest(&json!(contract)),
            limits_digest: digest(&json!(limits)),
        })
    }
}
