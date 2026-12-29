//! A model-facing copy only. Audit and recovery keep their original operation
//! and streams. A hidden or unavailable artifact never enables extra clipping.
use serde_json::Value;
use zeekagent_model_api::ToolCall;

pub fn preview_chars(context: &Value) -> usize {
    context["tool_preview_chars"]
        .as_u64()
        .unwrap_or(2000)
        .clamp(1, 16 * 1024) as usize
}

fn excerpt(start: &str, end: &str, limit: usize) -> String {
    const OMITTED: &str = "\n...\n";
    if limit <= OMITTED.len() + 1 {
        return start.chars().take(limit).collect();
    }
    let left = (limit - OMITTED.len()) / 2;
    let right = limit - OMITTED.len() - left;
    let end = end
        .char_indices()
        .rev()
        .nth(right - 1)
        .map_or(end, |(i, _)| &end[i..]);
    let mut result = start
        .chars()
        .take(limit - OMITTED.len() - end.chars().count())
        .collect::<String>();
    result.push_str(OMITTED);
    result.push_str(end);
    result
}

/// Only built-in command receipts carry these private fields. In particular,
/// never interpret a file, an extension response or a browser action as a command.
pub fn observation(
    call: &ToolCall,
    text: &str,
    limit: usize,
    mut readable: impl FnMut(&str) -> bool,
) -> String {
    if !matches!(
        call.name.as_str(),
        "run" | "run_validation" | "run_shell" | "search_tools"
    ) {
        return text.to_owned();
    }
    let Ok(mut data) = serde_json::from_str::<Value>(text) else {
        return text.to_owned();
    };
    if call.name == "search_tools" {
        if data["loaded_next_turn"].is_string()
            && let Some(entries) = data["items"].as_array_mut()
        {
            for item in entries {
                if let Some(object) = item.as_object_mut() {
                    object.remove("parameters");
                }
            }
        }
        return data.to_string();
    }
    if !data["process_id"].is_string() || !data["termination"].is_string() {
        return text.to_owned();
    }
    let map = data.as_object_mut().unwrap();
    for key in [
        "launch_refs",
        "before_snapshot_id",
        "after_snapshot_id",
        "owned_processes",
        "manifest_digest",
    ] {
        map.remove(key);
    }
    for stream in ["stdout", "stderr"] {
        let tail = map.remove(&format!("{stream}_preview_tail"));
        let Some(output) = map.get(stream).and_then(Value::as_str) else {
            continue;
        };
        let id = format!("{stream}_artifact_id");
        let digest = format!("{stream}_digest");
        let clipped = format!("{stream}_preview_truncated");
        let too_long = output.len() > limit && output.chars().nth(limit).is_some();
        let truncated = map.get(&clipped) == Some(&Value::Bool(true));
        if (too_long || truncated && tail.is_some())
            && let Some(reference) = map.get(&id).and_then(Value::as_str)
            && readable(reference)
        {
            let end = tail.as_ref().and_then(Value::as_str).unwrap_or(output);
            let preview = excerpt(output, end, limit);
            map.insert(stream.into(), Value::String(preview));
            map.insert(clipped, Value::Bool(true));
        } else if output.is_empty() && !truncated {
            map.remove(&id);
        }
        map.remove(&digest);
    }
    data.to_string()
}
