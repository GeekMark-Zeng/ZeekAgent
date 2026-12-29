//! The independent actor owns its entire input. Share window accounting and
//! receipt formatting, never the parent conversation, grants or summaries.
use super::*;
use project::Batch;
use zeekagent_model_api::{Content, ModelProfile, ModelRequest, ToolCall};

pub fn rereadable(call: &ToolCall) -> bool {
    match call.name.as_str() {
        "read" | "list_directory" | "read_file" | "read_artifact" | "search_files"
        | "search_content" | "git_status" | "git_diff" | "git_log" | "run_validation"
        | "run_browser" | "get_process" | "search_tools" => true,
        "run" => call
            .arguments
            .get("target")
            .is_none_or(|v| v == "validation"),
        _ => false,
    }
}

pub struct ActorProjection {
    pub stats: WorkingStats,
    pub estimated_input: u64,
    /// Space left after selecting all complete exchanges, including protected receipts.
    pub remaining_input: u64,
    /// One entry per original assistant turn. Bind opaque continuations by
    /// their original position even when an older complete exchange drops out.
    pub retained: Vec<bool>,
}

pub fn project_actor(
    request: &mut ModelRequest,
    model: &ModelProfile,
    automatic: bool,
    preview_limit: usize,
    mut readable: impl FnMut(&str) -> bool,
) -> Result<ActorProjection> {
    let tools = request.tools.iter().map(tool_cost).sum::<u64>();
    let window = Window::for_model(model, tools, automatic)?;
    let mut batches = Vec::new();
    let mut ranges = Vec::new();
    let mut retained = Vec::new();
    let mut stats = WorkingStats::default();
    let mut start = 0;
    let mut total = 0;
    let messages = &mut request.messages;
    while start < messages.len() {
        let (first, rest) = messages[start..]
            .split_first_mut()
            .ok_or(Error::Incomplete)?;
        let mut size = estimate(first);
        let mut can_drop = false;
        let mut end = start + 1;
        let mut turn = None;
        match first {
            Message::Tool { .. } => return Err(Error::Incomplete),
            Message::Assistant { calls, .. } => {
                turn = Some(retained.len());
                retained.push(true);
                let replies = rest.get_mut(..calls.len()).ok_or(Error::Incomplete)?;
                end += calls.len();
                can_drop = !calls.is_empty();
                for (call, reply) in calls.iter().zip(replies) {
                    let Message::Tool {
                        call_id,
                        content,
                        failed,
                    } = reply
                    else {
                        return Err(Error::Incomplete);
                    };
                    if call_id != &call.call_id {
                        return Err(Error::Incomplete);
                    }
                    // Retain the independent verifier's receipts and avoid
                    // evicting a measurement that would be costly to repeat.
                    can_drop &= !*failed
                        && rereadable(call)
                        && !matches!(call.name.as_str(), "run" | "run_validation" | "run_browser");
                    if let [Content::Text(raw)] = content.as_mut_slice()
                        && matches!(
                            call.name.as_str(),
                            "run" | "run_shell" | "run_validation" | "search_tools"
                        )
                    {
                        *raw = observation(call, raw, preview_limit, &mut readable);
                    }
                    size = size.saturating_add(estimate(reply));
                }
            }
            _ => {}
        }
        if !can_drop {
            stats.protected_groups += 1;
        }
        total += size;
        ranges.push((start..end, turn));
        batches.push(Batch {
            cost: size,
            evictable: can_drop,
            reclaimable: false,
        });
        start = end;
    }
    let projected = window.select(&mut batches, &mut stats)?;
    stats.saved_tokens_estimate = (total - projected) as i64;
    if stats.auto_archived > 0 {
        let mut keep = vec![true; messages.len()];
        for ((range, turn), batch) in ranges.into_iter().zip(batches) {
            if batch.cost == 0 {
                keep[range].fill(false);
                retained[turn.ok_or(Error::Incomplete)?] = false;
            }
        }
        let mut it = keep.into_iter();
        messages.retain(|_| it.next().unwrap_or(true));
    }
    Ok(ActorProjection {
        stats,
        estimated_input: projected + tools,
        remaining_input: model
            .input_capacity(model.max_output_tokens)
            .ok_or(Error::Capacity)?
            .saturating_sub(projected + tools),
        retained,
    })
}
