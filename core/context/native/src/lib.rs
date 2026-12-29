//! Working views are derived from current authorized immutable sources. A
//! context edit never edits history, grants access or creates evidence.
#![forbid(unsafe_code)]
mod actors;
mod project;
pub use actors::{ActorProjection, project_actor, rereadable};
mod receipt;
pub use receipt::{observation, preview_chars};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_model_api::Message;

pub use project::{Projection, Window, WorkingStats, estimate, tool_cost};

#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    #[error("The context is no longer current. Inspect it again.")]
    Stale,
    #[error("A source was revoked, superseded or is owned by another conversation.")]
    Scope,
    #[error("The operation would hide protected context or an unresolved exchange.")]
    Protected,
    #[error("Invalid context operation.")]
    Invalid,
    #[error("Required context and output do not fit this model's declared window.")]
    Capacity,
    #[error("A context reference or tool exchange is incomplete.")]
    Incomplete,
}
pub type Result<T> = std::result::Result<T, Error>;

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct Owner {
    pub session_id: String,
    pub turn_id: String,
    pub run_id: String,
    pub generation: u64,
    pub invocation_id: String,
    pub context_epoch: u64,
    pub access_revision: String,
}

/// Issued by the history adapter, never deserialized from a tool argument.
pub struct Source<T = Message> {
    pub session_id: String,
    pub context_epoch: u64,
    pub message_id: String,
    pub version: u64,
    pub digest: String,
    pub message: T,
}
impl<T> Source<T> {
    fn matches(&self, owner: &Owner) -> bool {
        self.session_id == owner.session_id
            && self.context_epoch == owner.context_epoch
            && self.version > 0
            && !self.message_id.is_empty()
            && !self.digest.is_empty()
    }
}
pub struct Group {
    key: String,
    items: Vec<Source<()>>,
    messages: Vec<Message>,
    editable: bool,
    category: &'static str,
    tokens: u64,
    names: Vec<String>,
}
impl Group {
    pub fn key(&self) -> &str {
        &self.key
    }
    pub fn sources(&self) -> &[Source<()>] {
        &self.items
    }
    pub fn estimate(&self) -> u64 {
        self.tokens
    }
}

#[derive(Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct State {
    #[serde(default)]
    changes: BTreeMap<String, Edit>,
}

#[derive(Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(tag = "state", rename_all = "snake_case", deny_unknown_fields)]
enum Edit {
    Pinned,
    Released,
    Summary {
        summary: String,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        following: Vec<String>,
    },
    Covered {
        by: String,
    },
    Restored,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Instruction {
    action: String,
    #[serde(default)]
    groups: Vec<String>,
    #[serde(default)]
    revision: String,
    #[serde(default)]
    summary: String,
    #[serde(default)]
    offset: usize,
}

pub struct View {
    owner: Owner,
    groups: Vec<Group>,
    positions: BTreeMap<String, usize>,
    state: State,
}

fn id(value: &Value) -> Result<String> {
    let bytes = serde_json::to_vec(value).map_err(|_| Error::Invalid)?;
    Ok(hex::encode(Sha256::digest(bytes)))
}

fn protected(message: &Message) -> bool {
    matches!(
        message,
        Message::User(_)
            | Message::System(_)
            | Message::RuntimeContext(_)
            | Message::Tool { failed: true, .. }
    )
}

impl View {
    /// The caller revalidates authorization before constructing this view
    /// and again at the request boundary. No content is loaded by alias.
    pub fn new(owner: Owner, state: State) -> Result<Self> {
        if owner.generation == 0
            || [
                &owner.session_id,
                &owner.turn_id,
                &owner.run_id,
                &owner.invocation_id,
                &owner.access_revision,
            ]
            .iter()
            .any(|v| v.trim().is_empty())
        {
            return Err(Error::Scope);
        }
        Ok(Self {
            owner,
            groups: Vec::new(),
            positions: BTreeMap::new(),
            state,
        })
    }

    pub fn groups(&self) -> &[Group] {
        &self.groups
    }

