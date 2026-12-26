//! One explicitly selected local file or directory. Preparation pins only
//! metadata. Content requires the same live, single-use permit as a worktree.
use super::{
    Error, FileRead, FileScope, Files, Mutation, Pins, PreparedMutation, PreparedRead,
    PreparedSearch, Result, SearchQuery, Target,
};
use crate::windows::paths;
use serde_json::{Value, json};
use std::ffi::OsStr;
use std::path::{Component, Path, PathBuf, Prefix};
use zeekagent_security::PathTarget;

pub struct ExternalTarget {
    root: Target,
    path: PathBuf,
    relative: String,
    tool: String,
    write: bool,
    high_risk: bool,
}

pub(super) fn reserved(part: &OsStr) -> bool {
    part.eq_ignore_ascii_case(".git")
        || part.eq_ignore_ascii_case(".zeek")
        || part.eq_ignore_ascii_case(".codex")
}

fn sensitive(path: &Path, write: bool) -> bool {
    let mut parts = path
        .iter()
        .filter_map(|s| s.to_str())
        .map(str::to_lowercase);
    if parts.any(|part| {
        matches!(
            part.as_str(),
            ".ssh"
                | ".aws"
                | ".azure"
                | ".gnupg"
                | ".netrc"
                | ".npmrc"
                | ".pypirc"
                | "credentials.json"
                | "credentials.yaml"
                | "auth.json"
                | "shadow"
                | "gshadow"
                | "opasswd"
                | "master.passwd"
        ) || write
            && matches!(
                part.as_str(),
                ".agents"
                    | ".claude"
                    | "windows"
                    | "system32"
                    | "program files"
                    | "program files (x86)"
            )
    }) {
        return true;
    }
    let name = path
        .file_name()
        .unwrap_or_default()
        .to_string_lossy()
        .to_lowercase();
    name == ".env"
        || name.starts_with(".env.")
            && (write || !matches!(name.as_str(), ".env.example" | ".env.sample"))
        || name.starts_with("id_rsa")
        || name.starts_with("id_ed25519")
        || [".pem", ".pfx", ".key", ".p12"]
            .iter()
            .any(|ext| name.ends_with(ext))
}

impl ExternalTarget {
    /// Pure lexical check. Reject UNC, device names and traversal before a
    /// filesystem probe, including when the user edited a pending request.
    pub fn local_path(raw: &str) -> Result<PathBuf> {
        let requested = Path::new(raw);
        if raw.chars().count() > 4096
            || !matches!(
                requested.components().next(),
                Some(Component::Prefix(p)) if matches!(p.kind(), Prefix::Disk(_))
            )
            || requested.iter().any(reserved)
        {
            return Err(Error::FileScope);
        }
        paths::absolute(requested)
    }

    /// Use the explicitly selected directory or the nearest existing parent
    /// of the requested file. A missing directory is permissible only for a
    /// creation. No alias may substitute for a checked parent.
    pub fn bind(tool: &str, raw: &str) -> Result<Self> {
        let path = Self::local_path(raw)?;
        let write = match tool {
            "read_file" | "list_directory" | "search_files" | "search_content" => false,
            "write_file" | "edit_file" | "delete_file" => true,
            _ => return Err(Error::FileScope),
        };
        let mut pins = Pins::default();
        let directory = match tool {
            "list_directory" | "search_files" => true,
            "search_content" => pins.directory(&path).is_ok(),
            _ => false,
        };
        let mut boundary = if directory {
            path.as_path()
        } else {
            path.parent().ok_or(Error::FileScope)?
        };
        let root = loop {
            match pins.directory(boundary) {
                Ok(selected) if selected.path == boundary => break selected,
                Ok(_) => return Err(Error::FileScope),
                Err(Error::Preparation(e))
                    if tool == "write_file" && e.kind() == std::io::ErrorKind::NotFound =>
                {
                    boundary = boundary.parent().ok_or(Error::FileScope)?;
                }
                Err(e) => return Err(e),
            }
        };
        let relative = if directory {
            ".".to_owned()
        } else {
            path.strip_prefix(&root.path)
                .ok()
                .and_then(Path::to_str)
                .ok_or(Error::FileScope)?
                .replace('\\', "/")
        };
        let high_risk = sensitive(&path, write) || directory && tool == "search_content";
        Ok(Self {
            root,
            path,
            relative,
            tool: tool.to_owned(),
            write,
            high_risk,
        })
    }

    pub fn descriptor(&self, workspace: Option<&str>) -> Value {
        let identity = self.root.identity.directory_id();
        json!({
            "workspace_id":workspace,
            "path":self.path, "relative_path":self.relative, "root":self.root.path,
            "path_key":self.path.to_string_lossy().to_lowercase(),
            "access":if self.write {"write"} else {"read"},
            "root_device":identity.device, "root_inode":identity.inode,
        })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    fn files(&self, subject: &str) -> Result<Files> {
        if subject.trim().is_empty() {
            return Err(Error::FileScope);
        }
        let mut scope = FileScope::default();
        if self.relative != "." {
            // A single-file search must never read an adjacent ignore file.
            scope = scope.restrict_read(vec![PathTarget::file(&self.relative)?]);
        }
        Ok(Files {
            id: subject.into(),
            root: self.root.clone(),
            denied: vec![],
            scope,
            external: Some(self.high_risk),
        })
    }

    pub fn prepare_read(&self, subject: &str, read: FileRead) -> Result<PreparedRead> {
        let plan = self.files(subject)?.prepare_read(&self.relative, read)?;
        if plan.action().tool != self.tool {
            return Err(Error::FileScope);
        }
        Ok(plan)
    }

    pub fn prepare_mutation(&self, subject: &str, change: Mutation) -> Result<PreparedMutation> {
        let plan = self
            .files(subject)?
            .prepare_mutation(&self.relative, change)?;
        if plan.action().tool != self.tool {
            return Err(Error::FileScope);
        }
        Ok(plan)
    }

    pub fn prepare_search(
        &self,
        subject: &str,
        query: SearchQuery,
        limit: usize,
    ) -> Result<PreparedSearch> {
        let plan = self
            .files(subject)?
            .prepare_search(&self.relative, query, limit)?;
        if plan.action().tool != self.tool {
            return Err(Error::FileScope);
        }
        Ok(plan)
    }
}
