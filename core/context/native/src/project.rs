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

pub struct Projection {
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
        let mut counts = Vec::with_capacity(self.groups.len());
        let mut total = 0u64;
        for group in &self.groups {
            let size = self.projected_cost(group);
            counts.push(size);
            total = total.saturating_add(size);
        }
        if total > window.available && window.compact {
            // Evict old unpinned re-readable batches first. Never hide the
            // latest observation or remove a required instruction.
            for (index, group) in self.groups.iter().enumerate() {
                if total <= window.available {
                    break;
                }
                if !group.editable
                    || index + 1 == self.groups.len()
                    || matches!(self.active(group),Some(Edit::Summary { following, .. }) if index + 1 + following.len() == self.groups.len())
                    || matches!(self.active(group), Some(Edit::Pinned | Edit::Restored))
                {
                    continue;
                }
                total -= counts[index];
                counts[index] = 0;
            }
        }
        if total > window.available {
            return Err(Error::Capacity);
        }
        let mut output = Projection {
            messages: Vec::new(),
            source_ids: Vec::new(),
            omitted: Vec::new(),
            estimated_input: total,
        };
        for (group, count) in self.groups.iter().zip(counts) {
            if count == 0 {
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