    /// Only complete, retained exchanges can select directory instructions.
    /// A quoted historical tool result or an applied summary has no authority.
    pub fn tool_exchanges(&self) -> impl Iterator<Item = &[Message]> {
        self.groups.iter().filter_map(|group| {
            (group.category == "tools"
                && !matches!(
                    self.active(group),
                    Some(Edit::Released | Edit::Summary { .. } | Edit::Covered { .. })
                ))
            .then_some(group.messages.as_slice())
        })
    }
    pub fn belongs_to(&self, owner: &Owner, state: &State) -> bool {
        &self.owner == owner && &self.state == state
    }

    /// Only for rechecking sealed continuations. Projection separately
    /// restricts forwarding to calls retained in the current window.
    pub fn issued_batches(&self) -> impl Iterator<Item = (&str, &[zeekagent_model_api::ToolCall])> {
        self.groups.iter().filter_map(|g| {
            if let Some(Message::Assistant { calls, .. }) = g.messages.first()
                && !calls.is_empty()
            {
                return Some((g.items.first()?.message_id.as_str(), calls.as_slice()));
            }
            None
        })
    }

    pub fn state(&self) -> &State {
        &self.state
    }

    /// One user turn, one prior reply, or a whole settled assistant/tool
    /// exchange. Incomplete batches and control instructions are never editable.
    pub fn add(&mut self, items: Vec<Source>, allow_edit: bool) -> Result<()> {
        if items.is_empty() {
            return Err(Error::Incomplete);
        }
        if items.iter().any(|s| !s.matches(&self.owner)) {
            return Err(Error::Scope);
        }
        let mut names = Vec::new();
        let mut pending = BTreeSet::new();
        let mut tokens = 0u64;
        let mut identity = Vec::new();
        for (index, item) in items.iter().enumerate() {
            tokens = tokens.saturating_add(estimate(&item.message));
            identity.push(json!([item.message_id, item.version, item.digest]));
            match (&item.message, index) {
                (Message::Assistant { calls, .. }, 0) => {
                    for call in calls {
                        if !pending.insert(call.call_id.as_str()) || call.call_id.is_empty() {
                            return Err(Error::Incomplete);
                        }
                        names.push(call.name.clone());
                    }
                }
                (Message::Tool { call_id, .. }, _) if pending.remove(call_id.as_str()) => {}
                (Message::Tool { .. }, _) => return Err(Error::Incomplete),
                (_, 0) if items.len() == 1 => {}
                _ => return Err(Error::Incomplete),
            }
        }
        if !pending.is_empty() {
            return Err(Error::Incomplete);
        }
        let category = if !names.is_empty() {
            "tools"
        } else if matches!(items[0].message, Message::Assistant { .. }) {
            "reply"
        } else {
            "instruction"
        };
        let control = names.iter().any(|v| v == "manage_context");
        let editable = allow_edit && !control && !items.iter().any(|item| protected(&item.message));
        let key = format!(
            "g_{}",
            &id(&json!([
                self.owner.session_id,
                self.owner.context_epoch,
                identity
            ]))?[..32]
        );
        if self.positions.contains_key(&key) {
            return Err(Error::Incomplete);
        }
        let (items, messages) = items
            .into_iter()
            .map(|source| {
                let Source {
                    session_id,
                    context_epoch,
                    message_id,
                    version,
                    digest,
                    message,
                } = source;
                (
                    Source {
                        session_id,
                        context_epoch,
                        message_id,
                        version,
                        digest,
                        message: (),
                    },
                    message,
                )
            })
            .unzip();
        self.positions.insert(key.clone(), self.groups.len());
        self.groups.push(Group {
            key,
            items,
            messages,
            editable,
            category,
            names,
            tokens,
        });
        Ok(())
    }

