//! Resolve exact identities before aliases. A model-proposed reference is a
//! search key, not consent to select an arbitrary registered workspace.
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
pub struct Workspace {
    pub id: String,
    pub name: String,
    pub root_path: String,
    pub aliases: Vec<String>,
    pub description: String,
    pub version: i64,
    pub location_epoch: i64,
    pub binding_revision: i64,
}

pub fn normalized(reference: &str) -> String {
    reference
        .trim()
        .replace('\\', "/")
        .trim_end_matches('/')
        .to_lowercase()
}

pub(super) fn mentioned(text: &str, label: &str) -> bool {
    if label.is_empty() {
        return false;
    }
    let edge = |c: char| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '/' | '.');
    text.match_indices(label).any(|(start, _)| {
        let end = start + label.len();
        let suffix = &text[end..];
        let after = suffix
            .strip_prefix('.')
            .filter(|s| s.chars().next().is_none_or(char::is_whitespace))
            .unwrap_or(suffix);
        !text[..start].chars().next_back().is_some_and(edge)
            && !after.chars().next().is_some_and(edge)
    })
}

impl Workspace {
    pub fn addressed(&self, text: &str) -> bool {
        let text = normalized(text);
        std::iter::once(&self.id)
            .chain([&self.root_path, &self.name])
            .chain(&self.aliases)
            .any(|s| mentioned(&text, &normalized(s)))
    }

    fn rank(&self, key: &str) -> Option<u8> {
        if key.is_empty() {
            return None;
        }
        if self.id.to_lowercase() == key {
            return Some(0);
        }
        if normalized(&self.root_path) == key {
            return Some(1);
        }
        if normalized(&self.name) == key || self.aliases.iter().any(|s| normalized(s) == key) {
            return Some(2);
        }
        None
    }
}

pub fn candidates<'a>(all: &'a [Workspace], query: &str) -> Vec<&'a Workspace> {
    let key = normalized(query);
    let mut best = 3;
    let mut result = vec![];
    for item in all {
        let Some(rank) = item.rank(&key) else {
            continue;
        };
        if rank < best {
            best = rank;
            result.clear();
        }
        if rank == best {
            result.push(item);
        }
    }
    result
}

pub fn choose<'a>(
    all: &'a [Workspace],
    reference: Option<&str>,
    source: &str,
) -> Option<(&'a Workspace, &'static str)> {
    let key = reference.map(normalized)?;
    let found = candidates(all, &key);
    let [workspace] = found.as_slice() else {
        return None;
    };
    let workspace = *workspace;
    if !workspace.addressed(source) {
        return None;
    }
    let basis = match workspace.rank(&key)? {
        0 => "id",
        1 => "path",
        _ => "alias",
    };
    let text = normalized(source);
    let explicit = [&workspace.root_path, &workspace.id]
        .into_iter()
        .chain([&workspace.name])
        .chain(&workspace.aliases)
        .filter(|name| mentioned(&text, &normalized(name)))
        .any(|name| matches!(candidates(all,name).as_slice(),[only] if only.id==workspace.id));
    explicit.then_some((workspace, basis))
}
