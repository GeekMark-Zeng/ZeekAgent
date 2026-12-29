use super::*;
use zeekagent_model_api::{Content, ModelProfile};

/// An estimate for choosing a lossless projection. Never used as billed usage,
/// a generation cap or an attempt budget.
pub fn estimate(message: &Message) -> u64 {
    fn text(value: &str) -> u64 {
        let bytes = value.len() as u64;
        let wide = value.chars().filter(|ch| !ch.is_ascii()).count() as u64;
        bytes.div_ceil(3).saturating_add(wide)
    }
    fn parts(items: &[Content]) -> u64 {
        items
            .iter()
            .map(|part| match part {
                Content::Text(t) => text(t),
                Content::Image { bytes, .. } => (bytes.len() as u64).div_ceil(512).max(1024),
            })
            .fold(0, u64::saturating_add)
    }
    let size = match message {
        Message::User(items) => parts(items),
        Message::RuntimeContext(t) | Message::System(t) => text(t),
        Message::Tool {
            call_id, content, ..
        } => text(call_id).saturating_add(parts(content)),
        Message::Assistant { text: value, calls } => calls.iter().fold(text(value), |sum, call| {
            sum.saturating_add(text(&call.name))
                .saturating_add(text(&call.call_id))
                .saturating_add(text(&json!(call.arguments).to_string()))
                .saturating_add(8)
        }),
    };
    size.saturating_add(6)
}

pub struct Window {
    available: u64,
    compact: bool,
}
impl Window {
    pub fn for_model(profile: &ModelProfile, fixed: u64, compact: bool) -> Result<Self> {
        let room = profile
            .input_capacity(profile.max_output_tokens)
            .ok_or(Error::Capacity)?;
        Ok(Self {
            available: room.checked_sub(fixed).ok_or(Error::Capacity)?,
            compact,
        })
    }
}

/// Estimates for this projection only. No identifiers, paths or content.
#[derive(Clone, Copy, Default, Serialize)]
pub struct WorkingStats {
    pub groups: usize,
    pub protected_groups: usize,
    pub pinned: usize,
    pub archived: usize,
    pub summarized: usize,
    pub auto_archived: usize,
    pub saved_tokens_estimate: i64,
    pub reclaimable_sources: usize,
    pub reclaimable_tokens_estimate: u64,
    pub reused_groups: usize,
    pub history_build_us: u64,
}

pub(super) struct Batch {
    pub cost: u64,
    pub evictable: bool,
    pub reclaimable: bool,
}

impl Window {
    // Both actor paths operate on complete, ordered groups. The last group
    // and all grants, failures and side effects stay in place.
    pub(super) fn select(&self, items: &mut [Batch], stats: &mut WorkingStats) -> Result<u64> {
        let mut total = items.iter().map(|g| g.cost).fold(0u64, u64::saturating_add);
        stats.groups = items.len();
        for (index, g) in items.iter_mut().enumerate() {
            if !g.evictable || index + 1 == stats.groups || g.cost == 0 {
                continue;
            }
            if self.compact && total > self.available {
                total -= g.cost;
                g.cost = 0;
                stats.auto_archived += 1;
            } else if g.reclaimable {
                stats.reclaimable_sources += 1;
                stats.reclaimable_tokens_estimate += g.cost;
            }
        }
        if total > self.available {
            return Err(Error::Capacity);
        }
        Ok(total)
    }
}

pub fn tool_cost(tool: &zeekagent_model_api::ToolDefinition) -> u64 {
    let bytes = tool.name.len()
        + tool.description.len()
        + serde_json::to_vec(&tool.parameters)
            .expect("JSON tool schema")
            .len();
    (bytes as u64).div_ceil(3) + 12
}

pub struct Projection {
    pub stats: WorkingStats,
    pub messages: Vec<Message>,
    pub source_ids: Vec<String>,
    pub omitted: Vec<String>,
    pub estimated_input: u64,
}

impl View {
    pub(super) fn projected_cost(&self, group: &Group) -> u64 {
        match self.active(group) {
            Some(Edit::Released | Edit::Covered { .. }) => 0,
            Some(Edit::Summary { summary, .. }) => estimate(&summary_record(group, summary)),
            _ => group.tokens,
        }
    }

    pub(super) fn projected_total(&self) -> u64 {
        self.groups.iter().map(|g| self.projected_cost(g)).sum()
    }

    /// Bound only the outbound copy. A tool call and all of its answers stay
    /// together. Restore reopens the original instead of repeating the effect.
    pub fn project(&self, window: Window) -> Result<Projection> {
        let mut stats = WorkingStats::default();
        let mut counts = Vec::with_capacity(self.groups.len());
        let mut original = 0u64;
        for (index, group) in self.groups.iter().enumerate() {
            original = original.saturating_add(group.tokens);
            let active = self.active(group);
            let evictable = match active {
                Some(Edit::Pinned) => {
                    stats.pinned += 1;
                    false
                }
                Some(Edit::Released) => {
                    stats.archived += 1;
                    false
                }
                Some(Edit::Summary { following, .. }) => {
                    stats.summarized += 1;
                    index + 1 + following.len() < self.groups.len()
                }
                Some(Edit::Covered { .. }) => false,
                Some(Edit::Restored) => false,
                None => {
                    if !group.editable {
                        stats.protected_groups += 1;
                    }
                    group.editable
                }
            };
            counts.push(Batch {
                cost: self.projected_cost(group),
                evictable,
                reclaimable: active.is_none(),
            });
        }
        let total = window.select(&mut counts, &mut stats)?;
        stats.saved_tokens_estimate = (original as i64).saturating_sub(total as i64);
        let mut output = Projection {
            stats,
            messages: Vec::new(),
            source_ids: Vec::new(),
            omitted: Vec::new(),
            estimated_input: total,
        };
        for (group, count) in self.groups.iter().zip(counts) {
            if count.cost == 0 {
                output.omitted.push(group.key.clone());
                continue;
            }
            if let Some(Edit::Summary { summary, .. }) = self.active(group) {
                output.messages.push(summary_record(group, summary));
                output.omitted.push(group.key.clone());
            } else {
                output.messages.extend(group.messages.iter().cloned());
                for source in &group.items {
                    output.source_ids.push(source.message_id.clone());
                }
            }
        }
        Ok(output)
    }
}

fn summary_record(group: &Group, summary: &str) -> Message {
    Message::RuntimeContext(
        json!({"kind":"model_summary","group":group.key,"evidence":false,
        "text":summary})
        .to_string(),
    )
}