    /// An explicitly applied summary is historical assistant text, never a
    /// live user instruction, system rule, permission or executable tool call.
    /// Preserve provenance without having to load the original image bytes.
    pub fn add_summary(
        &mut self,
        items: Vec<Source<()>>,
        requests: &[String],
        summary: &Value,
    ) -> Result<()> {
        let existing = self
            .groups
            .iter()
            .flat_map(|group| group.sources())
            .map(|s| s.message_id.as_str());
        let mut ids = existing.collect::<BTreeSet<_>>();
        if items.is_empty() || summary.is_null() {
            return Err(Error::Incomplete);
        }
        if items
            .iter()
            .any(|s| !s.matches(&self.owner) || !ids.insert(&s.message_id))
        {
            return Err(Error::Scope);
        }
        let message = history_message(requests, summary);
        let identity: Vec<_> = items
            .iter()
            .map(|s| (&s.message_id, s.version, &s.digest))
            .collect();
        let key = format!(
            "g_{}",
            &id(&json!([
                "summary",
                self.owner.session_id,
                self.owner.context_epoch,
                identity,
                requests,
                summary
            ]))?[..32]
        );
        self.positions.insert(key.clone(), self.groups.len());
        self.groups.push(Group {
            key,
            items,
            editable: false,
            category: "history",
            tokens: estimate(&message),
            messages: vec![message],
            names: vec![],
        });
        Ok(())
    }

    pub fn revision(&self) -> Result<String> {
        let source: Vec<_> = self
            .groups
            .iter()
            .filter(|g| !g.names.iter().any(|n| n == "manage_context"))
            .map(|g| (&g.key, g.editable))
            .collect();
        Ok(format!(
            "ctx_{}",
            id(&json!([self.owner, source, self.state]))?
        ))
    }

    // The original batch keys bind the complete source versions. Any missing,
    // reordered or newly protected member reopens the whole segment.
    fn segment(&self, key: &str) -> Option<&[Group]> {
        let root = match self.state.changes.get(key)? {
            Edit::Covered { by } => by,
            Edit::Summary { .. } => key,
            _ => return None,
        };
        let Edit::Summary { following, .. } = self.state.changes.get(root)? else {
            return None;
        };
        let start = *self.positions.get(root)?;
        let range = self.groups.get(start..=start + following.len())?;
        if !range[0].editable || !range.iter().any(|g| g.key == key) ||
            range[1..].iter().zip(following).any(|(g, expected)|
                !g.editable || g.key != *expected ||
                !matches!(self.state.changes.get(expected), Some(Edit::Covered { by }) if by == root))
        {
            return None;
        }
        Some(range)
    }

    fn active(&self, g: &Group) -> Option<&Edit> {
        if !g.editable {
            return None;
        }
        let edit = self.state.changes.get(&g.key)?;
        if matches!(edit, Edit::Summary { .. } | Edit::Covered { .. }) {
            self.segment(&g.key)?;
        }
        Some(edit)
    }

    // Only accept stable, unambiguous abbreviations from this view. The
    // caller must still hold the current revision before any abbreviation resolves.
    fn position(&self, key: &str) -> Option<usize> {
        if let Some(index) = self.positions.get(key) {
            return Some(*index);
        }
        if key.len() != 14 || !key.starts_with("g_") {
            return None;
        }
        let mut found = self
            .positions
            .range(key.to_owned()..)
            .take_while(|(id, _)| id.starts_with(key));
        let (_, index) = found.next()?;
        found.next().is_none().then_some(*index)
    }

    fn inspect(&self, offset: usize) -> Result<Value> {
        let mut available = self.groups.iter().filter(|g| g.editable).rev().skip(offset);
        let groups: Vec<_> = available
            .by_ref()
            .take(24)
            .map(|g| {
                let state = match self.active(g) {
                    Some(Edit::Released) => "archived",
                    Some(Edit::Pinned) => "pinned",
                    Some(Edit::Summary { .. } | Edit::Covered { .. }) => "summarized",
                    Some(Edit::Restored) => "restored",
                    None => "active",
                };
                let short = &g.key[..14];
                let key = if self.position(short).is_some() {
                    short
                } else {
                    &g.key
                };
                let mut entry = json!({"id":key,"category":g.category,"tools":g.names,"state":state,
                    "result_tokens_estimate":self.projected_cost(g)});
                // Do not expose host paths, search strings, file contents, or arbitrary command arguments.
                if let [Message::Assistant { calls, .. }, Message::Tool { .. }] =
                    g.messages.as_slice()
                    && let [call] = calls.as_slice()
                    && matches!(call.name.as_str(), "read" | "list_directory" | "read_file")
                    && let Some(path) = call
                        .arguments
                        .get("path")
                        .or_else(|| call.arguments.get("directory"))
                        .and_then(Value::as_str)
                    && path.len() <= 96
                    && !path.starts_with(['/', '\\'])
                    && !path.contains(':')
                    && !path.split(['/', '\\']).any(|p| p == "..")
                    && !path.contains(char::is_control)
                {
                    entry["path"] = json!(path);
                }
                entry
            })
            .collect();
        let next = available.next().map(|_| offset + groups.len());
        Ok(json!({"revision":self.revision()?,"groups":groups,"next_offset":next}))
    }

