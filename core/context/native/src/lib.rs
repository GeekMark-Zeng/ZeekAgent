//! Working views are derived from current authorized immutable sources. A
//! context edit never edits history, grants access or creates evidence.
#![forbid(unsafe_code)]
mod project;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_model_api::Message;

pub use project::{Projection, Window, estimate};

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

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct State {
    #[serde(default)]
    changes: BTreeMap<String, Edit>,
}

#[derive(Serialize, Deserialize, Clone)]
#[serde(tag = "state", rename_all = "snake_case", deny_unknown_fields)]
enum Edit {
    Pinned,
    Released,
    Summary { summary: String },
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
                    self.state.changes.get(&group.key),
                    Some(Edit::Released | Edit::Summary { .. })
                ))
            .then_some(group.messages.as_slice())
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
        if self.groups.iter().any(|g| g.key == key) {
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

    fn active(&self, g: &Group) -> Option<&Edit> {
        if g.editable {
            self.state.changes.get(&g.key)
        } else {
            None
        }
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
                    Some(Edit::Summary { .. }) => "summarized",
                    Some(Edit::Restored) => "restored",
                    None => "active",
                };
                json!({"id":g.key,"category":g.category,"tools":g.names,"state":state,
                "result_tokens_estimate":g.tokens})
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
        let next = match action.action.as_str() {
            "archive" | "release" => Some(Edit::Released),
            "restore" | "recall" => Some(Edit::Restored),
            "summarize" => Some(Edit::Summary {
                summary: action.summary,
            }),
            "pin" => Some(Edit::Pinned),
            "unpin" => None,
            _ => return Err(Error::Invalid),
        };
        for key in &action.groups {
            let group = self
                .groups
                .iter()
                .find(|g| &g.key == key)
                .ok_or(Error::Scope)?;
            let pin = matches!(self.active(group), Some(Edit::Pinned));
            if !group.editable
                || (pin && !matches!(action.action.as_str(), "unpin" | "pin"))
                || (!pin && next.is_none())
            {
                return Err(Error::Protected);
            }
        }
        for key in action.groups {
            if let Some(ref edit) = next {
                self.state.changes.insert(key, edit.clone());
            } else {
                self.state.changes.remove(&key);
            }
        }
        self.inspect(0)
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