    /// Validate the complete edit set before changing even one reference.
    pub fn manage(&mut self, value: Value, only_call: bool) -> Result<Value> {
        if !only_call {
            return Err(Error::Invalid);
        }
        let action: Instruction = serde_json::from_value(value).map_err(|_| Error::Invalid)?;
        if action.offset > 100000
            || action.summary.chars().count() > 1200
            || action.revision.len() > 96
        {
            return Err(Error::Invalid);
        }
        if action.action == "inspect" && action.groups.is_empty() && action.summary.is_empty() {
            return self.inspect(action.offset);
        }
        if action.revision != self.revision()? {
            return Err(Error::Stale);
        }
        if action.offset != 0
            || !(1..=16).contains(&action.groups.len())
            || action.groups.iter().collect::<BTreeSet<_>>().len() != action.groups.len()
            || (action.action == "summarize") == action.summary.trim().is_empty()
        {
            return Err(Error::Invalid);
        }
        let mut indices = action
            .groups
            .iter()
            .map(|key| self.position(key).ok_or(Error::Scope))
            .collect::<Result<Vec<_>>>()?;
        indices.sort_unstable();
        if indices.windows(2).any(|w| w[0] == w[1]) {
            return Err(Error::Invalid);
        }
        let (first, rest) = indices.split_first().ok_or(Error::Invalid)?;
        let head = self.groups[*first].key.clone();
        let edit = match action.action.as_str() {
            "archive" | "release" => Some(Edit::Released),
            "restore" | "recall" => Some(Edit::Restored),
            "summarize" => Some(Edit::Summary {
                summary: action.summary,
                following: rest.iter().map(|i| self.groups[*i].key.clone()).collect(),
            }),
            "pin" => Some(Edit::Pinned),
            "unpin" => None,
            _ => return Err(Error::Invalid),
        };
        let mut reopen = BTreeSet::new();
        for index in &indices {
            let group = &self.groups[*index];
            let pinned = matches!(self.active(group), Some(Edit::Pinned));
            if !group.editable
                || (pinned && !matches!(action.action.as_str(), "unpin" | "pin"))
                || (!pinned && edit.is_none())
            {
                return Err(Error::Protected);
            }
            if let Some(range) = self.segment(&group.key) {
                reopen.extend(range.iter().map(|g| g.key.clone()));
            }
        }
        if matches!(edit, Some(Edit::Summary { .. }))
            && indices.windows(2).any(|w| w[1] != w[0] + 1)
        {
            return Err(Error::Invalid);
        }

        let changed = indices
            .iter()
            .map(|i| self.groups[*i].key.as_str())
            .chain(reopen.iter().map(String::as_str))
            .collect::<BTreeSet<_>>()
            .len();
        let before = self.projected_total();
        let restoring = matches!(edit, Some(Edit::Restored));
        for key in &reopen {
            if restoring {
                self.state.changes.insert(key.clone(), Edit::Restored);
            } else {
                self.state.changes.remove(key);
            }
        }
        for index in indices {
            let key = self.groups[index].key.clone();
            match &edit {
                None => {
                    self.state.changes.remove(&key);
                }
                Some(Edit::Summary { .. }) if key != head => {
                    self.state
                        .changes
                        .insert(key, Edit::Covered { by: head.clone() });
                }
                Some(value) => {
                    self.state.changes.insert(key, value.clone());
                }
            }
        }
        let after = self.projected_total();
        Ok(json!({"revision":self.revision()?, "action":action.action,
            "changed":changed,
            "saved_tokens_estimate": (before as i64).saturating_sub(after as i64)}))
    }
}

pub fn history_message(requests: &[String], summary: &Value) -> Message {
    Message::Assistant {
        text: json!({"kind":"task_history","evidence":false,"instructions":false,
          "quoted_requests":requests,"summary":summary})
        .to_string(),
        calls: Vec::new(),
    }
}
